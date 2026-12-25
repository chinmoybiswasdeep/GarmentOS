"""FactoryTrack rules: batches, device scans, movements, the floor view and saved simulations.

A scan moves a batch only if it is new (by event id), dated after the batch's last movement, and from a
different station. Every scan is stored with its outcome, so duplicates, late and unknown reads stay
visible. A simulation reads the layout and writes only `sim_run`.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from garmentos_contracts.events import (
    MaterialMoved,
    MaterialReceived,
    QualityBatchQuarantined,
    QualityBatchReleased,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import layout as layouts
from .config import get_settings
from .context import Context, outbox
from .errors import Conflict, DomainError, NotFound, Unauthenticated
from .identity import Perm
from .models import Batch, Device, KnownOrder, Movement, MovementPosting, Scan, SimRun, Station, now
from .sim import engine

CODE = re.compile(r"[A-Z0-9][A-Z0-9-]{2,39}")
HOLD_STATIONS = {"INSPECTION", "QC"}  # where a batch on hold may go
GONE = {"CONSUMED", "SHIPPED", "SPLIT", "MERGED"}  # no longer on the floor; its label moves nothing
UNITS = {"KG", "M", "PCS", "BUNDLE", "CTN", "ROLL"}


# --- devices -----------------------------------------------------------------------------------------------
def device_token(secret: str, factory_id: int, code: str) -> str:
    """Each device's credential: an HMAC of its identity under the server's secret, so none is stored."""
    return hmac.new(secret.encode(), f"{factory_id}:{code}".encode(), hashlib.sha256).hexdigest()


def authenticate_device(db: Session, header: str) -> Device:
    """`Authorization: Device <factory_id>:<code>:<token>`."""
    parts = header.removeprefix("Device ").split(":") if header.startswith("Device ") else []
    if len(parts) != 3 or not parts[0].isdigit():
        raise Unauthenticated("device_unknown", "A device must send its code and token")
    factory_id, code, token = int(parts[0]), parts[1], parts[2]
    expected = device_token(get_settings().device_secret, factory_id, code)
    device = db.scalar(select(Device).where(Device.factory_id == factory_id, Device.code == code))
    if device is None or not hmac.compare_digest(expected, token):
        raise Unauthenticated("device_unknown", "Unknown device or wrong token")
    return device


def heartbeat(db: Session, device: Device) -> dict:
    device.last_seen_at = now()
    return {"device": device.code, "seen_at": device.last_seen_at}


def health(device: Device, at: datetime) -> str:
    if device.last_seen_at is None:
        return "NEVER_SEEN"
    fresh = at - device.last_seen_at <= timedelta(seconds=get_settings().device_online_seconds)
    return "ONLINE" if fresh else "OFFLINE"


# --- scans and movements ---------------------------------------------------------------------------------
def record_scan(
    db: Session, device: Device, event_id: UUID, label: str, scanned_at: datetime, correlation_id: str
) -> tuple[dict, bool]:
    """Store one read. Returns (the scan, whether it was new). A repeated event id changes nothing."""
    existing = db.scalar(
        select(Scan).where(Scan.factory_id == device.factory_id, Scan.event_id == str(event_id))
    )
    if existing is not None:
        return scan_view(db, existing), False
    received = now()
    if scanned_at > received + timedelta(seconds=get_settings().clock_skew_seconds):
        raise DomainError("clock_ahead", "The scan is dated in the future; check the device clock")
    device.last_seen_at = received
    code = label.strip().upper()
    batch = db.scalar(
        select(Batch).where(Batch.factory_id == device.factory_id, Batch.code == code).with_for_update()
    )
    if batch is None:
        outcome = "UNKNOWN_LABEL"
    elif batch.status in GONE:
        outcome = "GONE"  # an old label read after the batch was split, merged, used up or shipped
    elif scanned_at < batch.last_moved_at:
        outcome = "LATE"  # an older read arriving after a newer one: kept, but it does not move the batch
    elif batch.station_id == device.station_id:
        outcome = "SAME_PLACE"
    elif batch.status == "QUARANTINED" and db.get_one(Station, device.station_id).kind not in HOLD_STATIONS:
        outcome = "HELD"  # seen away from inspection while on hold: kept and flagged, but not moved
    else:
        outcome = "MOVED"
    scan = Scan(
        factory_id=device.factory_id,
        event_id=str(event_id),
        device_id=device.id,
        station_id=device.station_id,
        label=label[:80],
        batch_id=batch.id if batch else None,
        scanned_at=scanned_at,
        received_at=received,
        outcome=outcome,
    )
    try:
        with db.begin_nested():
            db.add(scan)
            db.flush()
    except IntegrityError:
        # The same event arrived twice at once; the other request stored it.
        db.expunge(scan)
        existing = db.scalar(
            select(Scan).where(Scan.factory_id == device.factory_id, Scan.event_id == str(event_id))
        )
        if existing is None:
            raise
        return scan_view(db, existing), False
    if outcome == "MOVED" and batch is not None:
        _move(db, batch, device.station_id, scanned_at, "SCAN", correlation_id, scan_id=scan.id)
    return scan_view(db, scan), True


def _move(
    db: Session,
    batch: Batch,
    to_station: int,
    at: datetime,
    source: str,
    correlation_id: str,
    *,
    scan_id: int | None = None,
    user_id: int | None = None,
    note: str | None = None,
) -> Movement:
    stations = {s.id: s for s in db.scalars(select(Station).where(Station.factory_id == batch.factory_id))}
    codes = {k: s.code for k, s in stations.items()}
    movement = Movement(
        factory_id=batch.factory_id,
        batch_id=batch.id,
        from_station_id=batch.station_id,
        to_station_id=to_station,
        moved_at=at,
        source=source,
        scan_id=scan_id,
        user_id=user_id,
        note=note,
    )
    db.add(movement)
    previous, previous_kind = codes[batch.station_id], stations[batch.station_id].kind
    batch.station_id, batch.last_moved_at = to_station, at
    db.flush()
    outbox(
        db,
        batch.factory_id,
        correlation_id,
        "material.moved",
        MaterialMoved(
            batch_code=batch.code,
            order_ref=batch.order_ref,
            from_station=previous,
            to_station=codes[to_station],
            moved_at=at,
            source="SCAN" if source == "SCAN" else "MANUAL",
            movement_id=movement.id,
            material_ref=batch.material_ref,
            from_kind=previous_kind,
            to_kind=stations[to_station].kind,
        ),
        "batch",
        batch.code,
    )
    return movement


def move_by_hand(ctx: Context, code: str, station_code: str, note: str) -> dict:
    """A person records a move the devices missed. It is audited and marked MANUAL in the history."""
    ctx.require(Perm.MOVE)
    if not note.strip():
        raise DomainError("note_required", "Say why the move is recorded by hand")
    batch = _batch(ctx, code, lock=True)
    station = _station(ctx, station_code)
    if batch.status in GONE:
        raise Conflict("gone", f"{batch.code} no longer exists on the floor ({batch.status.lower()})")
    if station.id == batch.station_id:
        raise Conflict("same_place", f"{batch.code} is already at {station.code}")
    if batch.status == "QUARANTINED" and station.kind not in HOLD_STATIONS:
        raise Conflict(
            "on_hold",
            f"{batch.code} is on hold after a rejected inspection. It can go only to inspection until a person "
            "with quality rights releases it",
        )
    at = max(now(), batch.last_moved_at)
    m = _move(
        ctx.db, batch, station.id, at, "MANUAL", ctx.correlation_id, user_id=ctx.user.id, note=note.strip()
    )
    ctx.audit(
        "batch.moved_by_hand", "batch", batch.code, to=station.code, movement_id=m.id, note=note.strip()
    )
    return batch_detail(ctx, batch.code)


def release_batch(ctx: Context, code: str, reason: str) -> dict:
    """A person with quality rights lifts a hold, saying why. Accepting another image never does this."""
    ctx.require(Perm.RELEASE)
    if len(reason.strip()) < 5:
        raise DomainError("reason_required", "Say in a few words why the batch may be used again")
    batch = _batch(ctx, code, lock=True)
    if batch.status != "QUARANTINED":
        raise Conflict("not_on_hold", f"{batch.code} is not on hold")
    held = list(batch.held_inspections)
    batch.status, batch.held_inspections = "AVAILABLE", []
    station = ctx.db.get_one(Station, batch.station_id)
    ctx.audit("batch.released", "batch", batch.code, inspections=held, reason=reason.strip())
    ctx.emit(
        "quality.batch.released",
        QualityBatchReleased(
            batch_code=batch.code,
            order_ref=batch.order_ref,
            inspection_id=max(held, default=batch.review_inspection_id or 0),
            disposition="ACCEPT",
            station_code=station.code,
            reason=reason.strip(),
            released_by=ctx.user.name,
            material_ref=batch.material_ref,
            quantity=batch.quantity,
            uom=batch.uom,
            station_kind=station.kind,
        ),
        "batch",
        batch.code,
    )
    return batch_detail(ctx, batch.code)


def hold_batch(ctx: Context, code: str, inspection_id: int, reason: str) -> dict:
    """A person with quality rights puts a batch on hold for a rejection the floor missed, as the reconciliation
    report shows. It is the compensating step for a lost or misapplied review: audited and sent to TextileFlow
    like any other hold."""
    ctx.require(Perm.RELEASE)
    if len(reason.strip()) < 5:
        raise DomainError("reason_required", "Say in a few words why the batch is held")
    batch = _batch(ctx, code, lock=True)
    if inspection_id in batch.held_inspections:
        raise Conflict("already_held", f"{batch.code} is already held for inspection {inspection_id}")
    if batch.status == "QUARANTINED":  # held already for another rejection: record this one too
        batch.held_inspections = [*batch.held_inspections, inspection_id]
        ctx.audit("batch.held", "batch", batch.code, inspection_id=inspection_id, reason=reason.strip())
        return batch_detail(ctx, batch.code)
    if batch.status != "AVAILABLE":
        raise Conflict("not_available", f"{batch.code} is {batch.status.lower()}, not available")
    batch.status, batch.held_inspections = "QUARANTINED", [inspection_id]
    station = ctx.db.get_one(Station, batch.station_id)
    ctx.audit("batch.held", "batch", batch.code, inspection_id=inspection_id, reason=reason.strip())
    ctx.emit(
        "quality.batch.quarantined",
        QualityBatchQuarantined(
            batch_code=batch.code,
            order_ref=batch.order_ref,
            inspection_id=inspection_id,
            disposition="REJECT",
            station_code=station.code,
            material_ref=batch.material_ref,
            quantity=batch.quantity,
            uom=batch.uom,
            station_kind=station.kind,
        ),
        "batch",
        batch.code,
    )
    return batch_detail(ctx, batch.code)


def register_batch(
    ctx: Context,
    *,
    code: str,
    description: str,
    quantity: Decimal,
    uom: str,
    station_code: str,
    material_ref: str | None = None,
    order_ref: str | None = None,
) -> dict:
    ctx.require(Perm.MOVE)
    code = code.strip().upper()
    if not CODE.fullmatch(code):
        raise DomainError("bad_code", "A batch code is 3 to 40 capital letters, digits or hyphens")
    if uom not in UNITS:
        raise DomainError("bad_unit", f"Unit must be one of {', '.join(sorted(UNITS))}")
    if quantity <= 0:
        raise DomainError("bad_quantity", "Quantity must be above zero")
    if ctx.db.scalar(select(Batch.id).where(Batch.factory_id == ctx.factory_id, Batch.code == code)):
        raise Conflict("duplicate_code", f"A batch {code} already exists")
    station = _station(ctx, station_code)
    at = now()
    batch = Batch(
        factory_id=ctx.factory_id,
        code=code,
        description=description.strip(),
        material_ref=(material_ref or "").strip() or None,
        order_ref=(order_ref or "").strip() or None,
        quantity=quantity,
        uom=uom,
        station_id=station.id,
        last_moved_at=at,
        registered_by=ctx.user.id,
        registered_by_name=ctx.user.name,
    )
    ctx.db.add(batch)
    ctx.db.flush()
    registration = Movement(
        factory_id=ctx.factory_id,
        batch_id=batch.id,
        from_station_id=None,
        to_station_id=station.id,
        moved_at=at,
        source="REGISTERED",
        user_id=ctx.user.id,
    )
    ctx.db.add(registration)
    ctx.db.flush()
    from .genealogy import Entry, record  # genealogy uses this module's helpers

    record(
        ctx.db,
        ctx.factory_id,
        "RECEIVE",
        station.id,
        ctx.user.id,
        ctx.user.name,
        [Entry(batch, "IN", quantity)],
        at=at,
        apply=False,
    )
    ctx.audit("batch.registered", "batch", code, station=station.code, quantity=str(quantity), uom=uom)
    ctx.emit(
        "material.received",
        MaterialReceived(
            batch_code=code,
            description=batch.description,
            material_ref=batch.material_ref,
            order_ref=batch.order_ref,
            quantity=quantity,
            uom=uom,
            station_code=station.code,
            received_at=at,
            movement_id=registration.id,
            station_kind=station.kind,
        ),
        "batch",
        code,
    )
    return batch_detail(ctx, code)


# --- views -----------------------------------------------------------------------------------------------
def _station(ctx: Context, code: str) -> Station:
    s = ctx.db.scalar(select(Station).where(Station.factory_id == ctx.factory_id, Station.code == code))
    if s is None:
        raise NotFound(f"Station {code}")
    return s


def _batch(ctx: Context, code: str, lock: bool = False) -> Batch:
    q = select(Batch).where(Batch.factory_id == ctx.factory_id, Batch.code == code.strip().upper())
    b = ctx.db.scalar(q.with_for_update() if lock else q)
    if b is None:
        raise NotFound(f"Batch {code}")
    return b


def scan_view(db: Session, s: Scan) -> dict:
    station = db.get(Station, s.station_id)
    device = db.get(Device, s.device_id)
    return {
        "id": s.id,
        "event_id": s.event_id,
        "label": s.label,
        "device": device.code if device else None,
        "station": station.code if station else None,
        "scanned_at": s.scanned_at,
        "received_at": s.received_at,
        "outcome": s.outcome,
    }


def _batch_row(b: Batch, codes: dict[int, str]) -> dict:
    return {
        "code": b.code,
        "description": b.description,
        "material_ref": b.material_ref,
        "order_ref": b.order_ref,
        "quantity": str(b.quantity),
        "uom": b.uom,
        "status": b.status,
        "station": codes[b.station_id],
        "last_moved_at": b.last_moved_at,
    }


def _codes(ctx: Context) -> dict[int, str]:
    return dict(
        ctx.db.execute(select(Station.id, Station.code).where(Station.factory_id == ctx.factory_id)).all()
    )


def _order_view(ctx: Context, order_no: str | None) -> dict | None:
    """The order as TextileFlow's events last described it; known is False if no event about it arrived."""
    if not order_no:
        return None
    o = ctx.db.scalar(
        select(KnownOrder).where(KnownOrder.factory_id == ctx.factory_id, KnownOrder.order_no == order_no)
    )
    if o is None:
        return {"order_no": order_no, "known": False}
    return {
        "order_no": o.order_no,
        "known": True,
        "status": o.status,
        "delivery_date": o.delivery_date,
        "as_of": o.last_event_at,
    }


def posting_view(p: MovementPosting | None) -> dict:
    """TextileFlow's decision on a movement; PENDING until its answer arrives."""
    if p is None:
        return {"status": "PENDING", "reason": None, "ledger_ref": None, "decided_at": None}
    return {"status": p.decision, "reason": p.reason, "ledger_ref": p.ledger_ref, "decided_at": p.decided_at}


def batch_detail(ctx: Context, code: str) -> dict:
    ctx.require(Perm.READ)
    b = _batch(ctx, code)
    codes = _codes(ctx)
    moves = ctx.db.execute(
        select(Movement, MovementPosting)
        .outerjoin(MovementPosting, MovementPosting.movement_id == Movement.id)
        .where(Movement.batch_id == b.id)
        .order_by(Movement.moved_at, Movement.id)
    ).all()
    scans = ctx.db.scalars(select(Scan).where(Scan.batch_id == b.id).order_by(Scan.id.desc()).limit(100))
    return {
        **_batch_row(b, codes),
        "registered_by": b.registered_by_name,
        "order": _order_view(ctx, b.order_ref),
        "review_inspection_id": b.review_inspection_id,
        "held_inspections": b.held_inspections,
        "movements": [
            {
                "id": m.id,
                "from": codes.get(m.from_station_id) if m.from_station_id else None,
                "to": codes[m.to_station_id],
                "at": m.moved_at,
                "source": m.source,
                "note": m.note,
                "posting": posting_view(p),
            }
            for m, p in moves
        ],
        "scans": [scan_view(ctx.db, s) for s in scans],
    }


def batches(ctx: Context, q: str = "", station: str = "") -> list[dict]:
    ctx.require(Perm.READ)
    codes = _codes(ctx)
    query = select(Batch).where(Batch.factory_id == ctx.factory_id)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            Batch.code.ilike(like) | Batch.description.ilike(like) | Batch.order_ref.ilike(like)
        )
    if station:
        query = query.where(Batch.station_id == _station(ctx, station).id)
    return [_batch_row(b, codes) for b in ctx.db.scalars(query.order_by(Batch.code).limit(500))]


def floor(ctx: Context) -> dict:
    """Everything the floor map needs: stations, aisles, where batches are, device health and alerts."""
    ctx.require(Perm.READ)
    layout = layouts.load(get_settings().layout)
    codes = _codes(ctx)
    at = now()
    counts = dict(
        ctx.db.execute(
            select(Batch.station_id, func.count())
            .where(Batch.factory_id == ctx.factory_id, Batch.status.in_(["AVAILABLE", "QUARANTINED"]))
            .group_by(Batch.station_id)
        ).all()
    )
    stations = ctx.db.scalars(
        select(Station).where(Station.factory_id == ctx.factory_id).order_by(Station.id)
    )
    devices = list(
        ctx.db.scalars(select(Device).where(Device.factory_id == ctx.factory_id).order_by(Device.code))
    )
    recent = ctx.db.execute(
        select(Movement, Batch.code, MovementPosting)
        .join(Batch, Batch.id == Movement.batch_id)
        .outerjoin(MovementPosting, MovementPosting.movement_id == Movement.id)
        .where(Movement.factory_id == ctx.factory_id)
        .order_by(Movement.id.desc())
        .limit(15)
    ).all()
    since = at - timedelta(hours=24)
    odd = ctx.db.scalars(
        select(Scan)
        .where(
            Scan.factory_id == ctx.factory_id,
            Scan.received_at >= since,
            Scan.outcome.in_(["LATE", "UNKNOWN_LABEL", "HELD", "GONE"]),
        )
        .order_by(Scan.id.desc())
        .limit(20)
    )
    alerts: list[dict[str, Any]] = [
        {
            "kind": "DEVICE_OFFLINE",
            "subject": d.code,
            "message": f"{d.code} at {codes[d.station_id]} has not reported for over "
            f"{get_settings().device_online_seconds} s",
            "at": d.last_seen_at,
        }
        for d in devices
        if health(d, at) == "OFFLINE"
    ]
    for s in odd:
        what = {
            "UNKNOWN_LABEL": "an unknown label",
            "LATE": "a read older than the batch's last movement",
            "HELD": "a batch on hold, away from inspection; it was not moved",
            "GONE": "the label of a batch that no longer exists (split, merged, used up or shipped)",
        }[s.outcome]
        alerts.append(
            {
                "kind": s.outcome,
                "subject": s.label,
                "message": f"{codes[s.station_id]} reported {what}: {s.label}",
                "at": s.received_at,
            }
        )
    held = ctx.db.scalars(
        select(Batch)
        .where(Batch.factory_id == ctx.factory_id, Batch.status == "QUARANTINED")
        .order_by(Batch.code)
    )
    for b in held:
        alerts.append(
            {
                "kind": "QUARANTINED",
                "subject": b.code,
                "message": f"{b.code} at {codes[b.station_id]} is on hold: a person rejected it in VisionQC "
                f"inspection {', '.join(str(i) for i in b.held_inspections)}",
                "at": None,
                # Which hold this is: a batch held again later has a newer rejected inspection.
                "occurrence": str(max(b.held_inspections)) if b.held_inspections else None,
            }
        )
    cancelled = ctx.db.execute(
        select(Batch.code, Batch.order_ref, Batch.station_id)
        .join(
            KnownOrder, (KnownOrder.factory_id == Batch.factory_id) & (KnownOrder.order_no == Batch.order_ref)
        )
        .where(Batch.factory_id == ctx.factory_id, KnownOrder.status == "CANCELLED")
        .where(Batch.status.in_(["AVAILABLE", "QUARANTINED"]))
    ).all()
    for bcode, order_no, sid in cancelled:
        alerts.append(
            {
                "kind": "ORDER_CANCELLED",
                "subject": bcode,
                "message": f"{bcode} at {codes[sid]} is for order {order_no}, which TextileFlow reports cancelled",
                "at": None,
            }
        )
    return {
        "layout": {
            "code": layout.code,
            "version": layout.version,
            "name": layout.name,
            "note": layout.spec["note"],
        },
        "stations": [
            {
                "code": s.code,
                "name": s.name,
                "kind": s.kind,
                "x_m": s.x_m,
                "y_m": s.y_m,
                "capacity": s.capacity,
                "batches": counts.get(s.id, 0),
            }
            for s in stations
        ],
        "aisles": [{"from": a, "to": b, "metres": d} for a, b, d in layout.edges],
        "devices": [
            {
                "code": d.code,
                "kind": d.kind,
                "station": codes[d.station_id],
                "simulated": d.simulated,
                "last_seen_at": d.last_seen_at,
                "health": health(d, at),
            }
            for d in devices
        ],
        "recent": [
            {
                "batch": code,
                "from": codes.get(m.from_station_id) if m.from_station_id else None,
                "to": codes[m.to_station_id],
                "at": m.moved_at,
                "source": m.source,
                "posting": posting_view(p),
            }
            for m, code, p in recent
        ],
        "alerts": alerts,
    }


# --- simulation ------------------------------------------------------------------------------------------
def simulate(ctx: Context, name: str, sc: engine.Scenario, policies: list[str], seeds: list[int]) -> dict:
    ctx.require(Perm.SIMULATE)
    layout = layouts.load(get_settings().layout)
    if sc.layout != layout.code:
        raise DomainError("bad_scenario", f"This factory's layout is {layout.code}")
    started = time.perf_counter()
    try:
        results = engine.compare(layout, sc, policies, seeds)
    except engine.ScenarioError as e:
        raise DomainError("bad_scenario", str(e)) from e
    seconds = time.perf_counter() - started
    run = SimRun(
        factory_id=ctx.factory_id,
        name=name.strip() or "Unnamed scenario",
        engine=engine.ENGINE,
        scenario=results["scenario"],
        results=results,
        seconds=round(seconds, 3),
        created_by=ctx.user.id,
        created_by_name=ctx.user.name,
    )
    ctx.db.add(run)
    ctx.db.flush()
    ctx.audit("simulation.run", "sim_run", run.id, policies=policies, seeds=len(seeds))
    return sim_run(ctx, run.id)


def sim_runs(ctx: Context) -> list[dict]:
    ctx.require(Perm.READ)
    rows = ctx.db.scalars(
        select(SimRun).where(SimRun.factory_id == ctx.factory_id).order_by(SimRun.id.desc()).limit(50)
    )
    return [
        {
            "id": r.id,
            "name": r.name,
            "created_at": r.created_at,
            "created_by": r.created_by_name,
            "vehicles": r.scenario.get("vehicles"),
            "tasks_per_hour": r.scenario.get("tasks_per_hour"),
            "policies": _order(r.results),
            "seeds": len(r.results["seeds"]),
        }
        for r in rows
    ]


def sim_trace(ctx: Context, run_id: int, policy: str, seed: int) -> dict:
    """One replication of a saved run again, step by step, for replay. Only for runs of this engine version:
    an older engine would give a different run than the one whose figures were saved."""
    ctx.require(Perm.READ)
    r = ctx.db.get(SimRun, run_id)
    if r is None or r.factory_id != ctx.factory_id:
        raise NotFound("Simulation")
    if r.engine != engine.ENGINE:
        raise Conflict(
            "engine_changed",
            f"This run was computed by {r.engine}; replay needs a run of {engine.ENGINE}. Run the scenario again.",
        )
    if policy not in r.results["policies"] or seed not in r.results["seeds"]:
        raise DomainError("not_in_run", "Choose a policy and a seed of this run")
    layout = layouts.load(get_settings().layout)
    return {
        "run": r.id,
        "name": r.name,
        **engine.trace(layout, engine.scenario_from(r.scenario), policy, seed),
    }


def _order(results: dict) -> list[str]:
    """Policies in the order given, baseline first. Runs saved before `order` existed keep it in `runs`."""
    return results.get("order") or list(dict.fromkeys(r["policy"] for r in results["runs"]))


def sim_run(ctx: Context, run_id: int) -> dict:
    ctx.require(Perm.READ)
    r = ctx.db.get(SimRun, run_id)
    if r is None or r.factory_id != ctx.factory_id:
        raise NotFound("Simulation")
    return {
        "id": r.id,
        "name": r.name,
        "engine": r.engine,
        "created_at": r.created_at,
        "created_by": r.created_by_name,
        "seconds": r.seconds,
        **r.results,
        "order": _order(r.results),
    }
