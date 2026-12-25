"""Settings every GarmentOS service refuses to start with, and the security headers every response carries.

Demo mode allows what a developer's laptop needs (plain HTTP on 127.0.0.1, demo passwords). FACTORY_PILOT is
the mode for a real site; a service in that mode refuses to start on a setting that is only safe locally, and
says which. Sending documents to a model server that is not on this machine is refused in every mode unless the
owner allows it explicitly.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from starlette.responses import Response

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
MIN_SECRET = 32

# For JSON answers. A file a browser may open on its own (an image, a PDF) gets the other headers but not this
# policy, which would stop the browser from showing it.
API_POLICY = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


def is_local(url: str) -> bool:
    return (urlsplit(url).hostname or "") in LOCAL_HOSTS


def secure(response: Response, https: bool = False) -> Response:
    """Add the security headers a route has not set itself."""
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    if response.headers.get("content-type", "").startswith("application/json"):
        response.headers.setdefault("Content-Security-Policy", API_POLICY)
        response.headers.setdefault("Cache-Control", "no-store")
    if https:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


def problems(
    mode: str,
    *,
    secrets: Mapping[str, str],
    urls: Mapping[str, str] | None = None,
    cookie_secure: bool | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """What makes these settings unsafe for a factory pilot. Empty in the demo modes."""
    if mode != "FACTORY_PILOT":
        return []
    env = os.environ if env is None else env
    found = [
        f"{name} must be at least {MIN_SECRET} characters"
        for name, value in secrets.items()
        if len(value) < MIN_SECRET
    ]
    if cookie_secure is False:
        found.append(
            "the session cookie must be marked Secure (TEXTILEFLOW_COOKIE_SECURE=true, behind HTTPS)"
        )
    for name, url in (urls or {}).items():
        if not is_local(url) and urlsplit(url).scheme != "https":
            found.append(f"{name} must use HTTPS when it is not on this machine")
    if env.get("DEMO_PASSWORD"):
        found.append("DEMO_PASSWORD is set: demo accounts belong to the demo modes only")
    return found


def refuse(service: str, mode: str, found: list[str]) -> None:
    if found:
        raise RuntimeError(f"{service} will not start in {mode} mode: " + "; ".join(found))


def remote_model_refused(llm_url: str, allowed: bool) -> str | None:
    """Documents go to the model server. One that is not on this machine needs the owner's explicit yes."""
    if is_local(llm_url) or allowed:
        return None
    return (
        f"TEXTILEFLOW_LLM_URL points to {urlsplit(llm_url).hostname}, which is not this machine, so document "
        "text would leave it. Set TEXTILEFLOW_ALLOW_REMOTE_LLM=true only if the owner has agreed to that"
    )
