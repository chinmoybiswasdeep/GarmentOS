"""VisionQC tests run on a real PostgreSQL database and a real fitted PatchCore model (a small one, fitted
on 24 synthetic images). The one stand-in is identity: tests choose the signed-in user directly instead of
asking TextileFlow; test_identity.py covers the real lookup over HTTP."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "apps/visionqc/backend"
BACKBONE = ROOT / ".tools/models/vision"


@pytest.fixture(scope="session")
def base_url():
    value = os.environ.get("VISIONQC_DATABASE_URL")
    if not value:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set VISIONQC_DATABASE_URL")
    return make_url(value)


@pytest.fixture(scope="session")
def admin():
    url = os.environ.get("GARMENTOS_ADMIN_DATABASE_URL")
    if not url:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set GARMENTOS_ADMIN_DATABASE_URL")
    with psycopg.connect(url, autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="session")
def fabric(tmp_path_factory):
    from garmentos_demo_data.fabric import write_fabric

    out = tmp_path_factory.mktemp("fabric")
    write_fabric(out, seed=7)
    return out


@pytest.fixture(scope="session")
def models_dir(fabric, tmp_path_factory):
    from visionqc.vision.inspector import fit

    if not (BACKBONE / "resnet18-v1-7.onnx").exists():
        pytest.fail("The vision backbone is missing. Run `python scripts/dev.py models --only vision`")
    folder = tmp_path_factory.mktemp("models")
    fit(fabric, BACKBONE, folder, train_limit=24, bank_size=300)
    return folder


@pytest.fixture(scope="session")
def template(base_url, admin):
    name = f"vqc_template_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" OWNER "{base_url.username}"')
    env = os.environ | {
        "VISIONQC_DATABASE_URL": base_url.set(database=name).render_as_string(hide_password=False)
    }
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    from sqlalchemy import create_engine
    from visionqc.seed import load

    engine = create_engine(base_url.set(database=name))
    load(engine)
    engine.dispose()
    yield name
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


USERS = {
    "inspector": (7, "Quality Inspector", "QUALITY_INSPECTOR"),
    "reviewer": (8, "Factory Owner", "FACTORY_OWNER"),
    "merchandiser": (3, "Merchandiser", "MERCHANDISER"),
    "finance": (6, "Finance Officer", "FINANCE_OFFICER"),
    "admin": (2, "Administrator", "ADMINISTRATOR"),
    "auditor": (10, "Read-only Auditor", "READ_ONLY_AUDITOR"),
}


@pytest.fixture
def app(base_url, admin, template, models_dir, tmp_path, monkeypatch):
    from visionqc import config, db, services
    from visionqc.api import create_app

    name = f"vqc_test_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}" OWNER "{base_url.username}"')
    monkeypatch.setenv(
        "VISIONQC_DATABASE_URL", base_url.set(database=name).render_as_string(hide_password=False)
    )
    monkeypatch.setenv("VISIONQC_MODEL_DIR", str(models_dir))
    monkeypatch.setenv("VISIONQC_IMAGE_DIR", str(tmp_path / "images"))
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    services._inspector = None
    yield create_app()
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    config.get_settings.cache_clear()
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def as_user(app):
    """as_user("inspector") -> a client signed in as that role."""
    from visionqc.api import current_user
    from visionqc.identity import User

    def pick(request: Request) -> User:
        uid, name, role = USERS[request.headers["x-test-user"]]
        return User(uid, name, role, int(request.headers.get("x-test-factory", "1")))

    app.dependency_overrides[current_user] = pick

    def make(who: str, factory: int = 1) -> TestClient:
        """A client for a role; factory=2 signs in to a second factory, which has no records."""
        return TestClient(
            app, headers={"X-Requested-With": "visionqc", "X-Test-User": who, "X-Test-Factory": str(factory)}
        )

    return make


@pytest.fixture(scope="session")
def labels(fabric):
    import json

    return [json.loads(line) for line in (fabric / "ground_truth/fabric_labels.jsonl").open()]


@pytest.fixture
def sql_audit(app):
    """sql_audit(action) -> the detail of each audit row with that action, oldest first."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from visionqc.db import get_engine
    from visionqc.models import AuditLog

    def rows(action: str) -> list[dict]:
        with Session(get_engine()) as db:
            return [
                a.detail
                for a in db.scalars(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.id))
            ]

    return rows
