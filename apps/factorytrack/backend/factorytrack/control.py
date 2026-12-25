"""What the Control Tower reads from FactoryTrack: key figures with their definitions, and the floor history of
an order's or a batch's labels for its timeline. Reading only."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from .context import Context
from .identity import Perm
from .models import (
    AuditLog,
    Batch,
    Device,
    LineageEntry,
    LineageEvent,
    Movement,
    Station,
    TransportTask,
    TransportTaskEvent,
    now,
)
from .services import floor, health
from .transport import OPEN

AUDITED = {
    "batch.registered": "registered",
    "batch.quarantined": "put on hold after a rejection in VisionQC",
    "batch.held": "put on hold by a person for a missed rejection",
    "batch.released": "released from hold",
    "batch.moved_by_hand": "moved by hand",
}


def kpis(ctx: Context) -> dict[str, Any]:
    ctx.require(Perm.READ)
    at = now()
    backlog = ctx.db.scalar(
        select(func.count()).where(TransportTask.factory_id == ctx.factory_id, TransportTask.state.in_(OPEN))
    )
    held = ctx.db.scalar(
        select(func.count()).where(Batch.factory_id == ctx.factory_id, Batch.status == "QUARANTINED")
    )
    devices = ctx.db.scalars(select(Device).where(Device.factory_id == ctx.factory_id)).all()
    down = sum(health(d, at) != "ONLINE" for d in devices)
    alerts = len(floor(ctx)["alerts"])
    return {
        "application": "factorytrack",
        "as_of": at,
        "mode": "Simulated readers and virtual vehicles",
        "metrics": [
            {
                "key": "transport_backlog",
                "label": "Transport tasks open",
                "value": backlog,
                "unit": "count",
                "definition": "Moves raised and not yet completed or cancelled.",
                "calculation": "count of tasks QUEUED, ASSIGNED, PICKUP, IN_TRANSIT or DELIVERED",
                "source": "FactoryTrack transport task",
                "time_range": "Now",
                "drilldown": "/floor/transport",
                "detail": None,
            },
            {
                "key": "batches_on_hold",
                "label": "Batches on hold on the floor",
                "value": held,
                "unit": "count",
                "definition": "Batches a person rejected and nobody has released.",
                "calculation": "count of batches with status QUARANTINED",
                "source": "FactoryTrack batch",
                "time_range": "Now",
                "drilldown": "/floor",
                "detail": None,
            },
            {
                "key": "readers_down",
                "label": "Readers not reporting",
                "value": down,
                "unit": "count",
                "definition": "Label readers offline or never seen.",
                "calculation": "count of devices whose last report is older than the online window, or absent",
                "source": "FactoryTrack device",
                "time_range": "Now",
                "drilldown": "/floor",
                "detail": f"of {len(devices)}",
            },
            {
                "key": "floor_alerts",
                "label": "Floor alerts",
                "value": alerts,
                "unit": "count",
                "definition": "Readers offline, unknown or late reads, reads of held or gone batches, batches "
                "of cancelled orders, holds.",
                "calculation": "count of the alerts on the floor page",
                "source": "FactoryTrack scan, device and batch",
                "time_range": "Now",
                "drilldown": "/floor",
                "detail": None,
            },
        ],
    }


def timeline(ctx: Context, order: str | None, batch: str | None) -> dict[str, Any]:
    """Movements, holds, releases, genealogy changes and transport steps of an order's batches, or of one
    batch and the batches it came from or became, oldest first."""
    ctx.require(Perm.READ)
    query = select(Batch).where(Batch.factory_id == ctx.factory_id)
    if batch:
        root = ctx.db.scalar(query.where(Batch.code == batch.strip().upper()))
        ids = {root.id} if root else set()
        if root:  # one step either way in its genealogy
            events = select(LineageEntry.event_id).where(LineageEntry.batch_id == root.id)
            ids |= set(ctx.db.scalars(select(LineageEntry.batch_id).where(LineageEntry.event_id.in_(events))))
        batches = ctx.db.scalars(query.where(Batch.id.in_(ids))).all() if ids else []
    elif order:
        batches = ctx.db.scalars(query.where(Batch.order_ref == order).limit(200)).all()
    else:
        batches = []
    by_id = {b.id: b for b in batches}
    codes = {
        s.id: s.code for s in ctx.db.scalars(select(Station).where(Station.factory_id == ctx.factory_id))
    }
    out: list[dict[str, Any]] = []
    if by_id:
        for m in ctx.db.scalars(select(Movement).where(Movement.batch_id.in_(by_id)).order_by(Movement.id)):
            where = f"{codes.get(m.from_station_id, '?')} to " if m.from_station_id else "at "
            out.append(
                {
                    "at": m.moved_at,
                    "kind": "movement",
                    "entity": by_id[m.batch_id].code,
                    "text": f"{by_id[m.batch_id].code} {where}{codes.get(m.to_station_id, '?')} ({m.source.lower()})",
                    "link": f"/floor/batches/{by_id[m.batch_id].code}",
                }
            )
        for a in ctx.db.scalars(
            select(AuditLog)
            .where(AuditLog.factory_id == ctx.factory_id, AuditLog.entity_type == "batch")
            .where(AuditLog.entity_id.in_([b.code for b in batches]), AuditLog.action.in_(AUDITED))
            .order_by(AuditLog.id)
        ):
            reason = a.detail.get("reason") or a.detail.get("note")
            out.append(
                {
                    "at": a.at,
                    "kind": a.action.split(".", 1)[1],
                    "entity": a.entity_id,
                    "text": f"{a.entity_id} {AUDITED[a.action]}" + (f": {reason}" if reason else ""),
                    "link": f"/floor/batches/{a.entity_id}",
                }
            )
        changes = ctx.db.execute(
            select(LineageEvent, LineageEntry)
            .join(LineageEntry, LineageEntry.event_id == LineageEvent.id)
            .where(LineageEntry.batch_id.in_(by_id), LineageEvent.op != "RECEIVE")
            .order_by(LineageEvent.id)
        ).all()
        for e, line in changes:
            word = "gave" if line.direction == "OUT" else "got"
            out.append(
                {
                    "at": e.at,
                    "kind": e.op.lower(),
                    "entity": by_id[line.batch_id].code,
                    "text": f"{e.op.capitalize()}: {by_id[line.batch_id].code} {word} {line.quantity} {line.uom}",
                    "link": f"/floor/batches/{by_id[line.batch_id].code}",
                }
            )
        steps = ctx.db.execute(
            select(TransportTaskEvent, TransportTask.batch_id)
            .join(TransportTask, TransportTask.id == TransportTaskEvent.task_id)
            .where(TransportTask.batch_id.in_(by_id))
            .order_by(TransportTaskEvent.id)
        ).all()
        for s, batch_id in steps:
            if batch_id is None:  # the query asks for tasks of these batches only
                continue
            out.append(
                {
                    "at": s.at,
                    "kind": "transport",
                    "entity": by_id[batch_id].code,
                    "text": f"Transport task {s.task_id}: {(s.from_state or 'new').lower()} to {s.to_state.lower()}",
                    "link": "/floor/transport",
                }
            )
    return {
        "application": "factorytrack",
        "as_of": now(),
        "batches": [{"code": b.code, "status": b.status, "order_ref": b.order_ref} for b in batches],
        "events": out,
    }
