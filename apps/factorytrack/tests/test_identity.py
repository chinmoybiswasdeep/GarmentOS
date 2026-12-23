"""The real identity lookup: FactoryTrack asks TextileFlow's /session over HTTP (here a local fake server)."""

from __future__ import annotations

import httpx
import pytest
from factorytrack import identity
from factorytrack.errors import Unauthenticated, Unavailable


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    from factorytrack import config

    monkeypatch.setenv("FACTORYTRACK_DATABASE_URL", "postgresql+psycopg://unused@127.0.0.1/unused")
    monkeypatch.setenv("FACTORYTRACK_DEVICE_SECRET", "unused")
    config.get_settings.cache_clear()
    identity._cache.clear()
    yield
    config.get_settings.cache_clear()


def transport(calls: list, role: str = "LOGISTICS_OPERATOR", status: int = 200):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.headers.get("cookie"))
        body = {"id": 9, "name": "Someone", "role": role, "factory_id": 1}
        return httpx.Response(status, json=body if status == 200 else {"code": "signed_out"})

    return httpx.MockTransport(handle)


@pytest.mark.parametrize(
    ("role", "perms"),
    [
        ("LOGISTICS_OPERATOR", ["floor.move", "floor.read", "floor.simulate"]),
        ("MERCHANDISER", ["floor.read"]),
        ("FINANCE_OFFICER", []),
    ],
)
def test_forwards_the_session_cookie_and_maps_the_role(role, perms):
    calls: list = []
    user = identity.lookup(f"token-{role}", transport(calls, role))
    assert calls == [f"textileflow_session=token-{role}"]
    assert user.permissions == perms


def test_answers_are_kept_briefly():
    calls: list = []
    identity.lookup("abc", transport(calls))
    identity.lookup("abc", transport(calls))
    assert len(calls) == 1


def test_signed_out_and_unreachable():
    with pytest.raises(Unauthenticated):
        identity.lookup("", transport([]))
    with pytest.raises(Unauthenticated):
        identity.lookup("expired", transport([], status=401))

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(Unavailable):
        identity.lookup("abc", httpx.MockTransport(down))
