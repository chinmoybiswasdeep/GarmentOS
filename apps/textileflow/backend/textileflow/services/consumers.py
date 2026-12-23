"""What TextileFlow does with other applications' events: it keeps read-only copies, shown on orders.

- FactoryTrack's batch events: where each batch is and whether it is on hold (`floor_batch`).
- VisionQC's inspection and review events: the model's recommendation and a person's decision
  (`quality_result`).

Nothing here changes TextileFlow's stock ledger or an order's status: those stay under TextileFlow's own
rules and people. Each handler returns "STALE" when the event is older than what was already applied.
"""

from __future__ import annotations

from typing import Any

from garmentos_contracts.events import (
    EventEnvelope,
    MaterialMoved,
    MaterialReceived,
    QualityBatchQuarantined,
    QualityBatchReleased,
    QualityInspectionCompleted,
    QualityReviewCompleted,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import FloorBatch, QualityResult


def _batch(db: Session, env: EventEnvelope, code: str) -> FloorBatch | None:
    return db.scalar(
        select(FloorBatch)
        .where(FloorBatch.factory_id == env.factory_id, FloorBatch.batch_code == code)
        .with_for_update()
    )


def material_received(db: Session, env: EventEnvelope, p: MaterialReceived) -> str | None:
    row = _batch(db, env, p.batch_code)
    if row is None:
        row = FloorBatch(
            factory_id=env.factory_id,
            batch_code=p.batch_code,
            station=p.station_code,
            last_moved_at=p.received_at,
        )
        db.add(row)
    elif p.received_at <= row.last_moved_at:
        # A move arrived first; keep its place, but fill in what only the registration carries.
        row.station = row.station or p.station_code
    else:
        row.station, row.last_moved_at = p.station_code, p.received_at
    row.description, row.quantity, row.uom = p.description, p.quantity, p.uom
    row.order_ref = p.order_ref or row.order_ref
    return None


def material_moved(db: Session, env: EventEnvelope, p: MaterialMoved) -> str | None:
    row = _batch(db, env, p.batch_code)
    if row is None:  # the registration has not arrived yet; it fills in the rest when it does
        db.add(
            FloorBatch(
                factory_id=env.factory_id,
                batch_code=p.batch_code,
                order_ref=p.order_ref,
                station=p.to_station,
                last_moved_at=p.moved_at,
            )
        )
        return None
    if p.moved_at <= row.last_moved_at:
        return "STALE"
    row.station, row.last_moved_at = p.to_station, p.moved_at
    row.order_ref = row.order_ref or p.order_ref
    return None


def _hold(
    db: Session, env: EventEnvelope, p: QualityBatchQuarantined | QualityBatchReleased, status: str
) -> str | None:
    row = _batch(db, env, p.batch_code)
    if row is None:
        row = FloorBatch(
            factory_id=env.factory_id,
            batch_code=p.batch_code,
            order_ref=p.order_ref,
            station=p.station_code,
            last_moved_at=env.occurred_at,
        )
        db.add(row)
    elif row.hold_changed_at is not None and env.occurred_at <= row.hold_changed_at:
        return "STALE"  # FactoryTrack held or released it later than this event says
    row.status, row.hold_inspection_id, row.hold_changed_at = status, p.inspection_id, env.occurred_at
    row.hold_reason = p.reason if status == "AVAILABLE" else None
    return None


def quarantined(db: Session, env: EventEnvelope, p: QualityBatchQuarantined) -> str | None:
    return _hold(db, env, p, "QUARANTINED")


def released(db: Session, env: EventEnvelope, p: QualityBatchReleased) -> str | None:
    return _hold(db, env, p, "AVAILABLE")


def _ref(value: str | None) -> str | None:
    """Batch codes as FactoryTrack keeps them (it upper-cases labels), so a typed reference still matches."""
    return value.strip().upper() if value and value.strip() else None


def _result(db: Session, env: EventEnvelope, inspection_id: int) -> QualityResult:
    row = db.scalar(
        select(QualityResult)
        .where(QualityResult.factory_id == env.factory_id, QualityResult.inspection_id == inspection_id)
        .with_for_update()
    )
    if row is None:
        row = QualityResult(factory_id=env.factory_id, inspection_id=inspection_id, model_version="")
        db.add(row)
    return row


def inspection_completed(db: Session, env: EventEnvelope, p: QualityInspectionCompleted) -> str | None:
    row = _result(db, env, p.inspection_id)
    row.batch_ref, row.order_ref, row.station_code = _ref(p.batch_ref), p.order_ref, p.station_code
    row.status, row.decision, row.score = p.status, p.decision, p.score
    row.model_version, row.inspected_at = p.model_version, env.occurred_at
    return None


def review_completed(db: Session, env: EventEnvelope, p: QualityReviewCompleted) -> str | None:
    row = _result(db, env, p.inspection_id)
    row.batch_ref = row.batch_ref or _ref(p.batch_ref)
    row.order_ref = row.order_ref or p.order_ref
    row.decision = row.decision or p.model_decision
    row.model_version = row.model_version or p.model_version
    row.disposition, row.reviewed_at = p.disposition, env.occurred_at
    return None


HANDLERS: dict[str, Any] = {
    "material.received": material_received,
    "material.moved": material_moved,
    "quality.batch.quarantined": quarantined,
    "quality.batch.released": released,
    "quality.inspection.completed": inspection_completed,
    "quality.review.completed": review_completed,
}
