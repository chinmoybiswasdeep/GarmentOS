"""What FactoryTrack does with other applications' events.

- TextileFlow's order events keep a read-only copy of each order's status (`known_order`), so a batch can
  show what it is for and a batch for a cancelled order can be flagged.
- VisionQC's review decisions hold or release a batch: a person's REJECT quarantines it; a later ACCEPT or
  repair recommendation releases it. FactoryTrack then announces the hold, so TextileFlow learns of it.
  Only a person's review does this, never the model's recommendation alone.

Each handler returns "STALE" when the event is older than what was already applied (it arrived out of order),
or "NO_MATCH" when it names nothing held here; otherwise the change is applied.
"""

from __future__ import annotations

from typing import Any

from garmentos_contracts.events import (
    EventEnvelope,
    OrderApproved,
    OrderCancelled,
    OrderCreated,
    OrderUpdated,
    QualityBatchQuarantined,
    QualityBatchReleased,
    QualityReviewCompleted,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from .context import outbox
from .models import AuditLog, Batch, KnownOrder, Station


def _order(db: Session, env: EventEnvelope, order_no: str, **fields: Any) -> str | None:
    row = db.scalar(
        select(KnownOrder)
        .where(KnownOrder.factory_id == env.factory_id, KnownOrder.order_no == order_no)
        .with_for_update()
    )
    if row is None:
        row = KnownOrder(
            factory_id=env.factory_id, order_no=order_no, status="UNKNOWN", last_event_at=env.occurred_at
        )
        db.add(row)
    elif env.occurred_at < row.last_event_at:
        return "STALE"
    for k, v in fields.items():
        if v is not None:
            setattr(row, k, v)
    row.last_event_at = env.occurred_at
    return None


def order_created(db: Session, env: EventEnvelope, p: OrderCreated) -> str | None:
    return _order(
        db, env, p.order_no, status="CREATED", buyer_code=p.buyer_code, delivery_date=p.delivery_date
    )


def order_approved(db: Session, env: EventEnvelope, p: OrderApproved) -> str | None:
    return _order(db, env, p.order_no, status="APPROVED")


def order_updated(db: Session, env: EventEnvelope, p: OrderUpdated) -> str | None:
    return _order(db, env, p.order_no, status=p.status)


def order_cancelled(db: Session, env: EventEnvelope, p: OrderCancelled) -> str | None:
    return _order(db, env, p.order_no, status="CANCELLED")


def review_completed(db: Session, env: EventEnvelope, p: QualityReviewCompleted) -> str | None:
    if not p.batch_ref:
        return "NO_MATCH"
    batch = db.scalar(
        select(Batch)
        .where(Batch.factory_id == env.factory_id, Batch.code == p.batch_ref.strip().upper())
        .with_for_update()
    )
    if batch is None:
        return "NO_MATCH"
    if batch.review_inspection_id is not None and p.inspection_id <= batch.review_inspection_id:
        return "STALE"  # a decision on an older inspection; the newer one stands
    batch.review_inspection_id = p.inspection_id
    hold = p.disposition == "REJECT"
    if hold == (batch.status == "QUARANTINED") or batch.status not in ("AVAILABLE", "QUARANTINED"):
        return None  # already in the right state, or consumed or shipped
    batch.status = "QUARANTINED" if hold else "AVAILABLE"
    station = db.get(Station, batch.station_id)
    db.add(
        AuditLog(
            factory_id=batch.factory_id,
            user_id=None,
            action="batch.quarantined" if hold else "batch.released",
            entity_type="batch",
            entity_id=batch.code,
            detail={
                "inspection_id": p.inspection_id,
                "reviewer_id": p.reviewer_id,
                "event_id": str(env.event_id),
            },
            correlation_id=env.correlation_id,
        )
    )
    payload = (QualityBatchQuarantined if hold else QualityBatchReleased)(
        batch_code=batch.code,
        order_ref=batch.order_ref or p.order_ref,
        inspection_id=p.inspection_id,
        disposition=p.disposition,
        station_code=station.code if station else "",
    )
    outbox(
        db,
        batch.factory_id,
        env.correlation_id,
        "quality.batch.quarantined" if hold else "quality.batch.released",
        payload,
        "batch",
        batch.code,
        causation_id=env.event_id,
    )
    return None


HANDLERS: dict[str, Any] = {
    "order.created": order_created,
    "order.approved": order_approved,
    "order.updated": order_updated,
    "order.cancelled": order_cancelled,
    "quality.review.completed": review_completed,
}
