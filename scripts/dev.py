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
PG_PORT = "54329"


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


def e2e(args: argparse.Namespace) -> None:
    """Browser tests against their own database, API and web build. The demo data is not touched.

    The API runs in OFFLINE_DEMO mode, whatever .env says, so the tests do not depend on a model.
    E2E_FULL_AI=1 runs it in FULL_AI mode instead, for e2e/ai-full.spec.ts (needs `make llm`).
    """
    os.environ["TEXTILEFLOW_MODE"] = "FULL_AI" if os.environ.get("E2E_FULL_AI") == "1" else "OFFLINE_DEMO"
    db_start()
    with admin_connection() as c:
        c.execute("DROP DATABASE IF EXISTS textileflow_e2e WITH (FORCE)")
        c.execute("DROP DATABASE IF EXISTS visionqc_e2e WITH (FORCE)")
        c.execute("DROP DATABASE IF EXISTS factorytrack_e2e WITH (FORCE)")
    create_database("textileflow_e2e", owner="textileflow")
    create_database("visionqc_e2e", owner="visionqc")
    create_database("factorytrack_e2e", owner="factorytrack")
    os.environ["FACTORYTRACK_DATABASE_URL"] = app_url(
        "factorytrack", os.environ["FACTORYTRACK_DB_PASSWORD"], "factorytrack_e2e"
    )
    os.environ["FACTORYTRACK_IDENTITY_URL"] = "http://127.0.0.1:8011/api/v1/session"
    for app, port in (("TEXTILEFLOW", 8011), ("VISIONQC", 8021), ("FACTORYTRACK", 8031)):
        os.environ[f"GARMENTOS_{app}_URL"] = (
            f"http://127.0.0.1:{port}"  # the relay delivers to the e2e services
        )
    os.environ["VISIONQC_DATABASE_URL"] = app_url(
        "visionqc", os.environ["VISIONQC_DB_PASSWORD"], "visionqc_e2e"
    )
    os.environ["VISIONQC_IMAGE_DIR"] = str(DATA / "visionqc-e2e-images")
    os.environ["VISIONQC_IDENTITY_URL"] = "http://127.0.0.1:8011/api/v1/session"
    shutil.rmtree(DATA / "visionqc-e2e-images", ignore_errors=True)
    if not (Path(os.environ["VISIONQC_MODEL_DIR"]) / "current").exists():
        fit_vision(args)  # the e2e tests inspect real images, so they need a fitted model
    os.environ["TEXTILEFLOW_DATABASE_URL"] = (
        os.environ["TEXTILEFLOW_DATABASE_URL"].rsplit("/", 1)[0] + "/textileflow_e2e"
    )
    shutil.rmtree(DATA / "uploads-e2e", ignore_errors=True)
    os.environ["TEXTILEFLOW_UPLOAD_DIR"] = str(DATA / "uploads-e2e")
    args.size = "small"
    migrate()
    seed(args)
    web_env = node_env() | {
        "TEXTILEFLOW_API_URL": "http://127.0.0.1:8011",
        "VISIONQC_API_URL": "http://127.0.0.1:8021",
        "FACTORYTRACK_API_URL": "http://127.0.0.1:8031",
        "VITE_OUT_DIR": "dist-e2e",
    }
    subprocess.run(["npx", "vite", "build"], cwd=FRONTEND, env=web_env, check=True, stdout=subprocess.DEVNULL)
    with (DATA / "e2e-api.log").open("w") as log:
        children = [
            subprocess.Popen([x if x != "8010" else "8011" for x in api_command()], stderr=log),
            subprocess.Popen(vqc_command("8021"), stderr=log),
            subprocess.Popen(ft_command("8031"), stderr=log),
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

    launch("api", api_command(), ROOT, os.environ.copy())
    launch("visionqc", vqc_command(), ROOT, os.environ.copy())
    launch("factorytrack", ft_command(), ROOT, os.environ.copy())
    launch("web", ["npm", "run", "dev"], FRONTEND, node_env())
    wait_for(
        "http://127.0.0.1:8010/ready",
        "http://127.0.0.1:8020/ready",
        "http://127.0.0.1:8030/ready",
        "http://localhost:3010/login",
    )
    # The relay last, once its consumers answer (it would retry anyway, but the log stays clean).
    launch("relay", [sys.executable, "scripts/relay.py"], ROOT, os.environ.copy())
    print(
        "Web: http://localhost:3010    API docs: http://localhost:8010/api/v1/docs    `make stop` stops them"
    )


def stop(_: argparse.Namespace) -> None:
    for name in ("web", "relay", "factorytrack", "visionqc", "api"):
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


def restore(args: argparse.Namespace) -> None:
    """Replace an application database with a backup. Restoring into another database name leaves the live one alone."""
    folder = (BACKUPS / args.backup) if not Path(args.backup).is_absolute() else Path(args.backup)
    dump = folder / "textileflow.dump"
    if not dump.exists():
        sys.exit(f"No textileflow.dump in {folder}")
    target = args.database
    live = target == "textileflow"
    if (
        live
        and not args.yes
        and input(
            f"This replaces all TextileFlow data and uploads with the backup in {folder.name}. Type 'restore' to continue: "
        )
        != "restore"
    ):
        sys.exit("Cancelled")
    db_start()
    with admin_connection() as c:
        c.execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
    create_database(target, owner="textileflow")
    url = app_url("textileflow", os.environ["TEXTILEFLOW_DB_PASSWORD"], target).replace("+psycopg", "")
    pg("pg_restore", "--no-owner", "--exit-on-error", f"--dbname={url}", str(dump))
    archive = folder / "textileflow-uploads.tar.gz"
    if live and archive.exists():
        uploads = Path(os.environ["TEXTILEFLOW_UPLOAD_DIR"])
        shutil.rmtree(uploads, ignore_errors=True)
        shutil.unpack_archive(archive, uploads)
    print(f"Restored {folder.name} into database {target}")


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
        ("backup", backup, "dump the databases and uploads to .data/backups"),
        ("restore", restore, "restore a backup (asks first when replacing live data)"),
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
            sub.add_argument("--database", default="textileflow", help="restore into this database instead")
        if name in ("test", "e2e"):
            sub.add_argument("extra", nargs="*")
    args = parser.parse_args()
    load_env()
    args.function(args)


if __name__ == "__main__":
    main()
