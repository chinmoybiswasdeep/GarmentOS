"""FactoryTrack tests run on a real PostgreSQL database cloned from a migrated, seeded template. The one
stand-in is identity: tests choose the signed-in user directly instead of asking TextileFlow;
test_identity.py covers the real lookup over HTTP."""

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
BACKEND = ROOT / "apps/factorytrack/backend"
SECRET = "test-device-secret"
EVENT_SECRET = "test-event-secret"


@pytest.fixture(scope="session")
def base_url():
    value = os.environ.get("FACTORYTRACK_DATABASE_URL")
    if not value:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set FACTORYTRACK_DATABASE_URL")
    return make_url(value)


@pytest.fixture(scope="session")
def admin():
    url = os.environ.get("GARMENTOS_ADMIN_DATABASE_URL")
    if not url:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set GARMENTOS_ADMIN_DATABASE_URL")
    with psycopg.connect(url, autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="session")
def template(base_url, admin):
    name = f"ft_template_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" OWNER "{base_url.username}"')
    url = base_url.set(database=name).render_as_string(hide_password=False)
    env = os.environ | {"FACTORYTRACK_DATABASE_URL": url, "FACTORYTRACK_DEVICE_SECRET": SECRET}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    from factorytrack.seed import load
    from sqlalchemy import create_engine

    engine = create_engine(base_url.set(database=name))
    load(engine)
    engine.dispose()
    yield name
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


USERS = {
    "logistics": (9, "Logistics Operator", "LOGISTICS_OPERATOR"),
    "owner": (1, "Factory Owner", "FACTORY_OWNER"),
    "merchandiser": (3, "Merchandiser", "MERCHANDISER"),
    "finance": (6, "Finance Officer", "FINANCE_OFFICER"),
    "quality": (7, "Quality Inspector", "QUALITY_INSPECTOR"),
    "admin": (2, "Administrator", "ADMINISTRATOR"),
    "auditor": (10, "Read-only Auditor", "READ_ONLY_AUDITOR"),
}


@pytest.fixture
def app(base_url, admin, template, monkeypatch):
    from factorytrack import config, db
    from factorytrack.api import create_app

    name = f"ft_test_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}" OWNER "{base_url.username}"')
    monkeypatch.setenv(
        "FACTORYTRACK_DATABASE_URL", base_url.set(database=name).render_as_string(hide_password=False)
    )
    monkeypatch.setenv("FACTORYTRACK_DEVICE_SECRET", SECRET)
    monkeypatch.setenv("GARMENTOS_EVENT_SECRET", EVENT_SECRET)
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    yield create_app()
    db.get_engine().dispose()
    db.get_engine.cache_clear()
    config.get_settings.cache_clear()
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def as_user(app):
    """as_user("logistics") -> a client signed in as that role."""
    from factorytrack.api import current_user
    from factorytrack.identity import User

    def pick(request: Request) -> User:
        uid, name, role = USERS[request.headers["x-test-user"]]
        return User(uid, name, role, int(request.headers.get("x-test-factory", "1")))

    app.dependency_overrides[current_user] = pick

    def make(who: str, factory: int = 1) -> TestClient:
        """A client for a role; factory=2 signs in to a second factory, which has no records."""
        return TestClient(
            app,
            headers={"X-Requested-With": "factorytrack", "X-Test-User": who, "X-Test-Factory": str(factory)},
        )

    return make


@pytest.fixture
def device(app):
    """device("QR-CUT") -> a client that sends as that virtual reader, with its real credential."""
    from factorytrack.services import device_token

    def make(code: str, token: str | None = None) -> TestClient:
        token = token or device_token(SECRET, 1, code)
        return TestClient(
            app, headers={"X-Requested-With": "factorytrack", "Authorization": f"Device 1:{code}:{token}"}
        )

    return make


@pytest.fixture
def sql(app):
    """Run SQL on the test database, for checks the API does not expose."""
    from factorytrack.db import get_engine
    from sqlalchemy import text

    def run(statement: str, **params):
        with get_engine().begin() as c:
            result = c.execute(text(statement), params)
            return result.all() if result.returns_rows else result.rowcount

    return run


@pytest.fixture
def deliver(app):
    """deliver(producer, event_type, payload, ...) -> the response to a signed event, as a relay sends it."""
    from garmentos_contracts.events import build_event
    from garmentos_integration.signing import PRODUCER, REQUESTED_WITH, SIGNATURE, sign

    client = TestClient(app)

    def send(producer, event_type, payload, *, at=None, secret=EVENT_SECRET, envelope=None, factory_id=1):
        env = envelope or build_event(
            payload,
            event_type=event_type,
            producer=producer,
            factory_id=factory_id,
            correlation_id="test-correlation",
            entity_type="test",
            entity_id="1",
        )
        if at is not None:
            env = env.model_copy(update={"occurred_at": at})
        body = env.model_dump_json().encode()
        headers = {
            "Content-Type": "application/json",
            PRODUCER: producer,
            SIGNATURE: sign(secret, producer, body),
            "X-Requested-With": REQUESTED_WITH,
        }
        response = client.post("/api/v1/events", content=body, headers=headers)
        response.envelope = env
        return response

    return send
