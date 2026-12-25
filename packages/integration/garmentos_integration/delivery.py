"""How an application's outbox is doing, and putting a dead event back in the queue.

Shared by the three applications; each exposes it under its own permission and records a replay in its own
audit log. Every query is limited to one factory, read from the envelope, since not every outbox table has a
factory column.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

LAG_SAMPLE = 200  # latest published events used for the delivery lag


def _mine(outbox: Any, factory_id: int):
    return outbox.envelope["factory_id"].as_integer() == factory_id


def metrics(db: Session, outbox: Any, factory_id: int, now: datetime) -> dict[str, Any]:
    """Backlog, its age, failures, dead letters and the time from writing an event to delivering it."""
    mine = _mine(outbox, factory_id)
    waiting = (outbox.published_at.is_(None), outbox.dead_at.is_(None))
    pending, failing, oldest = db.execute(
        select(
            func.count(),
            func.count().filter(outbox.attempts > 0),
            func.min(outbox.created_at),
        ).where(mine, *waiting)
    ).one()
    dead = db.scalar(select(func.count()).where(mine, outbox.dead_at.is_not(None))) or 0
    published = db.scalar(select(func.count()).where(mine, outbox.published_at.is_not(None))) or 0
    recent = db.execute(
        select(outbox.created_at, outbox.published_at)
        .where(mine, outbox.published_at.is_not(None))
        .order_by(outbox.published_at.desc())
        .limit(LAG_SAMPLE)
    ).all()
    lags = sorted((p - c).total_seconds() for c, p in recent)
    return {
        "pending": pending,
        "failing": failing,
        "dead": dead,
        "published": published,
        "oldest_pending_age_s": round((now - oldest).total_seconds(), 1) if oldest else None,
        "lag_median_s": round(median(lags), 3) if lags else None,
        "lag_max_s": round(lags[-1], 3) if lags else None,
        "lag_sample": len(lags),
        "last_published_at": recent[0][1] if recent else None,
    }


def _view(row: Any) -> dict[str, Any]:
    return {
        "event_id": row.event_id,
        "event_type": row.event_type,
        "entity": f"{row.envelope.get('entity_type')} {row.envelope.get('entity_id')}",
        "created_at": row.created_at,
        "attempts": row.attempts,
        "last_attempt_at": row.last_attempt_at,
        "last_error": row.last_error,
        "dead_at": row.dead_at,
    }


def problems(db: Session, outbox: Any, factory_id: int, limit: int = 50) -> list[dict[str, Any]]:
    """Dead events first, then events still being retried, newest first within each."""
    rows = db.scalars(
        select(outbox)
        .where(_mine(outbox, factory_id), outbox.published_at.is_(None), outbox.attempts > 0)
        .order_by(outbox.dead_at.is_(None), outbox.id.desc())
        .limit(limit)
    )
    return [_view(r) for r in rows]


class NotDead(Exception):
    """Only an event the relay gave up on can be replayed; one still being retried is already queued."""


def replay(db: Session, outbox: Any, factory_id: int, event_id: str) -> dict[str, Any]:
    """Put a dead event back in the queue with a fresh retry budget. The same event id is sent again, so a
    consumer that did apply it after all ignores the repeat. Returns the event as it was before the replay."""
    row = db.scalar(
        select(outbox).where(_mine(outbox, factory_id), outbox.event_id == event_id).with_for_update()
    )
    if row is None:
        raise LookupError(event_id)
    if row.dead_at is None:
        raise NotDead(event_id)
    before = _view(row)
    row.dead_at, row.attempts, row.last_attempt_at = None, 0, None
    return before


TRACE_LIMIT = 500


def trace(
    db: Session, outbox: Any, inbox: Any | None, audit: Any, factory_id: int, cid: str
) -> dict[str, Any]:
    """Everything this application recorded under one correlation id: the events it wrote, the events it
    received with their outcome and any repeats, and its audit entries. The id is copied from a request to the
    events it causes and from each event to the events its handling causes, so the three applications' traces
    together follow one business action."""
    sent = db.scalars(
        select(outbox)
        .where(_mine(outbox, factory_id), outbox.envelope["correlation_id"].as_string() == cid)
        .order_by(outbox.id)
        .limit(TRACE_LIMIT)
    )
    received: Any = (
        db.scalars(
            select(inbox)
            .where(inbox.factory_id == factory_id, inbox.correlation_id == cid)
            .order_by(inbox.received_at)
            .limit(TRACE_LIMIT)
        )
        if inbox is not None
        else []
    )
    audited = db.scalars(
        select(audit)
        .where(audit.factory_id == factory_id, audit.correlation_id == cid)
        .order_by(audit.id)
        .limit(TRACE_LIMIT)
    )
    return {
        "correlation_id": cid,
        "limit": TRACE_LIMIT,
        "sent": [
            {
                "event_id": r.event_id,
                "event_type": r.event_type,
                "entity": f"{r.envelope.get('entity_type')} {r.envelope.get('entity_id')}",
                "causation_id": r.envelope.get("causation_id"),
                "occurred_at": r.envelope.get("occurred_at"),
                "published_at": r.published_at,
                "attempts": r.attempts,
                "dead_at": r.dead_at,
            }
            for r in sent
        ],
        "received": [
            {
                "event_id": r.event_id,
                "event_type": r.event_type,
                "producer": r.producer,
                "outcome": r.outcome,
                "repeats": r.repeats,
                "received_at": r.received_at,
            }
            for r in received
        ],
        "audit": [
            {"action": a.action, "entity": f"{a.entity_type} {a.entity_id}", "at": a.at} for a in audited
        ],
    }
