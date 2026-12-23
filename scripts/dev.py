#!/usr/bin/env python3
"""Developer commands for GarmentOS. Run `python scripts/dev.py --help`.

PostgreSQL runs from the pip-installed binaries on 127.0.0.1:54329, so neither Docker nor a
system-wide database is needed. Everything it stores is under .data/.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "apps/textileflow/backend"
FRONTEND = ROOT / "apps/textileflow/frontend"
DATA, ENV = ROOT / ".data", ROOT / ".env"
PG_PORT = "54329"


# Each application gets its own database, owned by its own login role. Roles are not superusers and
# cannot create databases or roles; PUBLIC may not connect, so no application can open another's data.
APPS = ["textileflow"]


def admin_url(password: str) -> str:
    return f"postgresql://postgres:{password}@127.0.0.1:{PG_PORT}/postgres"


def app_url(app: str, password: str, database: str | None = None) -> str:
    return f"postgresql+psycopg://{app}:{password}@127.0.0.1:{PG_PORT}/{database or app}"


def load_env() -> dict[str, str]:
    """Read .env, adding any setting it lacks with a fresh random secret. Existing values are kept."""
    values: dict[str, str] = {}
    if ENV.exists():
        lines = [
            x for x in ENV.read_text(encoding="utf-8").splitlines() if "=" in x and not x.startswith("#")
        ]
        values = {k: v.strip().strip('"') for k, v in (x.split("=", 1) for x in lines)}
    wanted = {
        "POSTGRES_PASSWORD": lambda: secrets.token_hex(16),
        "TEXTILEFLOW_DB_PASSWORD": lambda: secrets.token_hex(16),
        "TEXTILEFLOW_JWT_SECRET": lambda: secrets.token_hex(32),
        "TEXTILEFLOW_UPLOAD_DIR": lambda: str(DATA / "uploads"),
        "DEMO_PASSWORD": lambda: secrets.token_urlsafe(9),
    }
    added = [k for k in wanted if k not in values]
    values |= {k: wanted[k]() for k in added}
    urls = {
        "GARMENTOS_ADMIN_DATABASE_URL": admin_url(values["POSTGRES_PASSWORD"]),
        "TEXTILEFLOW_DATABASE_URL": app_url("textileflow", values["TEXTILEFLOW_DB_PASSWORD"]),
    }
    changed = [k for k, v in urls.items() if values.get(k) != v]
    values |= urls
    if added or changed:
        ENV.write_text("".join(f'{k}="{v}"\n' for k, v in values.items()), encoding="utf-8")
        ENV.chmod(0o600)
        print(f"Updated .env: {', '.join(added + changed)}")
    os.environ.update({k: v for k, v in values.items() if k not in os.environ})
    return values


def pg(tool: str, *args: str, check: bool = True, **kwargs) -> subprocess.CompletedProcess:
    import pixeltable_pgserver

    binary = Path(pixeltable_pgserver.__file__).parent / "pginstall/bin" / tool
    return subprocess.run([str(binary), *args], check=check, **kwargs)


def db_running() -> bool:
    return (DATA / "pg").exists() and pg(
        "pg_ctl", "-D", str(DATA / "pg"), "status", check=False, stdout=subprocess.DEVNULL
    ).returncode == 0


def db_start(_: argparse.Namespace | None = None) -> None:
    env = load_env()
    folder = DATA / "pg"
    if not folder.exists():
        DATA.mkdir(exist_ok=True)
        password_file = DATA / "pw"
        password_file.touch(0o600)
        password_file.write_text(env["POSTGRES_PASSWORD"])
        try:
            pg(
                "initdb",
                "-D",
                str(folder),
                "-U",
                "postgres",
                "-A",
                "scram-sha-256",
                f"--pwfile={password_file}",
                "-E",
                "UTF8",
                "--locale=C",
                stdout=subprocess.DEVNULL,
            )
        finally:
            password_file.unlink()
    if not db_running():
        pg(
            "pg_ctl",
            "-D",
            str(folder),
            "-l",
            str(DATA / "postgres.log"),
            "-w",
            "-o",
            f"-p {PG_PORT} -c listen_addresses=127.0.0.1 -c unix_socket_directories=''",
            "start",
            stdout=subprocess.DEVNULL,
        )
    for app in APPS:
        create_database(app, owner=app)
    print(f"PostgreSQL is running on 127.0.0.1:{PG_PORT}")


def admin_connection():
    import psycopg

    return psycopg.connect(os.environ["GARMENTOS_ADMIN_DATABASE_URL"], autocommit=True)


def create_database(name: str, owner: str) -> None:
    """Create the owner's login role and the database if missing, and lock the database to that role."""
    from psycopg import sql

    password = os.environ[f"{owner.upper()}_DB_PASSWORD"]
    role, db = sql.Identifier(owner), sql.Identifier(name)
    with admin_connection() as c:
        verb = (
            "ALTER" if c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (owner,)).fetchone() else "CREATE"
        )
        c.execute(
            sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                role, sql.Literal(password)
            )
        )
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            c.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(db, role))
        c.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(db, role))
        c.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db))
    import psycopg

    url = os.environ["GARMENTOS_ADMIN_DATABASE_URL"].rsplit("/", 1)[0] + f"/{name}"
    with psycopg.connect(url) as c:
        foreign = c.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tableowner<>%s", (owner,)
        ).fetchone()
    if foreign and foreign[0]:
        print(f"Warning: {foreign[0]} tables in database {name} are not owned by role {owner}.")
        print(
            "They were made by an older setup. Run `make reset` to rebuild the demo data with the right owner."
        )


def db_stop(_: argparse.Namespace) -> None:
    if db_running():
        pg("pg_ctl", "-D", str(DATA / "pg"), "-m", "fast", "stop")


def migrate(_: argparse.Namespace | None = None) -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)


def generate(args: argparse.Namespace) -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "garmentos_demo_data.cli",
            "--size",
            args.size,
            "--out",
            str(ROOT / "datasets/synthetic" / args.size),
        ],
        check=True,
    )


def seed(args: argparse.Namespace) -> None:
    from textileflow.db import get_engine
    from textileflow.seed import create_demo_users, load_dataset

    folder = ROOT / "datasets/synthetic" / args.size / "textileflow"
    if not folder.exists():
        generate(args)
    counts = load_dataset(get_engine(), folder)
    emails = create_demo_users(get_engine(), os.environ["DEMO_PASSWORD"])
    print(f"Loaded {sum(counts.values()):,} rows. Sign in with the DEMO_PASSWORD from .env as one of:")
    print("\n".join(f"  {e}" for e in emails))


def reset(args: argparse.Namespace) -> None:
    """Delete the demo database contents and uploads, then load the dataset again."""
    if (
        not args.yes
        and input("This deletes all TextileFlow demo data and uploads. Type 'reset' to continue: ") != "reset"
    ):
        sys.exit("Cancelled")
    db_start()
    with admin_connection() as c:
        c.execute("DROP DATABASE IF EXISTS textileflow WITH (FORCE)")
    create_database("textileflow", owner="textileflow")
    shutil.rmtree(DATA / "uploads", ignore_errors=True)
    migrate()
    seed(args)


def setup(args: argparse.Namespace) -> None:
    db_start()
    migrate()
    seed(args)


def api_command() -> list[str]:
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "textileflow.api.app:create_app",
        "--port",
        "8010",
        "--no-access-log",
    ]


def node_env() -> dict[str, str]:
    local = ROOT / ".tools/node/bin"
    return os.environ | ({"PATH": f"{local}{os.pathsep}{os.environ['PATH']}"} if local.exists() else {})


def api(_: argparse.Namespace) -> None:
    db_start()
    subprocess.run(api_command(), check=False)


def web(_: argparse.Namespace) -> None:
    subprocess.run(["npm", "run", "dev"], cwd=FRONTEND, env=node_env(), check=False)


def up(_: argparse.Namespace) -> None:
    db_start()
    children = [
        subprocess.Popen(api_command()),
        subprocess.Popen(["npm", "run", "dev"], cwd=FRONTEND, env=node_env()),
    ]
    print("Web: http://localhost:3010    API docs: http://localhost:8010/api/v1/docs    Ctrl+C stops both")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while all(c.poll() is None for c in children):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for c in children:
            c.terminate()
        for c in children:
            c.wait(timeout=15)


def test(args: argparse.Namespace) -> None:
    db_start()
    sys.exit(
        subprocess.run(
            [sys.executable, "-m", "pytest", "-n", "4", *args.extra], cwd=ROOT, check=False
        ).returncode
    )


def e2e(args: argparse.Namespace) -> None:
    """Browser tests against their own database, API and web build. The demo data is not touched."""
    import urllib.request

    db_start()
    with admin_connection() as c:
        c.execute("DROP DATABASE IF EXISTS textileflow_e2e WITH (FORCE)")
    create_database("textileflow_e2e", owner="textileflow")
    os.environ["TEXTILEFLOW_DATABASE_URL"] = (
        os.environ["TEXTILEFLOW_DATABASE_URL"].rsplit("/", 1)[0] + "/textileflow_e2e"
    )
    shutil.rmtree(DATA / "uploads-e2e", ignore_errors=True)
    os.environ["TEXTILEFLOW_UPLOAD_DIR"] = str(DATA / "uploads-e2e")
    args.size = "small"
    migrate()
    seed(args)
    web_env = node_env() | {"TEXTILEFLOW_API_URL": "http://127.0.0.1:8011", "NEXT_DIST_DIR": ".next-e2e"}
    subprocess.run(["npx", "next", "build"], cwd=FRONTEND, env=web_env, check=True, stdout=subprocess.DEVNULL)
    with (DATA / "e2e-api.log").open("w") as log:
        children = [
            subprocess.Popen([x if x != "8010" else "8011" for x in api_command()], stderr=log),
            subprocess.Popen(
                ["node", "node_modules/next/dist/bin/next", "start", "-p", "3011"],
                cwd=FRONTEND,
                env=web_env,
                stdout=subprocess.DEVNULL,
            ),
        ]
        try:
            for url in ("http://127.0.0.1:8011/ready", "http://127.0.0.1:3011/login"):
                for _ in range(60):
                    try:
                        urllib.request.urlopen(url, timeout=2).close()  # noqa: S310 - fixed local address
                        break
                    except OSError:
                        time.sleep(0.5)
            code = subprocess.run(
                ["npx", "playwright", "test", *args.extra], cwd=FRONTEND, env=web_env, check=False
            ).returncode
        finally:
            for child in children:
                child.terminate()
    sys.exit(code)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in [
        ("setup", setup, "start the database, migrate and load the demo data"),
        ("up", up, "run the API and the web app"),
        ("api", api, "run only the API"),
        ("web", web, "run only the web app"),
        ("test", test, "run the Python tests"),
        ("e2e", e2e, "run the browser tests"),
        ("db-start", db_start, "start PostgreSQL"),
        ("db-stop", db_stop, "stop PostgreSQL"),
        ("migrate", migrate, "apply migrations"),
        ("generate", generate, "write a dataset to datasets/synthetic"),
        ("seed", seed, "load a dataset into an empty database"),
        ("reset", reset, "delete the demo data and load it again"),
    ]:
        sub = commands.add_parser(name, help=text)
        sub.set_defaults(function=function)
        if name in ("setup", "generate", "seed", "reset"):
            sub.add_argument("--size", choices=["small", "medium", "large"], default="medium")
        if name == "reset":
            sub.add_argument("--yes", action="store_true")
        if name in ("test", "e2e"):
            sub.add_argument("extra", nargs="*")
    args = parser.parse_args()
    load_env()
    args.function(args)


if __name__ == "__main__":
    main()
