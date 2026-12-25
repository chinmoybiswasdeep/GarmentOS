"""Settings a pilot refuses, the guard on sending documents off the machine, and the headers every answer gets."""

from __future__ import annotations

from garmentos_integration.hardening import API_POLICY, problems, remote_model_refused, secure
from starlette.responses import JSONResponse, Response

GOOD = "x" * 32


def test_the_demo_modes_accept_local_settings():
    for mode in ("OFFLINE_DEMO", "FULL_AI"):
        assert problems(mode, secrets={"S": "short"}, cookie_secure=False, env={"DEMO_PASSWORD": "pw"}) == []


def test_a_pilot_names_every_setting_that_is_only_safe_locally():
    found = problems(
        "FACTORY_PILOT",
        secrets={"JWT": GOOD, "EVENT": "short"},
        urls={
            "LOCAL": "http://127.0.0.1:8010/x",
            "SECURE": "https://identity.example/x",
            "PLAIN": "http://identity.example/x",
        },
        cookie_secure=False,
        env={"DEMO_PASSWORD": "demo"},
    )
    assert found == [
        "EVENT must be at least 32 characters",
        "the session cookie must be marked Secure (TEXTILEFLOW_COOKIE_SECURE=true, behind HTTPS)",
        "PLAIN must use HTTPS when it is not on this machine",
        "DEMO_PASSWORD is set: demo accounts belong to the demo modes only",
    ]
    assert problems("FACTORY_PILOT", secrets={"JWT": GOOD}, cookie_secure=True, env={}) == []


def test_documents_go_to_another_machine_only_when_the_owner_allowed_it():
    assert remote_model_refused("http://127.0.0.1:8090/v1", allowed=False) is None
    assert remote_model_refused("http://localhost:8090/v1", allowed=False) is None
    refused = remote_model_refused("https://models.example/v1", allowed=False)
    assert refused and "models.example" in refused and "TEXTILEFLOW_ALLOW_REMOTE_LLM" in refused
    assert remote_model_refused("https://models.example/v1", allowed=True) is None


def test_headers_are_added_without_overriding_a_route_and_the_policy_only_on_json():
    data = secure(JSONResponse({"a": 1}))
    assert data.headers["x-content-type-options"] == "nosniff" and data.headers["x-frame-options"] == "DENY"
    assert (
        data.headers["content-security-policy"] == API_POLICY and data.headers["cache-control"] == "no-store"
    )
    assert "strict-transport-security" not in data.headers
    image = secure(
        Response(b"png", media_type="image/png", headers={"Cache-Control": "private, max-age=60"}), https=True
    )
    assert "content-security-policy" not in image.headers  # a browser could not show the image on its own
    assert (
        image.headers["cache-control"] == "private, max-age=60"
        and image.headers["referrer-policy"] == "no-referrer"
    )
    assert image.headers["strict-transport-security"] == "max-age=31536000"
