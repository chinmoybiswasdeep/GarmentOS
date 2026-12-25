from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from .config import get_settings
from .models import Role as R

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("no such user")


class Perm(StrEnum):
    READ = "read"
    ORDER_WRITE = "order.write"
    CATALOGUE_WRITE = "catalogue.write"
    PROCUREMENT_WRITE = "procurement.write"
    PROCUREMENT_APPROVE = "procurement.approve"
    ORDER_APPROVE = "order.approve"
    ORDER_PRODUCE = "order.produce"
    PLAN_APPROVE = "plan.approve"
    ORDER_SHIP = "order.ship"
    DOCUMENT_WRITE = "document.write"
    STOCK_WRITE = "stock.write"
    STOCK_APPROVE = "stock.approve"
    QUARANTINE_DECIDE = "quarantine.decide"
    FINANCE_READ = "finance.read"
    FINANCE_WRITE = "finance.write"
    AUDIT_READ = "audit.read"
    INTEGRATION_READ = "integration.read"  # delivery metrics and failed events
    INTEGRATION_REPLAY = "integration.replay"  # put an event the relay gave up on back in the queue
    ALERT_ACK = "alert.ack"  # acknowledge or resolve an alert in the Control Tower inbox


_BOSS = {R.OWNER, R.ADMIN}
GRANTS: dict[Perm, set[R]] = {
    Perm.READ: set(R),
    Perm.ORDER_WRITE: _BOSS | {R.MERCHANDISER},
    Perm.CATALOGUE_WRITE: _BOSS | {R.MERCHANDISER},
    Perm.PROCUREMENT_WRITE: _BOSS | {R.PROCUREMENT},
    Perm.PROCUREMENT_APPROVE: _BOSS,
    Perm.ORDER_APPROVE: _BOSS,
    Perm.ORDER_PRODUCE: _BOSS | {R.PRODUCTION},
    Perm.PLAN_APPROVE: _BOSS,
    Perm.ORDER_SHIP: _BOSS | {R.LOGISTICS},
    Perm.DOCUMENT_WRITE: _BOSS | {R.MERCHANDISER, R.PROCUREMENT, R.FINANCE},
    Perm.STOCK_WRITE: _BOSS | {R.WAREHOUSE},
    Perm.STOCK_APPROVE: _BOSS | {R.PRODUCTION},
    # Taking material out of quarantine is a quality decision; the requester can never decide it.
    Perm.QUARANTINE_DECIDE: _BOSS | {R.QUALITY},
    Perm.FINANCE_READ: _BOSS | {R.FINANCE, R.MERCHANDISER, R.AUDITOR},
    Perm.FINANCE_WRITE: _BOSS | {R.FINANCE},
    Perm.AUDIT_READ: _BOSS | {R.AUDITOR},
    Perm.INTEGRATION_READ: _BOSS | {R.AUDITOR},
    Perm.INTEGRATION_REPLAY: {R.ADMIN},
    Perm.ALERT_ACK: _BOSS | {R.PRODUCTION, R.QUALITY, R.WAREHOUSE, R.LOGISTICS},
}


def allowed(role: str, permission: Perm) -> bool:
    return role in GRANTS[permission]


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Unknown users cost the same time as known ones, so timing does not reveal which emails exist."""
    try:
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except VerificationError:
        return False


def issue_token(user_id: int) -> str:
    s = get_settings()
    expires = datetime.now(UTC) + timedelta(minutes=s.session_minutes)
    return jwt.encode({"sub": str(user_id), "exp": expires}, s.jwt_secret.get_secret_value(), "HS256")


def read_token(token: str) -> int | None:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            ["HS256"],
            options={"require": ["exp", "sub"]},
        )
        return int(claims["sub"])
    except (jwt.PyJWTError, ValueError):
        return None


class LoginThrottle:
    """Per-process sliding window. Several workers would need a shared store such as Redis."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def blocked(self, key: str) -> bool:
        now, hits = time.monotonic(), self._hits[key]
        while hits and now - hits[0] > 60:
            hits.popleft()
        return len(hits) >= get_settings().login_attempts_per_minute

    def failed(self, key: str) -> None:
        self._hits[key].append(time.monotonic())


throttle = LoginThrottle()


# Departments whose documents each role may search. The filter is applied in the database query, before
# ranking, so a document outside these departments can never reach a prompt or an answer.
DEPARTMENTS = ("finance", "procurement", "quality", "production", "warehouse")
DOCUMENT_ACCESS: dict[str, tuple[str, ...]] = {
    R.OWNER: DEPARTMENTS,
    R.ADMIN: DEPARTMENTS,
    R.AUDITOR: DEPARTMENTS,
    R.FINANCE: ("finance", "procurement"),
    R.PROCUREMENT: ("procurement", "quality", "warehouse", "finance"),
    R.MERCHANDISER: ("procurement", "production", "quality"),
    R.PRODUCTION: ("production", "quality", "warehouse"),
    R.QUALITY: ("quality", "production", "warehouse"),
    R.WAREHOUSE: ("warehouse", "quality"),
    R.LOGISTICS: ("warehouse",),
}


# Read rights of the applications that own the copies; tests compare them with FactoryTrack's and VisionQC's.
FLOOR_READERS = {"FACTORY_OWNER", "ADMINISTRATOR"} | {
    "PRODUCTION_MANAGER",
    "WAREHOUSE_OPERATOR",
    "LOGISTICS_OPERATOR",
    "QUALITY_INSPECTOR",
    "MERCHANDISER",
    "READ_ONLY_AUDITOR",
}
QUALITY_READERS = {"FACTORY_OWNER", "ADMINISTRATOR"} | {
    "QUALITY_INSPECTOR",
    "PRODUCTION_MANAGER",
    "MERCHANDISER",
    "WAREHOUSE_OPERATOR",
    "READ_ONLY_AUDITOR",
}
