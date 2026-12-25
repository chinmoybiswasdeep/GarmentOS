from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from garmentos_integration import delivery, hardening
from garmentos_integration.inbox import Refused, receive
from garmentos_integration.signing import PRODUCER, REQUESTED_WITH, SIGNATURE
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import control, genealogy, reconciliation, services, transport
from .config import get_settings
from .consumers import HANDLERS
from .context import Context
from .db import get_session
from .errors import Conflict, DomainError, NotFound, Unauthenticated
from .identity import COOKIE, Perm, User, lookup
from .models import AuditLog, Device, InboxEvent, OutboxEvent
from .sim import engine

UNAVAILABLE = "The database could not complete the request. Try again shortly, and quote the correlation ID if it persists"

log = logging.getLogger("factorytrack")
SAFE = {"GET", "HEAD", "OPTIONS"}

Db = Annotated[Session, Depends(get_session, scope="function")]


def current_user(request: Request) -> User:
    return lookup(request.cookies.get(COOKIE, ""))


def get_context(request: Request, db: Db, user: Annotated[User, Depends(current_user)]) -> Context:
    return Context(db, user, request.state.correlation_id)


def current_device(request: Request, db: Db) -> Device:
    return services.authenticate_device(db, request.headers.get("authorization", ""))


Ctx = Annotated[Context, Depends(get_context)]
DeviceDep = Annotated[Device, Depends(current_device)]
router = APIRouter(prefix="/api/v1")


@router.get("/session")
def session(ctx: Ctx) -> dict:
    u = ctx.user
    return {
        "id": u.id,
        "name": u.name,
        "role": u.role,
        "factory_id": u.factory_id,
        "permissions": u.permissions,
    }


@router.get("/integration/delivery")
def delivery_status(ctx: Ctx) -> dict:
    """How this application's events reach the others: backlog, lag, and events that keep failing."""
    ctx.require(Perm.INTEGRATION_READ)
    return {
        "application": "factorytrack",
        "metrics": delivery.metrics(ctx.db, OutboxEvent, ctx.factory_id, datetime.now(UTC)),
        "problems": delivery.problems(ctx.db, OutboxEvent, ctx.factory_id),
    }


@router.get("/integration/trace/{correlation_id}")
def trace(ctx: Ctx, correlation_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{8,64}$")]) -> dict:
    """What this application recorded under one correlation id: events sent and received, and audit entries."""
    ctx.require(Perm.INTEGRATION_READ)
    return {"application": "factorytrack"} | delivery.trace(
        ctx.db, OutboxEvent, InboxEvent, AuditLog, ctx.factory_id, correlation_id
    )


class ReplayIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/integration/delivery/{event_id}/replay")
def delivery_replay(ctx: Ctx, event_id: str, body: ReplayIn) -> dict:
    """Queue an event the relay gave up on, once more, with a fresh retry budget."""
    ctx.require(Perm.INTEGRATION_REPLAY)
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


@router.get("/floor")
def floor(ctx: Ctx) -> dict:
    return services.floor(ctx)


@router.get("/batches")
def batches(ctx: Ctx, q: str = "", station: str = "") -> list[dict]:
    return services.batches(ctx, q, station)


class BatchIn(BaseModel):
    code: str = Field(max_length=40)
    description: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    uom: str
    station: str
    material_ref: str | None = Field(default=None, max_length=60)
    order_ref: str | None = Field(default=None, max_length=60)


@router.post("/batches", status_code=201)
def register(ctx: Ctx, body: BatchIn) -> dict:
    return services.register_batch(
        ctx,
        code=body.code,
        description=body.description,
        quantity=body.quantity,
        uom=body.uom,
        station_code=body.station,
        material_ref=body.material_ref,
        order_ref=body.order_ref,
    )


@router.get("/batches/{code}")
def batch(ctx: Ctx, code: str) -> dict:
    return services.batch_detail(ctx, code)


class MoveIn(BaseModel):
    station: str
    note: str = Field(max_length=500)


@router.post("/batches/{code}/move")
def move(ctx: Ctx, code: str, body: MoveIn) -> dict:
    return services.move_by_hand(ctx, code, body.station, body.note)


# --- devices: authenticated by their own token, not by a person's session ---------------------------------
class ScanIn(BaseModel):
    schema_version: Literal[1] = 1
    event_id: UUID
    label: str = Field(min_length=1, max_length=80)
    scanned_at: AwareDatetime


@router.get("/kpis")
def kpis(ctx: Ctx) -> dict:
    """Key figures for the Control Tower, each with its definition, source and period."""
    return control.kpis(ctx)


@router.get("/timeline")
def timeline(
    ctx: Ctx,
    order: Annotated[str, Query(max_length=60)] = "",
    batch: Annotated[str, Query(max_length=40)] = "",
) -> dict:
    """The floor history of an order's batches, or of one batch and its genealogy, for the Control Tower."""
    return control.timeline(ctx, order.strip() or None, batch.strip() or None)


class ReleaseIn(BaseModel):
    reason: str = Field(max_length=500)


@router.post("/batches/{code}/release")
def release(ctx: Ctx, code: str, body: ReleaseIn) -> dict:
    return services.release_batch(ctx, code, body.reason)


class HoldIn(BaseModel):
    inspection_id: int = Field(gt=0)
    reason: str = Field(max_length=500)


@router.post("/batches/{code}/hold")
def hold(ctx: Ctx, code: str, body: HoldIn) -> dict:
    return services.hold_batch(ctx, code, body.inspection_id, body.reason)


# --- genealogy ------------------------------------------------------------------------------------------
Qty = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class PartIn(BaseModel):
    code: str = Field(max_length=40)
    quantity: Qty


class SplitIn(BaseModel):
    parts: list[PartIn] = Field(min_length=1, max_length=genealogy.MAX_PARTS)
    note: str = Field(max_length=500)


class MergeIn(BaseModel):
    inputs: list[PartIn] = Field(min_length=2, max_length=genealogy.MAX_PARTS)
    code: str = Field(max_length=40)
    description: str = Field(default="", max_length=200)
    note: str = Field(max_length=500)


class OutputIn(BaseModel):
    code: str = Field(max_length=40)
    description: str = Field(min_length=1, max_length=200)
    quantity: Qty
    uom: str
    order_ref: str | None = Field(default=None, max_length=60)


class ProduceIn(BaseModel):
    station: str
    inputs: list[PartIn] = Field(min_length=1, max_length=genealogy.MAX_PARTS)
    output: OutputIn | None = None
    note: str = Field(max_length=500)


class ReworkIn(BaseModel):
    passed: Qty
    note: str = Field(max_length=500)


class NoteIn(BaseModel):
    note: str = Field(max_length=500)


@router.get("/batches/{code}/lineage")
def lineage(ctx: Ctx, code: str) -> dict:
    return genealogy.lineage_view(ctx, code)


@router.post("/batches/{code}/split")
def split(ctx: Ctx, code: str, body: SplitIn) -> dict:
    return genealogy.split(ctx, code, [(p.code, p.quantity) for p in body.parts], body.note)


@router.post("/batches/{code}/rework")
def rework(ctx: Ctx, code: str, body: ReworkIn) -> dict:
    return genealogy.rework(ctx, code, body.passed, body.note)


@router.post("/batches/{code}/ship")
def ship(ctx: Ctx, code: str, body: NoteIn) -> dict:
    return genealogy.ship(ctx, code, body.note)


@router.post("/genealogy/merge", status_code=201)
def merge(ctx: Ctx, body: MergeIn) -> dict:
    return genealogy.merge(
        ctx, [(p.code, p.quantity) for p in body.inputs], body.code, body.note, body.description
    )


@router.post("/genealogy/produce", status_code=201)
def produce(ctx: Ctx, body: ProduceIn) -> dict:
    out = body.output
    return genealogy.produce(
        ctx,
        body.station,
        [(p.code, p.quantity) for p in body.inputs],
        body.note,
        genealogy.Output(out.code, out.description, out.quantity, out.uom, out.order_ref) if out else None,
    )


@router.get("/genealogy/events")
def lineage_events(ctx: Ctx, limit: int = 50) -> list[dict]:
    return genealogy.recent(ctx, limit)


@router.get("/reconciliation/source")
def reconciliation_source(ctx: Ctx) -> dict:
    return reconciliation.source(ctx)


@router.get("/genealogy/check")
def lineage_check(ctx: Ctx) -> dict:
    return genealogy.check(ctx) | {"postings": genealogy.postings(ctx)}


@router.post("/device/scans")
def scan(request: Request, response: Response, db: Db, device: DeviceDep, body: ScanIn) -> dict:
    result, created = services.record_scan(
        db, device, body.event_id, body.label, body.scanned_at, request.state.correlation_id
    )
    response.status_code = 201 if created else 200
    return {**result, "duplicate": not created}


@router.post("/device/heartbeat")
def beat(db: Db, device: DeviceDep) -> dict:
    return services.heartbeat(db, device)


# --- events from other GarmentOS applications (signed; see garmentos_integration) ---------------------------
@router.post("/events")
async def events(request: Request, db: Db) -> JSONResponse:
    body = await request.body()
    try:
        result = receive(
            db,
            InboxEvent,
            body=body,
            producer=request.headers.get(PRODUCER, ""),
            signature=request.headers.get(SIGNATURE, ""),
            secret=get_settings().event_secret,
            expected_factory=None,
            handlers=HANDLERS,
        )
    except Refused as e:
        raise DomainError(e.code, e.message) if e.status == 422 else Unauthenticated(e.code, e.message) from e
    return JSONResponse(result, status_code=200 if result["duplicate"] else 202)


# --- simulation ------------------------------------------------------------------------------------------
class ScenarioIn(BaseModel):
    vehicles: int = Field(default=3, ge=1, le=20)
    tasks_per_hour: float = Field(default=36, gt=0, le=600)
    hours: float = Field(default=8, gt=0, le=24)
    warmup_hours: float = Field(default=0.5, ge=0)
    speed_m_s: float = Field(default=1.0, gt=0, le=3)
    manual_speed_m_s: float = Field(default=0.8, gt=0, le=3)
    docks_per_station: int = Field(default=2, ge=1, le=10)
    due_minutes: float = Field(default=15, gt=0, le=480)
    blocked: list[tuple[str, str]] = Field(default_factory=list, max_length=20)


class SimulationIn(BaseModel):
    name: str = Field("", max_length=120)
    scenario: ScenarioIn = Field(default_factory=lambda: ScenarioIn())
    policies: list[str] = Field(default_factory=lambda: list(engine.POLICIES))
    seeds: list[int] = Field(default_factory=lambda: list(range(1, 11)), min_length=2, max_length=30)


@router.post("/simulations", status_code=201)
def simulate(ctx: Ctx, body: SimulationIn) -> dict:
    s = body.scenario
    sc = engine.Scenario(
        vehicles=s.vehicles,
        tasks_per_hour=s.tasks_per_hour,
        hours=s.hours,
        warmup_hours=s.warmup_hours,
        speed_m_s=s.speed_m_s,
        manual_speed_m_s=s.manual_speed_m_s,
        docks_per_station=s.docks_per_station,
        due_minutes=s.due_minutes,
        blocked=tuple(s.blocked),
    )
    return services.simulate(ctx, body.name, sc, body.policies, body.seeds)


@router.get("/simulations")
def simulations(ctx: Ctx) -> list[dict]:
    return services.sim_runs(ctx)


@router.get("/simulations/{run_id}")
def simulation(ctx: Ctx, run_id: int) -> dict:
    return services.sim_run(ctx, run_id)


@router.get("/simulations/{run_id}/trace")
def simulation_trace(ctx: Ctx, run_id: int, policy: str, seed: int) -> dict:
    return services.sim_trace(ctx, run_id, policy, seed)


# --- transport tasks and the virtual fleet ---------------------------------------------------------------
class TaskIn(BaseModel):
    origin: str = Field(max_length=40)
    dest: str = Field(max_length=40)
    batch: str | None = Field(default=None, max_length=40)
    due_minutes: int = Field(default=15, ge=1, le=24 * 60)
    note: str | None = Field(default=None, max_length=500)


class AssignIn(BaseModel):
    vehicle: str | None = Field(default=None, max_length=20)  # none: the nearest idle vehicle with charge
    version: int


class StepIn(BaseModel):
    to: Literal["PICKUP", "IN_TRANSIT", "DELIVERED", "COMPLETED"]
    version: int


class CancelIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
    version: int


class VehicleStateIn(BaseModel):
    to: Literal["IDLE", "CHARGING", "OUT_OF_SERVICE"]
    version: int
    reason: str | None = Field(default=None, max_length=500)


@router.get("/transport/tasks")
def transport_tasks(ctx: Ctx, state: str = "open") -> list[dict]:
    return transport.tasks(ctx, state)


@router.post("/transport/tasks", status_code=201)
def transport_create(ctx: Ctx, body: TaskIn) -> dict:
    return transport.create(ctx, body.origin, body.dest, body.batch, body.due_minutes, body.note)


@router.get("/transport/tasks/{task_id}")
def transport_task(ctx: Ctx, task_id: int) -> dict:
    return transport.view(ctx, task_id)


@router.post("/transport/tasks/{task_id}/assign")
def transport_assign(ctx: Ctx, task_id: int, body: AssignIn) -> dict:
    return transport.assign(ctx, task_id, body.vehicle, body.version)


@router.post("/transport/tasks/{task_id}/step")
def transport_step(ctx: Ctx, task_id: int, body: StepIn) -> dict:
    return transport.step(ctx, task_id, body.to, body.version)


@router.post("/transport/tasks/{task_id}/cancel")
def transport_cancel(ctx: Ctx, task_id: int, body: CancelIn) -> dict:
    return transport.cancel(ctx, task_id, body.reason, body.version)


@router.get("/transport/fleet")
def transport_fleet(ctx: Ctx) -> list[dict]:
    return transport.fleet(ctx)


@router.post("/transport/fleet/{code}/state")
def transport_vehicle(ctx: Ctx, code: str, body: VehicleStateIn) -> dict:
    return transport.set_vehicle(ctx, code, body.to, body.version, body.reason)


def _error(status: int, code: str, message: str, cid: str, **detail: object) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "detail": detail, "correlation_id": cid},
        status,
        headers={"X-Correlation-ID": cid},
    )


def check_settings() -> None:
    """Refuse to start on settings that are only safe on a developer's machine."""
    s = get_settings()
    hardening.refuse(
        "FactoryTrack",
        s.mode,
        hardening.problems(
            s.mode,
            secrets={"FACTORYTRACK_DEVICE_SECRET": s.device_secret, "GARMENTOS_EVENT_SECRET": s.event_secret},
            urls={"FACTORYTRACK_IDENTITY_URL": s.identity_url},
        ),
    )


def create_app() -> FastAPI:
    check_settings()
    app = FastAPI(
        title="FactoryTrack API", version="0.1.0", openapi_url="/api/v1/openapi.json", docs_url="/api/v1/docs"
    )

    @app.middleware("http")
    async def correlate(request: Request, call_next):
        given = request.headers.get("x-correlation-id", "")
        cid = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid4())
        request.state.correlation_id = cid
        # Same rule as TextileFlow: a cross-site form cannot set this header.
        if request.method not in SAFE and request.headers.get("x-requested-with") not in (
            "textileflow",
            "factorytrack",
            REQUESTED_WITH,
        ):
            return _error(403, "missing_header", "The X-Requested-With header is required", cid)
        try:
            response = await call_next(request)
        except OperationalError:
            # The database did not answer (or asked for a retry): not a fault in the request.
            log.exception("database unavailable")
            return _error(503, "database_unavailable", UNAVAILABLE, cid)
        except Exception:
            log.exception("unhandled error")
            return _error(
                500, "internal_error", "Something went wrong. Quote the correlation ID when reporting it", cid
            )
        response.headers["X-Correlation-ID"] = cid
        return response

    @app.middleware("http")
    async def harden(request: Request, call_next):
        # Registered after `correlate`, so it wraps it and also covers the answers `correlate` gives itself.
        return hardening.secure(await call_next(request))

    @app.exception_handler(DomainError)
    async def domain(request: Request, e: DomainError) -> JSONResponse:
        return _error(e.status, e.code, e.message, request.state.correlation_id, **e.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError) -> JSONResponse:
        fields = {".".join(str(x) for x in err["loc"][1:]): err["msg"] for err in e.errors()}
        return _error(
            422, "invalid", "Some fields are not valid", request.state.correlation_id, fields=fields
        )

    @app.get("/ready")
    def ready(db: Db) -> dict:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}

    app.include_router(router)
    return app
