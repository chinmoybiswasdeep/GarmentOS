"""How TextileFlow's events reach the other applications, and replaying one the relay gave up on."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Path, Request
from garmentos_integration import delivery
from pydantic import BaseModel, Field

from ..errors import Conflict, NotFound
from ..models import AuditLog, InboxEvent, OutboxEvent
from ..security import Perm
from ..services import reconciliation as reconcile
from .deps import COOKIE, Ctx, requires

router = APIRouter(prefix="/integration", tags=["integration"])


@router.get("/delivery", dependencies=[requires(Perm.INTEGRATION_READ)])
def status(ctx: Ctx) -> dict:
    return {
        "application": "textileflow",
        "metrics": delivery.metrics(ctx.db, OutboxEvent, ctx.factory_id, datetime.now(UTC)),
        "problems": delivery.problems(ctx.db, OutboxEvent, ctx.factory_id),
    }


@router.get("/trace/{correlation_id}", dependencies=[requires(Perm.INTEGRATION_READ)])
def trace(ctx: Ctx, correlation_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{8,64}$")]) -> dict:
    """What TextileFlow recorded under one correlation id: events sent and received, and audit entries."""
    return {"application": "textileflow"} | delivery.trace(
        ctx.db, OutboxEvent, InboxEvent, AuditLog, ctx.factory_id, correlation_id
    )


class ReplayIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/delivery/{event_id}/replay", dependencies=[requires(Perm.INTEGRATION_REPLAY)])
def replay(ctx: Ctx, event_id: str, body: ReplayIn) -> dict:
    try:
        before = delivery.replay(ctx.db, OutboxEvent, ctx.factory_id, event_id)
    except LookupError as e:
        raise NotFound(f"Event {event_id}") from e
    except delivery.NotDead as e:
        raise Conflict(
            "not_dead", "The relay is still trying this event; only a dead one can be replayed"
        ) from e
    ctx.audit(
        "event.replayed",
        "outbox_event",
        event_id,
        event_type=before["event_type"],
        last_error=before["last_error"],
        attempts=before["attempts"],
        reason=body.reason.strip(),
    )
    return {"event_id": event_id, "queued": True}


@router.get("/reconciliation", dependencies=[requires(Perm.INTEGRATION_READ)])
def reconciliation(ctx: Ctx, request: Request) -> dict:
    """Do the three applications' records still agree? Reads each through its API as the caller."""
    return reconcile.run(ctx, request.cookies.get(COOKIE, ""), datetime.now(UTC))
