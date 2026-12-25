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
VQC_BACKEND = ROOT / "apps/visionqc/backend"
FT_BACKEND = ROOT / "apps/factorytrack/backend"
FRONTEND = ROOT / "apps/textileflow/frontend"
DATA, ENV = ROOT / ".data", ROOT / ".env"
# Another port lets a second copy of the project (a fresh-checkout test) run beside this one.
PG_PORT = os.environ.get("GARMENTOS_PG_PORT", "54329")


# Each application gets its own database, owned by its own login role. Roles are not superusers and
# cannot create databases or roles; PUBLIC may not connect, so no application can open another's data.
APPS = ["textileflow", "visionqc", "factorytrack"]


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
        "TEXTILEFLOW_EMBED_MODEL_DIR": lambda: str(ROOT / ".tools/models/embed"),
        "VISIONQC_DB_PASSWORD": lambda: secrets.token_hex(16),
        "VISIONQC_MODEL_DIR": lambda: str(DATA / "visionqc/models"),
        "VISIONQC_IMAGE_DIR": lambda: str(DATA / "visionqc/images"),
        "FACTORYTRACK_DB_PASSWORD": lambda: secrets.token_hex(16),
        "FACTORYTRACK_DEVICE_SECRET": lambda: secrets.token_hex(32),
        "GARMENTOS_EVENT_SECRET": lambda: secrets.token_hex(32),
    }
    added = [k for k in wanted if k not in values]
    values |= {k: wanted[k]() for k in added}
    urls = {
        "GARMENTOS_ADMIN_DATABASE_URL": admin_url(values["POSTGRES_PASSWORD"]),
        "TEXTILEFLOW_DATABASE_URL": app_url("textileflow", values["TEXTILEFLOW_DB_PASSWORD"]),
        "VISIONQC_DATABASE_URL": app_url("visionqc", values["VISIONQC_DB_PASSWORD"]),
        "FACTORYTRACK_DATABASE_URL": app_url("factorytrack", values["FACTORYTRACK_DB_PASSWORD"]),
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
        if owner == "textileflow":  # pgvector can only be installed by a superuser; the role then uses it
            c.execute("CREATE EXTENSION IF NOT EXISTS vector")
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
    for folder in (BACKEND, VQC_BACKEND, FT_BACKEND):
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=folder, check=True)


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
    index(args)
    seed_visionqc()
    seed_factorytrack()
    print(f"Loaded {sum(counts.values()):,} rows. Sign in with the DEMO_PASSWORD from .env as one of:")
    print("\n".join(f"  {e}" for e in emails))


def index(args: argparse.Namespace) -> None:
    """Index the handbook for document search. Needs the embedding model; without it, search says so."""
    from garmentos_demo_data.knowledge import write_knowledge
    from textileflow.ai import embeddings
    from textileflow.db import get_engine
    from textileflow.seed import load_knowledge

    if not embeddings.available():
        print("Document search is off: the embedding model is missing. Run `make models`, then `make index`.")
        return
    dataset = ROOT / "datasets/synthetic" / getattr(args, "size", "medium")
    if not (dataset / "knowledge").exists():  # datasets generated before the handbook existed
        write_knowledge(dataset)
    results = load_knowledge(get_engine(), dataset / "knowledge")
    print("Handbook: " + ", ".join(f"{k} {v}" for k, v in results.items()))


def seed_visionqc() -> None:
    from visionqc.db import get_engine
    from visionqc.seed import load

    load(get_engine())
    if not (Path(os.environ["VISIONQC_MODEL_DIR"]) / "current").exists():
        print("VisionQC has no fitted model yet: run `make models`, then `make fit-vision`.")


def seed_factorytrack() -> None:
    from factorytrack.db import get_engine
    from factorytrack.seed import load

    load(get_engine())


def fit_vision(_: argparse.Namespace) -> None:
    """Generate the synthetic fabric images if missing, fit PatchCore and set its thresholds."""
    from visionqc.vision.inspector import fit

    dataset = ROOT / "datasets/synthetic/fabric"
    if not (dataset / "manifest.json").exists():
        subprocess.run(
            [sys.executable, "-m", "garmentos_demo_data.fabric", "--out", str(dataset)], check=True
        )
    meta = fit(dataset, MODELS_DIR / "vision", Path(os.environ["VISIONQC_MODEL_DIR"]))
    p = meta["policy"]
    print(
        f"Fitted {meta['version']} on {meta['dataset']['train_images']} synthetic images in "
        f"{meta['fit']['fit_seconds']} s. Review from score {p['review_from']:.3f}, propose rejection from {p['reject_from']:.3f}."
    )


def demo_only() -> None:
    """Refuse to delete data anywhere but this project's own local PostgreSQL, or in a pilot."""
    from urllib.parse import urlparse

    problems = []
    # The administrator connection is the one that drops databases, so it is checked as well (audit F9).
    for name in [f"{app.upper()}_DATABASE_URL" for app in APPS] + ["GARMENTOS_ADMIN_DATABASE_URL"]:
        url = urlparse(os.environ.get(name, ""))
        if url.hostname not in ("127.0.0.1", "localhost") or str(url.port) != PG_PORT:
            problems.append(f"{name} points at {url.hostname}:{url.port}")
    for app in APPS:
        if os.environ.get(f"{app.upper()}_MODE") == "FACTORY_PILOT":
            problems.append(f"{app.upper()}_MODE is FACTORY_PILOT")
    if problems:
        sys.exit(
            "Refused: this deletes data, and only the local demo databases may be reset or restored ("
            + "; ".join(problems)
            + ")."
        )


def reset(args: argparse.Namespace) -> None:
    """Delete the demo database contents and uploads, then load the dataset again."""
    demo_only()
    if (
        not args.yes
        and input("This deletes all TextileFlow demo data and uploads. Type 'reset' to continue: ") != "reset"
    ):
        sys.exit("Cancelled")
    db_start()
    with admin_connection() as c:
        c.execute("DROP DATABASE IF EXISTS textileflow WITH (FORCE)")
        c.execute("DROP DATABASE IF EXISTS visionqc WITH (FORCE)")
        c.execute("DROP DATABASE IF EXISTS factorytrack WITH (FORCE)")
    create_database("textileflow", owner="textileflow")
    create_database("visionqc", owner="visionqc")
    create_database("factorytrack", owner="factorytrack")
    shutil.rmtree(DATA / "uploads", ignore_errors=True)
    shutil.rmtree(Path(os.environ["VISIONQC_IMAGE_DIR"]), ignore_errors=True)
    migrate()
    seed(args)


def has_data() -> bool:
    from sqlalchemy import text
    from textileflow.db import get_engine

    with get_engine().connect() as c:
        return bool(c.execute(text("SELECT count(*) FROM factory")).scalar())


def setup(args: argparse.Namespace) -> None:
    """Safe to run again: starts the database, applies new migrations, loads data only into an empty database."""
    db_start()
    migrate()
    if has_data():
        print("The database already has data; nothing was loaded. Use `make reset` to start again.")
    else:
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


def vqc_command(port: str = "8020") -> list[str]:
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "visionqc.api:create_app",
        "--port",
        port,
        "--no-access-log",
    ]


def ft_command(port: str = "8030") -> list[str]:
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "--factory",
        "factorytrack.api:create_app",
        "--port",
        port,
        "--no-access-log",
    ]


def wait_for(*urls: str) -> None:
    """Wait up to 30 seconds for each local address to answer. Vite listens on localhost, which may be IPv6."""
    import urllib.request

    for url in urls:
        for _ in range(60):
            try:
                urllib.request.urlopen(url, timeout=2).close()  # noqa: S310 - fixed local address
                break
            except OSError:
                time.sleep(0.5)
        else:
            sys.exit(f"{url} did not answer within 30 seconds; see .data/logs")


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


def isolated(args: argparse.Namespace, name: str, ports: dict[str, int], size: str = "small") -> None:
    """Point this process at fresh databases `<app>_<name>` with the small dataset (or `size`), its own uploads and image
    folders and a copy of the model folder, for services on `ports`. The demo data is not touched."""
    db_start()
    with admin_connection() as c:
        for app in ("textileflow", "visionqc", "factorytrack"):
            c.execute(f"DROP DATABASE IF EXISTS {app}_{name} WITH (FORCE)")
    for app in ("textileflow", "visionqc", "factorytrack"):
        create_database(f"{app}_{name}", owner=app)
    tf = f"http://127.0.0.1:{ports['textileflow']}"
    os.environ["FACTORYTRACK_DATABASE_URL"] = app_url(
        "factorytrack", os.environ["FACTORYTRACK_DB_PASSWORD"], f"factorytrack_{name}"
    )
    os.environ["FACTORYTRACK_IDENTITY_URL"] = f"{tf}/api/v1/session"
    for app, port in ports.items():  # the relay delivers to these services
        os.environ[f"GARMENTOS_{app.upper()}_URL"] = f"http://127.0.0.1:{port}"
    os.environ["VISIONQC_DATABASE_URL"] = app_url(
        "visionqc", os.environ["VISIONQC_DB_PASSWORD"], f"visionqc_{name}"
    )
    os.environ["VISIONQC_IMAGE_DIR"] = str(DATA / f"visionqc-{name}-images")
    os.environ["VISIONQC_IDENTITY_URL"] = f"{tf}/api/v1/session"
    shutil.rmtree(DATA / f"visionqc-{name}-images", ignore_errors=True)
    if not (Path(os.environ["VISIONQC_MODEL_DIR"]) / "current").exists():
        fit_vision(args)  # the tests inspect real images, so they need a fitted model
    # The tests switch model versions, so they get a copy of the folder; the demo keeps its own `current`.
    # A rollback needs a second version: if the copy has one, a small one is fitted into the copy only.
    models = DATA / f"visionqc-{name}-models"
    shutil.rmtree(models, ignore_errors=True)
    shutil.copytree(os.environ["VISIONQC_MODEL_DIR"], models)
    if len(list(models.glob("*/model.json"))) < 2:
        from visionqc.vision.inspector import fit

        first = (models / "current").read_text()
        fit(
            ROOT / "datasets/synthetic/fabric",
            MODELS_DIR / "vision",
            models,
            train_limit=24,
            bank_size=200,
        )
        (models / "current").write_text(first)
    os.environ["VISIONQC_MODEL_DIR"] = str(models)
    os.environ["TEXTILEFLOW_DATABASE_URL"] = (
        os.environ["TEXTILEFLOW_DATABASE_URL"].rsplit("/", 1)[0] + f"/textileflow_{name}"
    )
    shutil.rmtree(DATA / f"uploads-{name}", ignore_errors=True)
    os.environ["TEXTILEFLOW_UPLOAD_DIR"] = str(DATA / f"uploads-{name}")
    args.size = size
    migrate()
    seed(args)


def service_commands(ports: dict[str, int]) -> dict[str, list[str]]:
    return {
        "textileflow": [x if x != "8010" else str(ports["textileflow"]) for x in api_command()],
        "visionqc": vqc_command(str(ports["visionqc"])),
        "factorytrack": ft_command(str(ports["factorytrack"])),
    }


def e2e(args: argparse.Namespace) -> None:
    """Browser tests against their own database, API and web build. The demo data is not touched.

    The API runs in OFFLINE_DEMO mode, whatever .env says, so the tests do not depend on a model.
    E2E_FULL_AI=1 runs it in FULL_AI mode instead, for e2e/ai-full.spec.ts (needs `make llm`).
    """
    os.environ["TEXTILEFLOW_MODE"] = "FULL_AI" if os.environ.get("E2E_FULL_AI") == "1" else "OFFLINE_DEMO"
    ports = {"textileflow": 8011, "visionqc": 8021, "factorytrack": 8031}
    isolated(args, "e2e", ports)
    web_env = node_env() | {
        "TEXTILEFLOW_API_URL": "http://127.0.0.1:8011",
        "VISIONQC_API_URL": "http://127.0.0.1:8021",
        "FACTORYTRACK_API_URL": "http://127.0.0.1:8031",
        "VITE_OUT_DIR": "dist-e2e",
    }
    subprocess.run(["npx", "vite", "build"], cwd=FRONTEND, env=web_env, check=True, stdout=subprocess.DEVNULL)
    with (DATA / "e2e-api.log").open("w") as log:
        children = [
            *(subprocess.Popen(c, stderr=log) for c in service_commands(ports).values()),
            subprocess.Popen(
                ["npx", "vite", "preview", "--port", "3011", "--strictPort"],
                cwd=FRONTEND,
                env=web_env,
                stdout=subprocess.DEVNULL,
            ),
        ]
        try:
            wait_for(
                "http://127.0.0.1:8011/ready",
                "http://127.0.0.1:8021/ready",
                "http://127.0.0.1:8031/ready",
                "http://localhost:3011/login",
            )
            children.append(  # delivers events between the e2e services, as in `start`
                subprocess.Popen(
                    [sys.executable, "scripts/relay.py", "--interval", "0.5"], cwd=ROOT, stderr=log
                )
            )
            code = subprocess.run(
                ["npx", "playwright", "test", *args.extra], cwd=FRONTEND, env=web_env, check=False
            ).returncode
        finally:
            for child in children:
                child.terminate()
    sys.exit(code)


def journeys(args: argparse.Namespace) -> None:
    """Journeys A to G through the three services' APIs, on their own databases and ports (8012, 8022, 8032).

    No relay runs in the background: the runner delivers events itself, so it can stop a service, interrupt
    a delivery and replay a dead event. Writes docs/validation/JOURNEYS.md."""
    os.environ["TEXTILEFLOW_MODE"] = "OFFLINE_DEMO"
    ports = {"textileflow": 8012, "visionqc": 8022, "factorytrack": 8032}
    isolated(args, "journeys", ports)
    sys.path.insert(0, str(ROOT / "scripts"))
    from journeys import run

    with (DATA / "journeys.log").open("w") as log:
        sys.exit(run(service_commands(ports), ports, log, only=args.extra))


def evaluate_systems(args: argparse.Namespace) -> None:
    """Start-up, API latency, concurrent clients, event lag and backlog drain on fresh databases `<app>_perf`
    with the medium dataset (ports 8013, 8023, 8033). Writes evaluations/systems."""
    os.environ["TEXTILEFLOW_MODE"] = "OFFLINE_DEMO"
    ports = {"textileflow": 8013, "visionqc": 8023, "factorytrack": 8033}
    isolated(args, "perf", ports, size="medium")
    sys.path.insert(0, str(ROOT / "scripts/evaluation"))
    from evaluate_systems import run as run_systems

    with (DATA / "evaluate-systems.log").open("w") as log:
        sys.exit(run_systems(service_commands(ports), ports, log))


# --- background start and stop -------------------------------------------------------------------------
RUN = DATA / "run"


def _pid(name: str) -> int | None:
    file = RUN / f"{name}.pid"
    if not file.exists():
        return None
    pid = int(file.read_text())
    try:
        os.kill(pid, 0)
        return pid
    except ProcessLookupError:
        file.unlink()
        return None


# --- MQTT broker ------------------------------------------------------------------------------------------
# amqtt (MIT, pure Python) runs from its own environment: it pins an older websockets than the applications use.
AMQTT = "amqtt==0.12.2"
MQTT_DIR = ROOT / ".tools/mqtt"
MQTT_PORT = 18830


def mqtt_setup(_: argparse.Namespace) -> None:
    """Install the broker into .tools/mqtt (downloads amqtt and its dependencies, about 15 MB)."""
    uv = str(ROOT / ".tools/bootstrap/bin/uv")
    env = os.environ | {"UV_PYTHON_INSTALL_DIR": str(ROOT / ".tools/python")}
    subprocess.run([uv, "venv", str(MQTT_DIR), "--python", "3.12"], check=True, env=env)
    subprocess.run(
        [uv, "pip", "install", "--python", str(MQTT_DIR / "bin/python"), AMQTT], check=True, env=env
    )
    print(f"Broker installed in {MQTT_DIR.relative_to(ROOT)}; `make mqtt` runs it")


def mqtt_config() -> Path:
    """Broker settings with an account for every device FactoryTrack knows (restart the broker to add one)."""
    from factorytrack import broker
    from factorytrack.db import get_engine
    from sqlalchemy import text

    with get_engine().connect() as c:
        devices = [
            (f, code) for f, code in c.execute(text("SELECT factory_id, code FROM device ORDER BY id"))
        ]
    accounts = broker.users(os.environ["FACTORYTRACK_DEVICE_SECRET"], devices)
    return broker.prepare(DATA / "mqtt", MQTT_PORT, accounts)


def mqtt(_: argparse.Namespace) -> None:
    from factorytrack import broker

    if not broker.available():
        sys.exit("The MQTT broker is not installed. Run `make mqtt-setup` first.")
    command = broker.command(mqtt_config())
    os.execv(command[0], command)


def service_env(app: str | None = None) -> dict[str, str]:
    """A service's environment: never the PostgreSQL superuser, and for one application's processes not the
    other applications' database settings or TextileFlow's session key either (audit F13). The relay reads
    all three outboxes, so it keeps their database settings. On one machine under one user this narrows what
    a process is handed; it cannot stop a compromised process from reading `.env` itself."""
    drop = {"POSTGRES_PASSWORD", "GARMENTOS_ADMIN_DATABASE_URL"}
    if app:
        drop |= {
            f"{other.upper()}_{k}" for other in APPS if other != app for k in ("DATABASE_URL", "DB_PASSWORD")
        }
        if app != "textileflow":
            drop.add("TEXTILEFLOW_JWT_SECRET")
    return {k: v for k, v in os.environ.items() if k not in drop}


def start(_: argparse.Namespace) -> None:
    """Run the API and web app in the background. Logs go to .data/logs; `stop` ends only these processes."""
    db_start()
    migrate()
    RUN.mkdir(parents=True, exist_ok=True)
    (DATA / "logs").mkdir(exist_ok=True)

    def launch(name: str, command: list[str], cwd: Path, env: dict[str, str]) -> None:
        if _pid(name):
            print(f"{name} is already running")
            return
        with (DATA / "logs" / f"{name}.log").open("a") as log:
            child = subprocess.Popen(
                command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
            )
        (RUN / f"{name}.pid").write_text(str(child.pid))

    from factorytrack import broker

    mqtt_on = broker.available()
    if mqtt_on:
        launch("mqtt", broker.command(mqtt_config()), ROOT, service_env("factorytrack"))
    launch("api", api_command(), ROOT, service_env("textileflow"))
    launch("visionqc", vqc_command(), ROOT, service_env("visionqc"))
    launch("factorytrack", ft_command(), ROOT, service_env("factorytrack"))
    launch("web", ["npm", "run", "dev"], FRONTEND, node_env())
    wait_for(
        "http://127.0.0.1:8010/ready",
        "http://127.0.0.1:8020/ready",
        "http://127.0.0.1:8030/ready",
        "http://localhost:3010/login",
    )
    # The relay last, once its consumers answer (it would retry anyway, but the log stays clean).
    launch("relay", [sys.executable, "scripts/relay.py"], ROOT, service_env())
    if mqtt_on:
        launch("mqtt-ingest", [sys.executable, "-m", "factorytrack.mqtt"], ROOT, service_env("factorytrack"))
    else:
        print("MQTT broker not installed (`make mqtt-setup`); devices can still report over HTTP")
    print(
        "Web: http://localhost:3010    API docs: http://localhost:8010/api/v1/docs    `make stop` stops them"
    )


def stop(_: argparse.Namespace) -> None:
    for name in ("web", "mqtt-ingest", "relay", "factorytrack", "visionqc", "api", "mqtt"):
        pid = _pid(name)
        if pid:
            os.killpg(pid, signal.SIGTERM)  # the whole group: npm starts vite as a child
            for _ in range(30):
                if not _pid(name):
                    break
                time.sleep(0.2)
            (RUN / f"{name}.pid").unlink(missing_ok=True)
            print(f"Stopped {name}")
    db_stop(_)
    print("Stopped PostgreSQL")


def demo(args: argparse.Namespace) -> None:
    """Everything needed to try TextileFlow: database, data, API and web app."""
    setup(args)
    start(args)
    print("Sign in with any address printed by `make seed` (for example merchandiser@demo.example)")
    print("and the DEMO_PASSWORD in .env. All data is synthetic; mode is OFFLINE_DEMO.")


def evaluate(_: argparse.Namespace) -> None:
    subprocess.run(
        [
            sys.executable,
            "scripts/evaluation/evaluate_extraction.py",
            "--seeds",
            "101",
            "102",
            "103",
            "104",
            "105",
            "106",
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [sys.executable, "scripts/evaluation/evaluate_matching.py", "--seeds", "201", "202", "203"],
        cwd=ROOT,
        check=True,
    )
    subprocess.run([sys.executable, "scripts/evaluation/evaluate_retrieval.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "scripts/evaluation/evaluate_vision.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "scripts/evaluation/evaluate_dispatch.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "scripts/evaluation/evaluate_forecast.py"], cwd=ROOT, check=True)


# --- local models ---------------------------------------------------------------------------------------
# Pinned to a revision so every machine runs the same weights. Both licences were checked on 22 December 2026.
MODELS_DIR = ROOT / ".tools/models"
MODELS = {
    "chat": (  # Apache-2.0, 2.28 GB, 4-bit MLX build of Qwen/Qwen3-4B-Instruct-2507; Apple silicon only
        "mlx-community/Qwen3-4B-Instruct-2507-4bit",
        "50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b",
    ),
    "embed": (  # MIT, 67 MB, quantised ONNX build of BAAI/bge-small-en-v1.5; runs anywhere
        "Qdrant/bge-small-en-v1.5-onnx-Q",
        "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    ),
    "vision": (  # Apache-2.0, 47 MB, ImageNet ResNet-18 v1 (ONNX model zoo); the PatchCore backbone
        "onnxmodelzoo/resnet18-v1-7",
        "e7cb849a949bdceba02356b8b923d53cc01108e1",
    ),
}
LLM_PORT = "8090"


def models(args: argparse.Namespace) -> None:
    """Download the local models once. Nothing else in GarmentOS downloads weights."""
    from huggingface_hub import snapshot_download

    for name, (repo, revision) in MODELS.items():
        if args.only and name != args.only:
            continue
        target = MODELS_DIR / name
        started = time.monotonic()
        snapshot_download(repo, revision=revision, local_dir=target)
        size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
        print(
            f"{name}: {repo}@{revision[:8]} in {target}, {size / 1e9:.2f} GB, {time.monotonic() - started:.0f} s"
        )


def llm_env() -> dict[str, str]:
    # Offline, so the server never fetches weights; the cache folder keeps its model list inside the project.
    return os.environ | {"HF_HUB_OFFLINE": "1", "HF_HUB_CACHE": str(MODELS_DIR / "hub")}


def llm_command() -> list[str]:
    model = MODELS_DIR / "chat"
    if not (model / "config.json").exists():
        sys.exit("The local model is not downloaded. Run `make models` first.")
    return [
        sys.executable,
        "-m",
        "mlx_lm.server",
        "--model",
        str(model),
        "--host",
        "127.0.0.1",
        "--port",
        LLM_PORT,
    ]


def llm(_: argparse.Namespace) -> None:
    (MODELS_DIR / "hub").mkdir(parents=True, exist_ok=True)
    os.execve(sys.executable, llm_command(), llm_env())


# --- backup and restore --------------------------------------------------------------------------------
BACKUPS = DATA / "backups"


def backup(_: argparse.Namespace) -> None:
    """Dump each application's database (custom format) and copy its uploaded files into .data/backups/<time>."""
    from datetime import UTC, datetime

    db_start()
    folder = BACKUPS / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder.mkdir(parents=True)
    for app in APPS:
        url = os.environ[f"{app.upper()}_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
        pg("pg_dump", "--format=custom", "--no-owner", f"--file={folder / f'{app}.dump'}", url)
    uploads = Path(os.environ["TEXTILEFLOW_UPLOAD_DIR"])
    if uploads.exists():
        shutil.make_archive(str(folder / "textileflow-uploads"), "gztar", uploads)
    images = Path(os.environ["VISIONQC_IMAGE_DIR"])
    if images.exists():
        shutil.make_archive(str(folder / "visionqc-images"), "gztar", images)
    print(f"Backup written to {folder.relative_to(ROOT)}")


FILES = {
    "textileflow": ("textileflow-uploads", "TEXTILEFLOW_UPLOAD_DIR"),
    "visionqc": ("visionqc-images", "VISIONQC_IMAGE_DIR"),
}


def backup_folder(name: str) -> Path:
    folder = (BACKUPS / name) if not Path(name).is_absolute() else Path(name)
    if not folder.is_dir():
        sys.exit(f"No backup folder {folder}")
    return folder


def restore_database(folder: Path, app: str, target: str) -> None:
    """Drop `target` if it exists and load `app`'s dump into it, owned by the application's role."""
    dump = folder / f"{app}.dump"
    if not dump.exists():
        sys.exit(f"No {app}.dump in {folder}")
    with admin_connection() as c:
        c.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
    create_database(target, owner=app)
    url = app_url(app, os.environ[f"{app.upper()}_DB_PASSWORD"], target).replace("+psycopg", "")
    pg("pg_restore", "--no-owner", "--no-comments", "--exit-on-error", f"--dbname={url}", str(dump))


def restore(args: argparse.Namespace) -> None:
    """Replace application databases (and their files) with a backup. Restoring one application into another
    database name leaves the live one alone."""
    folder = backup_folder(args.backup)
    apps = APPS if args.app == "all" else [args.app]
    if args.database and len(apps) > 1:
        sys.exit("--database needs one --app")
    if args.database and args.database != args.app and (args.database in APPS or args.database == "postgres"):
        sys.exit(f"Refused: {args.database} is another live database")
    live = not args.database or args.database == args.app
    demo_only()  # a restore beside the live data still drops and creates a database on that server
    if live:
        names = ", ".join(a for a in apps)
        if (
            not args.yes
            and input(
                f"This replaces all data and files of {names} with the backup in {folder.name}. "
                "Type 'restore' to continue: "
            )
            != "restore"
        ):
            sys.exit("Cancelled")
    db_start()
    for app in apps:
        target = app if live else args.database
        restore_database(folder, app, target)
        if live and app in FILES:
            archive = folder / f"{FILES[app][0]}.tar.gz"
            if archive.exists():
                place = Path(os.environ[FILES[app][1]])
                shutil.rmtree(place, ignore_errors=True)
                shutil.unpack_archive(archive, place)
        print(f"Restored {app} from {folder.name} into database {target}")


def table_digests(database: str) -> dict[str, tuple[int, str]]:
    """Rows and an order-independent digest of every table in `database`'s public schema."""
    import psycopg
    from psycopg import sql

    url = os.environ["GARMENTOS_ADMIN_DATABASE_URL"].rsplit("/", 1)[0] + f"/{database}"
    out: dict[str, tuple[int, str]] = {}
    with psycopg.connect(url) as c:
        tables = [
            r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1")
        ]
        for table in tables:
            row = c.execute(
                sql.SQL(
                    "SELECT count(*), coalesce(md5(string_agg(md5(t::text), '' ORDER BY md5(t::text))), '') FROM {} t"
                ).format(sql.Identifier(table))
            ).fetchone() or (0, "")
            out[table] = (row[0], row[1])
    return out


def file_digests(place: Path) -> dict[str, str]:
    import hashlib

    return {
        str(f.relative_to(place)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in sorted(place.rglob("*"))
        if f.is_file()
    }


def restore_check(args: argparse.Namespace) -> None:
    """Back up, restore every application into <app>_restore_check, compare with the live data, drop the copies.
    Nothing live is changed. Rows written between the backup and the comparison show as differences."""
    import tempfile

    demo_only()
    backup(args)
    folder = sorted(p for p in BACKUPS.iterdir() if p.is_dir())[-1]
    failures = 0
    for app in APPS:
        target = f"{app}_restore_check"
        try:
            restore_database(folder, app, target)
            live, copy = table_digests(app), table_digests(target)
        finally:
            with admin_connection() as c:
                c.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
        differ = sorted(t for t in live.keys() | copy.keys() if live.get(t) != copy.get(t))
        rows = sum(n for n, _ in live.values())
        print(
            f"{app}: {len(live)} tables, {rows} rows; {len(differ)} differ"
            + (f": {', '.join(differ)}" if differ else "")
        )
        failures += len(differ)
        if app in FILES:
            archive = folder / f"{FILES[app][0]}.tar.gz"
            place = Path(os.environ[FILES[app][1]])
            if archive.exists():
                with tempfile.TemporaryDirectory() as tmp:
                    shutil.unpack_archive(archive, tmp)
                    got, want = file_digests(Path(tmp)), file_digests(place)
                same = got == want
                print(
                    f"{app} files: {len(want)} live, {len(got)} restored, {'identical' if same else 'DIFFERENT'}"
                )
                failures += 0 if same else 1
            elif place.exists() and any(place.rglob("*")):
                print(f"{app} files: not in the backup")
                failures += 1
    print(f"Backup {folder.relative_to(ROOT)} kept; check databases dropped")
    if failures:
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in [
        ("setup", setup, "start the database, migrate and load the demo data if it is empty"),
        ("demo", demo, "setup, then start everything in the background"),
        ("start", start, "start the database, API and web app in the background"),
        ("stop", stop, "stop what start started, and the database"),
        ("up", up, "run the API and the web app in this terminal"),
        ("api", api, "run only the API"),
        ("web", web, "run only the web app"),
        ("test", test, "run the Python tests"),
        ("e2e", e2e, "run the browser tests"),
        ("journeys", journeys, "run journeys A to G across the three services"),
        ("db-start", db_start, "start PostgreSQL"),
        ("db-stop", db_stop, "stop PostgreSQL"),
        ("migrate", migrate, "apply migrations"),
        ("generate", generate, "write a dataset to datasets/synthetic"),
        ("seed", seed, "load a dataset into an empty database"),
        ("reset", reset, "delete the demo data and load it again"),
        (
            "evaluate",
            evaluate,
            "score extraction, invoice matching and document search; writes evaluations/textileflow",
        ),
        ("index", index, "index the handbook for document search (needs `make models`)"),
        ("models", models, "download the local chat, embedding and vision models (about 2.4 GB)"),
        ("fit-vision", fit_vision, "fit VisionQC's PatchCore model on the synthetic fabric images"),
        ("llm", llm, "run the local model server on 127.0.0.1:8090 in this terminal"),
        ("mqtt-setup", mqtt_setup, "install the MQTT broker (amqtt) into .tools/mqtt"),
        ("mqtt", mqtt, f"run the MQTT broker on 127.0.0.1:{MQTT_PORT} in this terminal"),
        ("backup", backup, "dump the databases and uploads to .data/backups"),
        ("restore", restore, "restore a backup (asks first when replacing live data)"),
        ("evaluate-systems", evaluate_systems, "measure latency, load, event lag and backlog drain"),
        ("restore-check", restore_check, "back up, restore into throwaway databases and compare with live"),
    ]:
        sub = commands.add_parser(name, help=text)
        sub.set_defaults(function=function)
        if name == "models":
            sub.add_argument("--only", choices=list(MODELS), help="download one model only")
        if name in ("setup", "demo", "generate", "seed", "reset", "index"):
            sub.add_argument("--size", choices=["small", "medium", "large"], default="medium")
        if name in ("reset", "restore"):
            sub.add_argument("--yes", action="store_true", help="skip the confirmation")
        if name == "restore":
            sub.add_argument("backup", help="folder name under .data/backups, or a full path")
            sub.add_argument(
                "--app", choices=[*APPS, "all"], default="all", help="which application to restore"
            )
            sub.add_argument(
                "--database", help="restore one --app into this database instead of the live one"
            )
        if name in ("test", "e2e", "journeys"):
            sub.add_argument("extra", nargs="*")
    args = parser.parse_args()
    load_env()
    args.function(args)


if __name__ == "__main__":
    main()
