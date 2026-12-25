"""Who is calling. TextileFlow owns users and sessions; VisionQC forwards the caller's session cookie to
TextileFlow's /session API and keeps the answer for a short while. It never reads TextileFlow's database.

VisionQC's own permissions are derived here from the TextileFlow role.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass
from enum import StrEnum

import httpx

from .config import get_settings
from .errors import Unauthenticated, Unavailable

COOKIE = "textileflow_session"


class Perm(StrEnum):
    READ = "quality.read"
    INSPECT = "quality.inspect"  # submit images
    REVIEW = "quality.review"  # decide what happens to an inspected item
    MODEL = "quality.model"  # choose which fitted model version inspects (switch or roll back)
    INTEGRATION_READ = "integration.read"  # delivery metrics and failed events
    INTEGRATION_REPLAY = "integration.replay"  # put an event the relay gave up on back in the queue


_BOSS = {"FACTORY_OWNER", "ADMINISTRATOR"}
GRANTS: dict[Perm, set[str]] = {
    Perm.READ: _BOSS
    | {"QUALITY_INSPECTOR", "PRODUCTION_MANAGER", "MERCHANDISER", "WAREHOUSE_OPERATOR", "READ_ONLY_AUDITOR"},
    Perm.INSPECT: _BOSS | {"QUALITY_INSPECTOR", "PRODUCTION_MANAGER"},
    Perm.REVIEW: _BOSS | {"QUALITY_INSPECTOR"},
    Perm.MODEL: {"ADMINISTRATOR"},
    Perm.INTEGRATION_READ: _BOSS | {"READ_ONLY_AUDITOR"},
    Perm.INTEGRATION_REPLAY: {"ADMINISTRATOR"},
}


@dataclass(frozen=True)
class User:
    id: int
    name: str
    role: str
    factory_id: int

    @property
    def permissions(self) -> list[str]:
        return sorted(p.value for p, roles in GRANTS.items() if self.role in roles)

    def can(self, perm: Perm) -> bool:
        return self.role in GRANTS[perm]


_cache: dict[str, tuple[float, User]] = {}
_lock = threading.Lock()


def lookup(token: str, transport: httpx.BaseTransport | None = None) -> User:
    if not token:
        raise Unauthenticated("signed_out", "Sign in to continue")
    key = hashlib.sha256(token.encode()).hexdigest()
    s = get_settings()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    try:
        with httpx.Client(transport=transport, timeout=5, cookies={COOKIE: token}) as client:
            r = client.get(s.identity_url)
    except httpx.HTTPError as e:
        raise Unavailable("identity_unreachable", "Cannot reach TextileFlow to check who is signed in") from e
    if r.status_code == 401:
        raise Unauthenticated("signed_out", "Sign in to continue")
    if r.status_code != 200:
        raise Unavailable(
            "identity_error", f"TextileFlow answered {r.status_code} when asked who is signed in"
        )
    d = r.json()
    user = User(int(d["id"]), str(d["name"]), str(d["role"]), int(d.get("factory_id", 1)))
    with _lock:
        _cache[key] = (time.monotonic() + s.identity_cache_seconds, user)
        if len(_cache) > 1000:  # bound memory; expired and old entries go first
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:500]:
                _cache.pop(k, None)
    return user
