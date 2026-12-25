"""Transport tasks and the virtual fleet: live records, not the simulation.

A task is raised for a trip between two stations, optionally carrying a labelled batch, and moves through
QUEUED -> ASSIGNED -> PICKUP -> IN_TRANSIT -> DELIVERED -> COMPLETED, or to CANCELLED before anything is
loaded. Every change names the state it expects to leave and the record version it was read at, so a
double click or two people acting at once cannot skip or repeat a step. Each change is kept in
`transport_task_event` (append-only) and audited.

The vehicles are virtual. Nothing here sends a command to hardware: a vehicle's position and charge change
only when a person (or the demo driver) reports a step, using the same aisle distances and battery range as
the simulation. Completing a task does not move the batch in FactoryTrack's records: that happens when a
reader at the destination sees the label, as for any other move, so the stock owner hears of it once.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import layout as layouts
from .config import get_settings
from .context import Context
from .errors import Conflict, DomainError, NotFound
from .identity import Perm
from .models import Batch, FleetVehicle, Station, TransportTask, TransportTaskEvent, now
from .services import GONE, HOLD_STATIONS

# The same figures as the simulation's base scenario, so a live trip and a simulated one cost the same.
RANGE_M = Decimal(4000)  # metres a full battery drives
SPARE_PCT = Decimal(10)  # charge that must be left after the job and the trip to the charger
NEXT = {
    "QUEUED": "ASSIGNED",
    "ASSIGNED": "PICKUP",
    "PICKUP": "IN_TRANSIT",
    "IN_TRANSIT": "DELIVERED",
    "DELIVERED": "COMPLETED",
}
OPEN = ("QUEUED", "ASSIGNED", "PICKUP", "IN_TRANSIT", "DELIVERED")
CANCELLABLE = ("QUEUED", "ASSIGNED")  # once loaded, the load has to be put down somewhere first


@dataclass(frozen=True)
class Floor:
    stations: dict[int, Station]
    by_code: dict[str, Station]
    distances: dict[str, dict[str, float]]
    charger: str


def _floor(db: Session, factory_id: int) -> Floor:
    layout = layouts.load(get_settings().layout)
    rows = list(db.scalars(select(Station).where(Station.factory_id == factory_id)))
    return Floor({s.id: s for s in rows}, {s.code: s for s in rows}, layout.distances(), layout.charger)


def _pct(metres: float) -> Decimal:
    return (Decimal(str(metres)) / RANGE_M * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)


def _check_version(row: TransportTask | FleetVehicle, version: int, what: str) -> None:
    if row.version != version:
        raise Conflict(
            "stale", f"This {what} changed since you loaded it; reload and try again", current=row.version
        )


def _record(
    ctx: Context, task: TransportTask, to: str, reason: str | None = None, frm: str | None = None
) -> None:
    ctx.db.add(
        TransportTaskEvent(
            task_id=task.id,
            factory_id=ctx.factory_id,
            from_state=frm,
            to_state=to,
            vehicle_id=task.vehicle_id,
            user_id=ctx.user.id,
            user_name=ctx.user.name,
            reason=reason,
        )
    )


def _task(ctx: Context, task_id: int, lock: bool = False) -> TransportTask:
    q = select(TransportTask).where(TransportTask.id == task_id, TransportTask.factory_id == ctx.factory_id)
    task = ctx.db.scalar(q.with_for_update() if lock else q)
    if task is None:
        raise NotFound("Transport task")
    return task


def _vehicle(ctx: Context, code: str, lock: bool = False) -> FleetVehicle:
    q = select(FleetVehicle).where(FleetVehicle.factory_id == ctx.factory_id, FleetVehicle.code == code)
    vehicle = ctx.db.scalar(q.with_for_update() if lock else q)
    if vehicle is None:
        raise NotFound(f"Vehicle {code}")
    return vehicle


def needed_pct(f: Floor, at: str, origin: str, dest: str) -> Decimal:
    """Charge a vehicle at `at` needs to do the job and still reach the charger with some to spare."""
    metres = f.distances[at][origin] + f.distances[origin][dest] + f.distances[dest][f.charger]
    return _pct(metres) + SPARE_PCT


# --- tasks -------------------------------------------------------------------------------------------------
def create(
    ctx: Context, origin: str, dest: str, batch_code: str | None, due_minutes: int, note: str | None
) -> dict:
    ctx.require(Perm.TRANSPORT)
    f = _floor(ctx.db, ctx.factory_id)
    a, b = f.by_code.get(origin), f.by_code.get(dest)
    if a is None or b is None:
        raise DomainError("unknown_station", "Choose stations of this floor")
    if a.id == b.id:
        raise DomainError("same_station", "The pickup and the destination must differ")
    if f.charger in (a.code, b.code):
        raise DomainError("charger", "The charging area is not a pickup or delivery station")
    if b.code not in f.distances[a.code]:
        raise DomainError("no_route", f"No aisle leads from {a.code} to {b.code}")
    batch = None
    if batch_code:
        batch = ctx.db.scalar(
            select(Batch).where(Batch.factory_id == ctx.factory_id, Batch.code == batch_code.strip().upper())
        )
        if batch is None:
            raise NotFound(f"Batch {batch_code}")
        if batch.station_id != a.id:
            where = f.stations[batch.station_id].code
            raise DomainError("batch_elsewhere", f"{batch.code} is at {where}, not {a.code}")
        if batch.status == "QUARANTINED" and b.kind not in HOLD_STATIONS:
            raise DomainError("batch_held", f"{batch.code} is on hold and may go only to inspection")
        if batch.status in GONE:
            raise DomainError("batch_gone", f"{batch.code} is {batch.status.lower()}")
        busy = ctx.db.scalar(
            select(TransportTask.id).where(TransportTask.batch_id == batch.id, TransportTask.state.in_(OPEN))
        )
        if busy is not None:
            raise Conflict("batch_on_task", f"{batch.code} is already on open task {busy}")
    task = TransportTask(
        factory_id=ctx.factory_id,
        origin_id=a.id,
        dest_id=b.id,
        batch_id=batch.id if batch else None,
        state="QUEUED",
        note=(note or "").strip() or None,
        due_at=now() + timedelta(minutes=due_minutes),
        created_by=ctx.user.id,
        created_by_name=ctx.user.name,
    )
    ctx.db.add(task)
    ctx.db.flush()
    _record(ctx, task, "QUEUED")
    ctx.audit("transport.created", "transport_task", task.id, origin=a.code, dest=b.code, batch=batch_code)
    return view(ctx, task.id)


def assign(ctx: Context, task_id: int, vehicle_code: str | None, version: int) -> dict:
    """With a vehicle code, a person chooses (MANUAL); without, the idle vehicle nearest the pickup that
    has enough charge (NEAREST). Either way the vehicle must be idle and have the charge for the job."""
    ctx.require(Perm.TRANSPORT)
    task = _task(ctx, task_id, lock=True)
    _check_version(task, version, "task")
    if task.state != "QUEUED":
        raise Conflict("bad_transition", f"Task {task.id} is {task.state.lower()}, not waiting for a vehicle")
    f = _floor(ctx.db, ctx.factory_id)
    origin, dest = f.stations[task.origin_id].code, f.stations[task.dest_id].code
    if vehicle_code:
        vehicle = _vehicle(ctx, vehicle_code, lock=True)
        if vehicle.state != "IDLE":
            raise Conflict("vehicle_busy", f"{vehicle.code} is {vehicle.state.lower().replace('_', ' ')}")
        need = needed_pct(f, f.stations[vehicle.station_id].code, origin, dest)
        if vehicle.battery_pct < need:
            raise DomainError(
                "low_battery",
                f"{vehicle.code} has {vehicle.battery_pct}% and needs {need}% for this job; send it to charge",
            )
        dispatch = "MANUAL"
    else:
        idle = list(
            ctx.db.scalars(
                select(FleetVehicle)
                .where(FleetVehicle.factory_id == ctx.factory_id, FleetVehicle.state == "IDLE")
                .order_by(FleetVehicle.code)
                .with_for_update()
            )
        )
        able = [
            v for v in idle if v.battery_pct >= needed_pct(f, f.stations[v.station_id].code, origin, dest)
        ]
        if not able:
            why = "no vehicle is idle" if not idle else "no idle vehicle has the charge for this job"
            raise Conflict("no_vehicle", f"Cannot dispatch task {task.id}: {why}")
        vehicle = min(able, key=lambda v: (f.distances[f.stations[v.station_id].code][origin], v.code))
        dispatch = "NEAREST"
    vehicle.state, vehicle.version, vehicle.updated_at = "ON_TASK", vehicle.version + 1, now()
    task.vehicle_id, task.dispatch = vehicle.id, dispatch
    _advance(ctx, task, "ASSIGNED")
    ctx.audit("transport.assigned", "transport_task", task.id, vehicle=vehicle.code, dispatch=dispatch)
    return view(ctx, task.id)


def _advance(ctx: Context, task: TransportTask, to: str, reason: str | None = None) -> None:
    frm = task.state
    task.state, task.version, task.updated_at = to, task.version + 1, now()
    _record(ctx, task, to, reason, frm)


def step(ctx: Context, task_id: int, to: str, version: int) -> dict:
    """The vehicle reports the next step. `to` must be the next state, so a repeated report is refused."""
    ctx.require(Perm.TRANSPORT)
    task = _task(ctx, task_id, lock=True)
    _check_version(task, version, "task")
    if task.state == "QUEUED" or NEXT.get(task.state) != to:
        expected = NEXT.get(task.state)
        raise Conflict(
            "bad_transition",
            f"Task {task.id} is {task.state.lower()}"
            + (f"; the next step is {expected.lower()}" if expected and task.state != "QUEUED" else ""),
        )
    vehicle = ctx.db.get_one(FleetVehicle, task.vehicle_id, with_for_update=True)
    f = _floor(ctx.db, ctx.factory_id)
    here = f.stations[vehicle.station_id].code
    if to == "PICKUP":
        _drive(vehicle, f, here, task.origin_id)
    elif to == "DELIVERED":
        _drive(vehicle, f, here, task.dest_id)
    elif to == "COMPLETED":
        vehicle.state = "IDLE"
    vehicle.version, vehicle.updated_at = vehicle.version + 1, now()
    _advance(ctx, task, to)
    ctx.audit("transport.step", "transport_task", task.id, to=to, vehicle=vehicle.code)
    return view(ctx, task.id)


def _drive(vehicle: FleetVehicle, f: Floor, here: str, to_id: int) -> None:
    metres = f.distances[here][f.stations[to_id].code]
    vehicle.battery_pct = max(Decimal(0), vehicle.battery_pct - _pct(metres))
    vehicle.station_id = to_id


def cancel(ctx: Context, task_id: int, reason: str, version: int) -> dict:
    ctx.require(Perm.TRANSPORT)
    task = _task(ctx, task_id, lock=True)
    _check_version(task, version, "task")
    if task.state not in CANCELLABLE:
        raise Conflict(
            "bad_transition",
            f"Task {task.id} is {task.state.lower().replace('_', ' ')}; only a task not yet picked up can be "
            "cancelled",
        )
    if task.vehicle_id is not None:
        vehicle = ctx.db.get_one(FleetVehicle, task.vehicle_id, with_for_update=True)
        vehicle.state, vehicle.version, vehicle.updated_at = "IDLE", vehicle.version + 1, now()
    _advance(ctx, task, "CANCELLED", reason.strip())
    ctx.audit("transport.cancelled", "transport_task", task.id, reason=reason.strip())
    return view(ctx, task.id)


# --- vehicles ----------------------------------------------------------------------------------------------
def set_vehicle(ctx: Context, code: str, to: str, version: int, reason: str | None) -> dict:
    """IDLE -> CHARGING drives it to the charger; CHARGING -> IDLE means it is full. A vehicle on a task
    changes only through its task. Taking one out of service needs a reason."""
    ctx.require(Perm.TRANSPORT)
    vehicle = _vehicle(ctx, code, lock=True)
    _check_version(vehicle, version, "vehicle")
    allowed = {
        ("IDLE", "CHARGING"),
        ("CHARGING", "IDLE"),
        ("IDLE", "OUT_OF_SERVICE"),
        ("OUT_OF_SERVICE", "IDLE"),
    }
    if (vehicle.state, to) not in allowed:
        raise Conflict(
            "bad_transition",
            f"{vehicle.code} is {vehicle.state.lower().replace('_', ' ')}; it cannot go to that",
        )
    f = _floor(ctx.db, ctx.factory_id)
    if to == "OUT_OF_SERVICE" and not (reason and len(reason.strip()) >= 5):
        raise DomainError("reason_required", "Say why the vehicle is out of service")
    if to == "CHARGING":
        _drive(vehicle, f, f.stations[vehicle.station_id].code, f.by_code[f.charger].id)
    if vehicle.state == "CHARGING" and to == "IDLE":
        vehicle.battery_pct = Decimal(100)
    vehicle.note = reason.strip() if to == "OUT_OF_SERVICE" and reason else None
    frm = vehicle.state
    vehicle.state, vehicle.version, vehicle.updated_at = to, vehicle.version + 1, now()
    ctx.audit("vehicle.state", "fleet_vehicle", vehicle.code, frm=frm, to=to, reason=reason)
    return vehicle_view(f, vehicle)


def vehicle_view(f: Floor, v: FleetVehicle) -> dict:
    return {
        "code": v.code,
        "station": f.stations[v.station_id].code,
        "battery_pct": v.battery_pct,
        "state": v.state,
        "note": v.note,
        "version": v.version,
        "updated_at": v.updated_at,
    }


def fleet(ctx: Context) -> list[dict]:
    ctx.require(Perm.READ)
    f = _floor(ctx.db, ctx.factory_id)
    rows = ctx.db.scalars(
        select(FleetVehicle).where(FleetVehicle.factory_id == ctx.factory_id).order_by(FleetVehicle.code)
    )
    return [vehicle_view(f, v) for v in rows]


# --- reading -----------------------------------------------------------------------------------------------
def _row(f: Floor, t: TransportTask, vehicles: dict[int, str], batches: dict[int, str], at: datetime) -> dict:
    return {
        "id": t.id,
        "origin": f.stations[t.origin_id].code,
        "dest": f.stations[t.dest_id].code,
        "batch": batches.get(t.batch_id) if t.batch_id else None,
        "state": t.state,
        "vehicle": vehicles.get(t.vehicle_id) if t.vehicle_id else None,
        "dispatch": t.dispatch,
        "note": t.note,
        "due_at": t.due_at,
        "late": t.state in OPEN and t.due_at < at,
        "next": NEXT.get(t.state) if t.state != "QUEUED" else None,
        "metres": f.distances[f.stations[t.origin_id].code][f.stations[t.dest_id].code],
        "version": t.version,
        "created_by": t.created_by_name,
        "created_at": t.created_at,
        "updated_at": t.updated_at,
    }


def _names(db: Session, factory_id: int) -> tuple[dict[int, str], dict[int, str]]:
    vehicles = dict(
        db.execute(
            select(FleetVehicle.id, FleetVehicle.code).where(FleetVehicle.factory_id == factory_id)
        ).all()
    )
    batches = dict(
        db.execute(
            select(Batch.id, Batch.code).where(
                Batch.factory_id == factory_id,
                Batch.id.in_(select(TransportTask.batch_id).where(TransportTask.factory_id == factory_id)),
            )
        ).all()
    )
    return vehicles, batches  # type: ignore[return-value]


def tasks(ctx: Context, state: str = "open") -> list[dict]:
    ctx.require(Perm.READ)
    q = select(TransportTask).where(TransportTask.factory_id == ctx.factory_id)
    if state == "open":
        q = q.where(TransportTask.state.in_(OPEN))
    elif state != "all":
        q = q.where(TransportTask.state == state.upper())
    rows = list(ctx.db.scalars(q.order_by(TransportTask.id.desc()).limit(200)))
    f = _floor(ctx.db, ctx.factory_id)
    vehicles, batches = _names(ctx.db, ctx.factory_id)
    at = now()
    return [_row(f, t, vehicles, batches, at) for t in rows]


def view(ctx: Context, task_id: int) -> dict:
    ctx.require(Perm.READ)
    task = _task(ctx, task_id)
    f = _floor(ctx.db, ctx.factory_id)
    vehicles, batches = _names(ctx.db, ctx.factory_id)
    events = ctx.db.scalars(
        select(TransportTaskEvent)
        .where(TransportTaskEvent.task_id == task.id)
        .order_by(TransportTaskEvent.id)
    )
    return {
        **_row(f, task, vehicles, batches, now()),
        "history": [
            {
                "from": e.from_state,
                "to": e.to_state,
                "vehicle": vehicles.get(e.vehicle_id) if e.vehicle_id else None,
                "by": e.user_name,
                "reason": e.reason,
                "at": e.at,
            }
            for e in events
        ],
    }
