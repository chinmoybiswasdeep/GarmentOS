"""Who is calling. TextileFlow owns users and sessions; FactoryTrack forwards the caller's session cookie to
TextileFlow's /session API and keeps the answer for a short while. It never reads TextileFlow's database.
(The same lookup as VisionQC's; each application keeps its own copy so neither depends on the other.)

FactoryTrack's own permissions are derived here from the TextileFlow role.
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
    READ = "floor.read"
    MOVE = "floor.move"  # register batches and record movements by hand
    SIMULATE = "floor.simulate"  # run and save transport simulations
    RELEASE = "floor.release"  # lift a hold that a rejected inspection put on a batch
    TRANSPORT = (
        "floor.transport"  # raise, dispatch and report transport tasks; send virtual vehicles to charge
    )
    INTEGRATION_READ = "integration.read"  # delivery metrics and failed events
    INTEGRATION_REPLAY = "integration.replay"  # put an event the relay gave up on back in the queue


_BOSS = {"FACTORY_OWNER", "ADMINISTRATOR"}
GRANTS: dict[Perm, set[str]] = {
    Perm.READ: _BOSS
    | {
        "PRODUCTION_MANAGER",
        "WAREHOUSE_OPERATOR",
        "LOGISTICS_OPERATOR",
        "QUALITY_INSPECTOR",
        "MERCHANDISER",
        "READ_ONLY_AUDITOR",
    },
    Perm.MOVE: _BOSS | {"WAREHOUSE_OPERATOR", "LOGISTICS_OPERATOR", "PRODUCTION_MANAGER"},
    Perm.SIMULATE: _BOSS | {"PRODUCTION_MANAGER", "LOGISTICS_OPERATOR"},
    Perm.RELEASE: _BOSS | {"QUALITY_INSPECTOR"},
    Perm.TRANSPORT: _BOSS | {"WAREHOUSE_OPERATOR", "LOGISTICS_OPERATOR", "PRODUCTION_MANAGER"},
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
