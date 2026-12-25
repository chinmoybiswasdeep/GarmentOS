"""The real identity lookup: VisionQC asks TextileFlow's /session over HTTP (here a local fake server)."""

from __future__ import annotations

import httpx
import pytest
from visionqc import identity
from visionqc.errors import Unauthenticated, Unavailable


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    from visionqc import config

    monkeypatch.setenv("VISIONQC_DATABASE_URL", "postgresql+psycopg://unused@127.0.0.1/unused")
    config.get_settings.cache_clear()
    identity._cache.clear()
    yield
    config.get_settings.cache_clear()


def transport(calls: list, status: int = 200):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers.get("cookie"))
        body = {"id": 7, "name": "Quality Inspector", "role": "QUALITY_INSPECTOR", "factory_id": 1}
        return httpx.Response(status, json=body if status == 200 else {"code": "signed_out"})

    return httpx.MockTransport(handle)


def test_forwards_the_session_cookie_and_maps_the_role():
    calls: list = []
    user = identity.lookup("abc", transport(calls))
    assert calls == ["textileflow_session=abc"]
    assert user.permissions == ["quality.inspect", "quality.read", "quality.review"]


def test_answers_are_kept_briefly():
    calls: list = []
    identity.lookup("abc", transport(calls))
    identity.lookup("abc", transport(calls))
    assert len(calls) == 1


def test_signed_out_and_unreachable():
    with pytest.raises(Unauthenticated):
        identity.lookup("", transport([]))
    with pytest.raises(Unauthenticated):
        identity.lookup("expired", transport([], 401))

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(Unavailable):
        identity.lookup("abc", httpx.MockTransport(down))


# --- hardening (WP17) ------------------------------------------------------------------------------------------


def test_every_answer_carries_the_security_headers(app):
    from fastapi.testclient import TestClient

    anonymous = TestClient(app)
    for r in (
        anonymous.get("/ready"),
        anonymous.get("/api/v1/kpis"),
        anonymous.post("/api/v1/events", json={}),
    ):
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY", (
            r.url
        )
        assert r.headers["content-security-policy"].startswith("default-src 'none'")


def test_a_factory_pilot_refuses_to_start_on_local_settings(app, monkeypatch):
    import pytest
    from visionqc import config
    from visionqc.api import create_app

    monkeypatch.setenv("VISIONQC_MODE", "FACTORY_PILOT")
    monkeypatch.setenv("VISIONQC_IDENTITY_URL", "http://identity.example/api/v1/session")
    monkeypatch.setenv("GARMENTOS_EVENT_SECRET", "short")
    config.get_settings.cache_clear()  # the app fixture clears it again afterwards
    with pytest.raises(RuntimeError) as refused:
        create_app()
    assert str(refused.value).startswith("VisionQC will not start in FACTORY_PILOT mode")
    assert "VISIONQC_IDENTITY_URL must use HTTPS when it is not on this machine" in str(refused.value)
    assert "GARMENTOS_EVENT_SECRET must be at least 32 characters" in str(refused.value)


def test_a_database_outage_answers_503_and_says_to_try_again(app):
    """A lost database connection is not a bug in the request: 503, a plain reason and the correlation id."""
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import OperationalError
    from visionqc.db import get_session

    def unreachable():
        raise OperationalError("SELECT 1", {}, ConnectionRefusedError("connection refused"))
        yield  # pragma: no cover

    app.dependency_overrides[get_session] = unreachable
    try:
        r = TestClient(app).get("/ready", headers={"X-Correlation-ID": "outage-test-0001"})
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == "database_unavailable" and body["correlation_id"] == "outage-test-0001"
    assert "refused" not in body["message"]  # the driver's text stays in the log
