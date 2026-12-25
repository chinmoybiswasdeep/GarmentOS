"""What FactoryTrack does with other applications' events.

- TextileFlow's order events keep a read-only copy of each order's status (`known_order`), so a batch can
  show what it is for and a batch for a cancelled order can be flagged.
- VisionQC's review decisions hold a batch: a person's REJECT of any of its inspections quarantines it, and
  FactoryTrack announces the hold, so TextileFlow learns of it. Only a person's review does this, never the
  model's recommendation alone. Accepting another image of the batch does not release it: a person with
  quality rights releases a hold explicitly (services.release_batch), with a reason.

Each handler returns "STALE" when the event is older than what was already applied (it arrived out of order),
or "NO_MATCH" when it names nothing held here; otherwise the change is applied.
"""

from __future__ import annotations

from typing import Any

from garmentos_contracts.events import (
    EventEnvelope,
    InventoryObservationDecided,
    OrderApproved,
    OrderCancelled,
    OrderCreated,
    OrderUpdated,
    QualityBatchQuarantined,
    QualityReviewCompleted,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from .context import outbox
from .models import (
    AuditLog,
    Batch,
    KnownOrder,
    LineageEvent,
    LineagePosting,
    Movement,
    MovementPosting,
    Station,
)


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
    batch.review_inspection_id = max(batch.review_inspection_id or 0, p.inspection_id)
    if p.disposition != "REJECT" or p.inspection_id in batch.held_inspections:
        return None  # an accepted image says nothing about the rest of the batch
    # Each rejection counts, whatever order the reviews arrive in; only a release clears them.
    batch.held_inspections = [*batch.held_inspections, p.inspection_id]
    if batch.status != "AVAILABLE":
        return None  # already on hold (the new rejection is recorded), or consumed or shipped
    batch.status = "QUARANTINED"
    station = db.get(Station, batch.station_id)
    db.add(
        AuditLog(
            factory_id=batch.factory_id,
            user_id=None,
            action="batch.quarantined",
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
    payload = QualityBatchQuarantined(
        batch_code=batch.code,
        order_ref=batch.order_ref or p.order_ref,
        inspection_id=p.inspection_id,
        disposition=p.disposition,
        station_code=station.code if station else "",
        material_ref=batch.material_ref,
        quantity=batch.quantity,
        uom=batch.uom,
        station_kind=station.kind if station else None,
    )
    outbox(
        db,
        batch.factory_id,
        env.correlation_id,
        "quality.batch.quarantined",
        payload,
        "batch",
        batch.code,
        causation_id=env.event_id,
    )
    return None


def observation_decided(db: Session, env: EventEnvelope, p: InventoryObservationDecided) -> str | None:
    """Keep TextileFlow's posting decision on one of our movements or lineage events. A decision is final:
    a repeat is stale."""
    if p.lineage_id is not None:
        event = db.scalar(
            select(LineageEvent).where(
                LineageEvent.id == p.lineage_id, LineageEvent.factory_id == env.factory_id
            )
        )
        if event is None:
            return "NO_MATCH"
        if db.get(LineagePosting, event.id) is not None:
            return "STALE"
        db.add(
            LineagePosting(
                lineage_id=event.id,
                factory_id=env.factory_id,
                decision=p.decision,
                reason=p.reason,
                ledger_ref=p.ledger_ref,
                event_id=str(env.event_id),
                decided_at=env.occurred_at,
            )
        )
        return None
    if p.movement_id is None:
        # The answer to a hold or release concerns no movement; TextileFlow lists it, FactoryTrack keeps nothing.
        return "IGNORED" if p.source_event_type.startswith("quality.batch.") else "NO_MATCH"
    movement = db.scalar(
        select(Movement)
        .join(Batch, Batch.id == Movement.batch_id)
        .where(
            Movement.id == p.movement_id, Movement.factory_id == env.factory_id, Batch.code == p.batch_code
        )
    )
    if movement is None:
        return "NO_MATCH"
    if db.get(MovementPosting, movement.id) is not None:
        return "STALE"
    db.add(
        MovementPosting(
            movement_id=movement.id,
            factory_id=env.factory_id,
            decision=p.decision,
            reason=p.reason,
            ledger_ref=p.ledger_ref,
            event_id=str(env.event_id),
            decided_at=env.occurred_at,
        )
    )
    return None


HANDLERS: dict[str, Any] = {
    "inventory.observation.decided": observation_decided,
    "order.created": order_created,
    "order.approved": order_approved,
    "order.updated": order_updated,
    "order.cancelled": order_cancelled,
    "quality.review.completed": review_completed,
}
