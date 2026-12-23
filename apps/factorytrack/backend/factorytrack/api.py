from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from garmentos_integration.inbox import Refused, receive
from garmentos_integration.signing import PRODUCER, REQUESTED_WITH, SIGNATURE
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import services
from .config import get_settings
from .consumers import HANDLERS
from .context import Context
from .db import get_session
from .errors import DomainError, Unauthenticated
from .identity import COOKIE, User, lookup
from .models import Device, InboxEvent
from .sim import engine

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


class ReleaseIn(BaseModel):
    reason: str = Field(max_length=500)


@router.post("/batches/{code}/release")
def release(ctx: Ctx, code: str, body: ReleaseIn) -> dict:
    return services.release_batch(ctx, code, body.reason)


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
        blocked=tuple(s.blocked),
    )
    return services.simulate(ctx, body.name, sc, body.policies, body.seeds)


@router.get("/simulations")
def simulations(ctx: Ctx) -> list[dict]:
    return services.sim_runs(ctx)


@router.get("/simulations/{run_id}")
def simulation(ctx: Ctx, run_id: int) -> dict:
    return services.sim_run(ctx, run_id)


def _error(status: int, code: str, message: str, cid: str, **detail: object) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "detail": detail, "correlation_id": cid},
        status,
        headers={"X-Correlation-ID": cid},
    )


def create_app() -> FastAPI:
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
        except Exception:
            log.exception("unhandled error")
            return _error(
                500, "internal_error", "Something went wrong. Quote the correlation ID when reporting it", cid
            )
        response.headers["X-Correlation-ID"] = cid
        return response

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
