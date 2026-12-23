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
