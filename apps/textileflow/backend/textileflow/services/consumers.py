"""What TextileFlow does with other applications' events: it keeps read-only copies, shown on orders.

- FactoryTrack's batch events: where each batch is and whether it is on hold (`floor_batch`); splits,
  merges and consumption change the copies' quantities, and a part split from a received roll remembers
  that roll (`received_as`), so a later hold on the part finds the roll's goods receipt.
- VisionQC's inspection and review events: the model's recommendation and a person's decision
  (`quality_result`).

Each movement observation, hold and release also gets TextileFlow's posting decision
(services/floor_posting.py), which is stored and sent back to FactoryTrack; a physical hold is the one that
moves ledger stock (to quarantine). Nothing here changes an order's status. Each handler returns "STALE"
when the event is older than what was already applied to the copy; its posting decision is still made, since
the movement happened.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from garmentos_contracts.events import (
    EventEnvelope,
    MaterialConsumed,
    MaterialMerged,
    MaterialMoved,
    MaterialReceived,
    MaterialSplit,
    QualityBatchHold,
    QualityBatchQuarantined,
    QualityBatchReleased,
    QualityInspectionCompleted,
    QualityReviewCompleted,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..context import Context
from ..models import FloorBatch, QualityResult
from . import floor_posting


def _batch(db: Session, env: EventEnvelope, code: str) -> FloorBatch | None:
    return db.scalar(
        select(FloorBatch)
        .where(FloorBatch.factory_id == env.factory_id, FloorBatch.batch_code == code)
        .with_for_update()
    )


def material_received(db: Session, env: EventEnvelope, p: MaterialReceived) -> str | None:
    floor_posting.record(
        db,
        env,
        batch_code=p.batch_code,
        movement_id=p.movement_id,
        material_ref=p.material_ref,
        order_ref=p.order_ref,
        from_station=None,
        to_station=p.station_code,
        observed_at=p.received_at,
        decision=floor_posting.decide_received(db, env.factory_id, p),
    )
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
    floor_posting.record(
        db,
        env,
        batch_code=p.batch_code,
        movement_id=p.movement_id,
        material_ref=p.material_ref,
        order_ref=p.order_ref,
        from_station=p.from_station,
        to_station=p.to_station,
        observed_at=p.moved_at,
        decision=floor_posting.decide_moved(db, env.factory_id, p),
    )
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


def _less(row: FloorBatch | None, quantity: Decimal, gone: str) -> None:
    """Take a quantity off a copy; at zero the batch no longer exists on the floor."""
    if row is None or row.quantity is None:
        return
    row.quantity = max(row.quantity - quantity, Decimal(0))
    if row.quantity == 0:
        row.status = gone


def _part(
    db: Session,
    env: EventEnvelope,
    code: str,
    like: FloorBatch | None,
    quantity: Decimal,
    uom: str,
    station: str,
    at: datetime,
    **kw: str | None,
) -> FloorBatch:
    row = _batch(db, env, code)
    if row is None:
        row = FloorBatch(factory_id=env.factory_id, batch_code=code, station=station, last_moved_at=at)
        db.add(row)
    row.quantity, row.uom, row.station = quantity, uom, station
    row.description = like.description if like is not None else row.description
    row.order_ref = kw.get("order_ref") or row.order_ref
    row.received_as = kw.get("received_as")
    row.quarantined_by = kw.get("quarantined_by")
    return row


def material_split(db: Session, env: EventEnvelope, p: MaterialSplit) -> str | None:
    floor_posting.record(
        db,
        env,
        batch_code=p.batch_code,
        movement_id=None,
        material_ref=p.material_ref,
        order_ref=p.order_ref,
        from_station=None,
        to_station=p.station_code,
        observed_at=p.at,
        decision=floor_posting.decide_split(db, env.factory_id, p),
        lineage_id=p.lineage_id,
    )
    parent = _batch(db, env, p.batch_code)
    origin = (parent.received_as if parent is not None else None) or p.batch_code
    held = floor_posting.held_in_ledger(db, env.factory_id, parent)
    for part in p.parts:
        _part(
            db,
            env,
            part.batch_code,
            parent,
            part.quantity,
            p.uom,
            p.station_code,
            p.at,
            order_ref=p.order_ref,
            received_as=origin,
            quarantined_by=held,
        )
    if parent is not None:
        parent.quantity = p.remaining
        if p.remaining == 0:
            parent.status = "SPLIT"
    return None


def material_merged(db: Session, env: EventEnvelope, p: MaterialMerged) -> str | None:
    floor_posting.record(
        db,
        env,
        batch_code=p.batch_code,
        movement_id=None,
        material_ref=p.material_ref,
        order_ref=p.order_ref,
        from_station=None,
        to_station=p.station_code,
        observed_at=p.at,
        decision=floor_posting.decide_merged(db, env.factory_id, p),
        lineage_id=p.lineage_id,
    )
    origins = set()
    held = set()
    first = None
    for i in p.inputs:
        row = _batch(db, env, i.batch_code)
        first = first or row
        origins.add((row.received_as if row is not None else None) or i.batch_code)
        held.add(floor_posting.held_in_ledger(db, env.factory_id, row))
        _less(row, i.quantity, "MERGED")
    _part(
        db,
        env,
        p.batch_code,
        first,
        p.quantity,
        p.uom,
        p.station_code,
        p.at,
        order_ref=p.order_ref,
        received_as=origins.pop() if len(origins) == 1 else None,
        # Held once only if every input's material is already in quarantine; a mix is not tracked.
        quarantined_by=next(iter(held)) if len(held) == 1 and None not in held else None,
    )
    return None


def material_consumed(db: Session, env: EventEnvelope, p: MaterialConsumed) -> str | None:
    floor_posting.record(
        db,
        env,
        batch_code=p.inputs[0].batch_code,
        movement_id=None,
        material_ref=next((i.material_ref for i in p.inputs if i.material_ref), None),
        order_ref=p.order_ref,
        from_station=None,
        to_station=p.station_code,
        observed_at=p.at,
        decision=floor_posting.decide_consumed(db, env.factory_id, p),
        lineage_id=p.lineage_id,
    )
    for i in p.inputs:
        _less(_batch(db, env, i.batch_code), i.quantity, "CONSUMED")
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


def _decide_hold(
    db: Session, env: EventEnvelope, p: QualityBatchHold, decision: floor_posting.Decision
) -> None:
    floor_posting.record(
        db,
        env,
        batch_code=p.batch_code,
        movement_id=None,
        material_ref=p.material_ref,
        order_ref=p.order_ref,
        from_station=None,
        to_station=p.station_code,
        observed_at=env.occurred_at,
        decision=decision,
    )


def quarantined(db: Session, env: EventEnvelope, p: QualityBatchQuarantined) -> str | None:
    # The ledger is judged whatever the copy says: a hold that arrives after a later release still holds the
    # stock, which then waits for a person's disposition rather than slipping back into use.
    _decide_hold(db, env, p, floor_posting.decide_quarantined(Context.for_event(db, env), p))
    return _hold(db, env, p, "QUARANTINED")


def released(db: Session, env: EventEnvelope, p: QualityBatchReleased) -> str | None:
    _decide_hold(db, env, p, floor_posting.decide_released(Context.for_event(db, env), p))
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
    "material.split": material_split,
    "material.merged": material_merged,
    "material.consumed": material_consumed,
    "quality.batch.quarantined": quarantined,
    "quality.batch.released": released,
    "quality.inspection.completed": inspection_completed,
    "quality.review.completed": review_completed,
}
