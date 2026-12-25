"""Every test gets its own database, cloned from a migrated and seeded template. Nothing is mocked."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parent.parent / "backend"
PASSWORD = "correct horse battery"
EVENT_SECRET = "test-event-secret"


@pytest.fixture(scope="session")
def base_url():
    value = os.environ.get("TEXTILEFLOW_DATABASE_URL")
    if not value:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set TEXTILEFLOW_DATABASE_URL")
    return make_url(value)


@pytest.fixture(scope="session")
def admin():
    """A superuser connection, used only to create and drop test databases. The app never gets it."""
    url = os.environ.get("GARMENTOS_ADMIN_DATABASE_URL")
    if not url:
        pytest.fail("Run the tests with `python scripts/dev.py test`, or set GARMENTOS_ADMIN_DATABASE_URL")
    with psycopg.connect(url, autocommit=True) as connection:
        yield connection


@pytest.fixture(scope="session")
def dataset(tmp_path_factory):
    from garmentos_demo_data.cli import write_dataset
    from garmentos_demo_data.config import preset

    out = tmp_path_factory.mktemp("synth") / "small"
    write_dataset(preset("small"), out)
    return out


@pytest.fixture(scope="session")
def template(base_url, admin, dataset):
    from sqlalchemy import create_engine
    from textileflow.ai import embeddings
    from textileflow.seed import create_demo_users, load_dataset, load_knowledge

    name = f"tf_template_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" OWNER "{base_url.username}"')
    admin_url = make_url(os.environ["GARMENTOS_ADMIN_DATABASE_URL"]).set(database=name)
    with psycopg.connect(admin_url.render_as_string(hide_password=False), autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector")  # needs a superuser, like in setup
    url = base_url.set(database=name)
    env = os.environ | {"TEXTILEFLOW_DATABASE_URL": url.render_as_string(hide_password=False)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)
    engine = create_engine(url)
    load_dataset(engine, dataset / "textileflow")
    create_demo_users(engine, PASSWORD)
    if embeddings.available():  # without the model, the search tests fail and say why
        load_knowledge(engine, dataset / "knowledge")
    engine.dispose()
    yield name
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def app(base_url, admin, template, tmp_path, monkeypatch):
    from textileflow import config, db, security
    from textileflow.api.app import create_app

    name = f"tf_test_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template}" OWNER "{base_url.username}"')
    monkeypatch.setenv(
        "TEXTILEFLOW_DATABASE_URL", base_url.set(database=name).render_as_string(hide_password=False)
    )
    monkeypatch.setenv("TEXTILEFLOW_JWT_SECRET", "t" * 40)
    monkeypatch.setenv("TEXTILEFLOW_UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("GARMENTOS_EVENT_SECRET", EVENT_SECRET)
    security.throttle._hits.clear()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    yield create_app()
    db.get_engine().dispose()
    config.get_settings.cache_clear()
    db.get_engine.cache_clear()
    admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def engine(app):
    from textileflow.db import get_engine

    return get_engine()


@pytest.fixture
def as_role(app):
    """Return a signed-in client for a role, for example ``as_role("merchandiser")``."""
    clients = {}

    def sign_in(role: str) -> TestClient:
        if role not in clients:
            c = TestClient(app, headers={"X-Requested-With": "textileflow"})
            r = c.post("/api/v1/session", data={"email": f"{role}@demo.example", "password": PASSWORD})
            assert r.status_code == 200, r.text
            clients[role] = c
        return clients[role]

    return sign_in


@pytest.fixture
def merch(as_role):
    return as_role("merchandiser")


@pytest.fixture
def owner(as_role):
    return as_role("factory.owner")


@pytest.fixture
def new_order(merch):
    """Create a draft order for a product, by default 100 pieces of one SKU."""

    def make(quantity: int = 100, product_id: int = 1, ref: str = "TEST-1") -> dict:
        product = merch.get(f"/api/v1/products/{product_id}").json()
        buyer = merch.get("/api/v1/buyers").json()["items"][0]
        r = merch.post(
            "/api/v1/orders",
            json={
                "buyer_id": buyer["id"],
                "buyer_po_ref": ref,
                "currency": buyer["currency"],
                "order_date": "2026-12-15",
                "delivery_date": "2027-03-01",
                "lines": [{"sku_id": product["skus"][0]["id"], "quantity": quantity, "unit_price": "5.25"}],
            },
        )
        assert r.status_code == 201, r.text
        return merch.get(f"/api/v1/orders/{r.json()['id']}").json()

    return make


@pytest.fixture
def act():
    def run(client, order: dict, action: str, reason: str = "", expect: int = 200) -> dict:
        r = client.post(
            f"/api/v1/orders/{order['id']}/actions/{action}",
            json={"version": order["version"], "reason": reason},
        )
        assert r.status_code == expect, r.text
        return client.get(f"/api/v1/orders/{order['id']}").json() if expect == 200 else r.json()

    return run


@pytest.fixture
def approve():
    def run(
        client,
        approval_id: int,
        version: int,
        decision: str = "approve",
        comment: str = "",
        expect: int = 200,
    ) -> dict:
        r = client.post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"decision": decision, "version": version, "comment": comment},
        )
        assert r.status_code == expect, r.text
        return r.json()

    return run


@pytest.fixture
def search_model():
    from textileflow.ai import embeddings

    if not embeddings.available():
        pytest.fail(
            "Document search tests need the embedding model: run `python scripts/dev.py models --only embed`"
        )


@pytest.fixture
def deliver(app):
    """deliver(producer, event_type, payload, ...) -> the response to a signed event, as a relay sends it."""
    from garmentos_contracts.events import build_event
    from garmentos_integration.signing import PRODUCER, REQUESTED_WITH, SIGNATURE, sign

    client = TestClient(app)

    def send(producer, event_type, payload, *, at=None, secret=EVENT_SECRET, envelope=None):
        env = envelope or build_event(
            payload,
            event_type=event_type,
            producer=producer,
            factory_id=1,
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


@pytest.fixture
def other_factory(engine, app):
    """A signed-in owner of a second factory."""
    from textileflow.security import hash_password

    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO factory (id, code, name, labour_cost_per_minute_usd, overhead_rate) VALUES (2,'OTHER','Other',0.05,0.1)"
            )
        )
        c.execute(
            text(
                "INSERT INTO app_user (factory_id,email,full_name,role,password_hash,is_active) VALUES (2,'b@other.example','B','FACTORY_OWNER',:h,true)"
            ),
            {"h": hash_password("pw-for-other")},
        )
    c = TestClient(app, headers={"X-Requested-With": "textileflow"})
    assert (
        c.post("/api/v1/session", data={"email": "b@other.example", "password": "pw-for-other"}).status_code
        == 200
    )
    return c
