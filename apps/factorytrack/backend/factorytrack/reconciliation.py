"""What FactoryTrack has observed, for TextileFlow's reconciliation report. Read-only.

The report compares these facts with TextileFlow's ledger decisions and copies and with VisionQC's
dispositions. Nothing here repairs anything: a missing answer is put right by replaying the event that
carried it (Event delivery), and a wrong record by a new, audited record in the service that owns it.
"""

from __future__ import annotations

from sqlalchemy import select

from .context import Context
from .identity import Perm
from .models import (
    AuditLog,
    Batch,
    KnownOrder,
    LineageEvent,
    LineagePosting,
    Movement,
    MovementPosting,
    Station,
    now,
)

LIMIT = 5000  # rows per list; the report says when a list was cut


def source(ctx: Context) -> dict:
    ctx.require(Perm.INTEGRATION_READ)
    stations = {s.id: s for s in ctx.db.scalars(select(Station).where(Station.factory_id == ctx.factory_id))}
    batches = list(
        ctx.db.scalars(
            select(Batch).where(Batch.factory_id == ctx.factory_id).order_by(Batch.id).limit(LIMIT)
        )
    )
    codes = {b.id: b.code for b in batches}
    moves = ctx.db.execute(
        select(Movement, MovementPosting)
        .outerjoin(MovementPosting, MovementPosting.movement_id == Movement.id)
        .where(Movement.factory_id == ctx.factory_id)
        .order_by(Movement.id.desc())
        .limit(LIMIT)
    ).all()
    lineage = ctx.db.execute(
        select(LineageEvent, LineagePosting)
        .outerjoin(LineagePosting, LineagePosting.lineage_id == LineageEvent.id)
        .where(
            LineageEvent.factory_id == ctx.factory_id,
            LineageEvent.op.in_(("SPLIT", "MERGE", "CONSUME", "PRODUCE")),
        )
        .order_by(LineageEvent.id.desc())
        .limit(LIMIT)
    ).all()
    releases = ctx.db.scalars(
        select(AuditLog)
        .where(AuditLog.factory_id == ctx.factory_id, AuditLog.action == "batch.released")
        .order_by(AuditLog.id)
        .limit(LIMIT)
    )
    orders = ctx.db.scalars(select(KnownOrder).where(KnownOrder.factory_id == ctx.factory_id).limit(LIMIT))
    return {
        "as_of": now(),
        "limit": LIMIT,
        "batches": [
            {
                "code": b.code,
                "material_ref": b.material_ref,
                "order_ref": b.order_ref,
                "quantity": str(b.quantity),
                "uom": b.uom,
                "status": b.status,
                "station": stations[b.station_id].code,
                "station_kind": stations[b.station_id].kind,
                "held_inspections": b.held_inspections,
            }
            for b in batches
        ],
        "movements": [
            {
                "id": m.id,
                "batch": codes.get(m.batch_id),
                "source": m.source,
                "at": m.moved_at,
                "posting": p.decision if p else "PENDING",
                "decided_at": p.decided_at if p else None,
            }
            for m, p in moves
        ],
        "lineage": [
            {"id": e.id, "op": e.op, "at": e.at, "posting": p.decision if p else "PENDING"}
            for e, p in lineage
        ],
        "releases": [
            {"batch": r.entity_id, "inspections": r.detail.get("inspections", []), "at": r.at}
            for r in releases
        ],
        "orders": [{"order_no": o.order_no, "status": o.status, "as_of": o.last_event_at} for o in orders],
    }
