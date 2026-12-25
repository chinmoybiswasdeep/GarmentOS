from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, File, Form, Path, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from garmentos_integration import delivery, hardening
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import control, services
from .config import get_settings
from .context import Context
from .db import get_session
from .errors import Conflict, DomainError, NotFound
from .identity import COOKIE, Perm, User, lookup
from .models import AuditLog, Device, Inspection, ModelVersion, OutboxEvent, Station

UNAVAILABLE = "The database could not complete the request. Try again shortly, and quote the correlation ID if it persists"

log = logging.getLogger("visionqc")
SAFE = {"GET", "HEAD", "OPTIONS"}

Db = Annotated[Session, Depends(get_session, scope="function")]


def current_user(request: Request) -> User:
    return lookup(request.cookies.get(COOKIE, ""))


def get_context(request: Request, db: Db, user: Annotated[User, Depends(current_user)]) -> Context:
    return Context(db, user, request.state.correlation_id)


Ctx = Annotated[Context, Depends(get_context)]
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
        "application": "visionqc",
        "metrics": delivery.metrics(ctx.db, OutboxEvent, ctx.factory_id, datetime.now(UTC)),
        "problems": delivery.problems(ctx.db, OutboxEvent, ctx.factory_id),
    }


@router.get("/integration/trace/{correlation_id}")
def trace(ctx: Ctx, correlation_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{8,64}$")]) -> dict:
    """What this application recorded under one correlation id: events sent, and audit entries."""
    ctx.require(Perm.INTEGRATION_READ)
    return {"application": "visionqc"} | delivery.trace(
        ctx.db, OutboxEvent, None, AuditLog, ctx.factory_id, correlation_id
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


@router.get("/stations")
def stations(ctx: Ctx) -> list[dict]:
    ctx.require(Perm.READ)
    rows = ctx.db.scalars(select(Station).where(Station.factory_id == ctx.factory_id).order_by(Station.code))
    at = services.now()
    out = []
    for s in rows:
        devices = ctx.db.scalars(select(Device).where(Device.station_id == s.id).order_by(Device.code))
        out.append(
            {
                "code": s.code,
                "name": s.name,
                "location": s.location,
                "devices": [
                    {
                        "code": d.code,
                        "kind": d.kind,
                        "label": d.label,
                        "last_seen_at": d.last_seen_at,
                        "health": services.health(d, at),
                    }
                    for d in devices
                ],
            }
        )
    return out


@router.get("/model")
def model(ctx: Ctx) -> dict:
    return services.model_info(ctx)


@router.get("/summary")
def summary(ctx: Ctx) -> dict:
    return services.summary(ctx)


@router.post("/inspections")
def create(
    ctx: Ctx,
    response: Response,
    image: Annotated[UploadFile, File()],
    station: Annotated[str, Form(max_length=40)],
    source: Annotated[str, Form()] = "UPLOAD",
    batch_ref: Annotated[str | None, Form(max_length=60)] = None,
    order_ref: Annotated[str | None, Form(max_length=60)] = None,
    idempotency_key: Annotated[str | None, Form(max_length=100)] = None,
    reinspection_of: Annotated[int | None, Form()] = None,
) -> dict:
    data = image.file.read(services.get_settings().max_upload_mb * 1024 * 1024 + 1)
    result, created = services.submit(
        ctx,
        data,
        station_code=station,
        source=source,
        filename=image.filename,
        batch_ref=batch_ref,
        order_ref=order_ref,
        idempotency_key=idempotency_key,
        reinspection_of=reinspection_of,
    )
    response.status_code = 201 if created else 200
    return result


@router.get("/inspections")
def inspections(
    ctx: Ctx,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 25,
    decision: str = "",
    review: str = "",
    q: str = "",
) -> dict:
    ctx.require(Perm.READ)
    query = (
        select(Inspection, Station.code, ModelVersion.version)
        .join(Station, Station.id == Inspection.station_id)
        .join(ModelVersion, ModelVersion.id == Inspection.model_version_id)
        .where(Inspection.factory_id == ctx.factory_id)
    )
    if decision in ("ACCEPT", "MANUAL_REVIEW", "REJECT"):
        query = query.where(Inspection.decision == decision)
    elif decision == "UNUSABLE":
        query = query.where(Inspection.status == "UNUSABLE")
    if review == "PENDING":
        query = query.where(Inspection.disposition.is_(None))
    elif review == "DONE":
        query = query.where(Inspection.disposition.is_not(None))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            Inspection.batch_ref.ilike(like)
            | Inspection.order_ref.ilike(like)
            | Inspection.filename.ilike(like)
        )
    total = ctx.db.scalar(select(text("count(*)")).select_from(query.subquery()))
    rows = ctx.db.execute(query.order_by(Inspection.id.desc()).limit(size).offset((page - 1) * size)).all()
    return {
        "items": [services.summary_row(r, code, version) for r, code, version in rows],
        "total": total,
        "page": page,
        "size": size,
    }


@router.get("/inspections/{inspection_id}")
def inspection(ctx: Ctx, inspection_id: int) -> dict:
    return services.detail(ctx, inspection_id)


@router.get("/inspections/{inspection_id}/image")
def image(ctx: Ctx, inspection_id: int) -> FileResponse:
    path, kind = services.file_path(ctx, inspection_id, "image")
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/inspections/{inspection_id}/heatmap")
def heatmap(ctx: Ctx, inspection_id: int) -> FileResponse:
    path, kind = services.file_path(ctx, inspection_id, "heatmap")
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})


class ReviewIn(BaseModel):
    disposition: str
    comment: str = Field(max_length=1000)


@router.post("/inspections/{inspection_id}/review")
def review(ctx: Ctx, inspection_id: int, body: ReviewIn) -> dict:
    return services.review(ctx, inspection_id, body.disposition, body.comment)


@router.get("/kpis")
def kpis(ctx: Ctx) -> dict:
    """Key figures for the Control Tower, each with its definition, source and period."""
    return control.kpis(ctx)


@router.get("/timeline")
def timeline(
    ctx: Ctx,
    order: Annotated[str, Query(max_length=60)] = "",
    batches: Annotated[str, Query(max_length=4000)] = "",
) -> dict:
    """Inspections and reviews of an order or of batches (comma-separated), for the Control Tower's timeline."""
    return control.timeline(ctx, order.strip() or None, batches.split(","))


class HeartbeatIn(BaseModel):
    source: str = "REPLAY"


@router.post("/stations/{code}/heartbeat")
def heartbeat(ctx: Ctx, code: str, body: HeartbeatIn) -> dict:
    return services.heartbeat(ctx, code, body.source)


@router.get("/reconciliation/source")
def reconciliation_source(ctx: Ctx) -> dict:
    return services.reconciliation_source(ctx)


@router.get("/models")
def models(ctx: Ctx) -> dict:
    return services.models(ctx)


class SwitchIn(BaseModel):
    version: str = Field(max_length=60)
    reason: str = Field(min_length=5, max_length=500)


@router.post("/models/current")
def switch_model(ctx: Ctx, body: SwitchIn) -> dict:
    return services.switch_model(ctx, body.version, body.reason)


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
        "VisionQC",
        s.mode,
        hardening.problems(
            s.mode,
            secrets={"GARMENTOS_EVENT_SECRET": os.environ.get("GARMENTOS_EVENT_SECRET", "")},
            urls={"VISIONQC_IDENTITY_URL": s.identity_url},
        ),
    )


def create_app() -> FastAPI:
    check_settings()
    app = FastAPI(
        title="VisionQC API", version="0.1.0", openapi_url="/api/v1/openapi.json", docs_url="/api/v1/docs"
    )

    @app.middleware("http")
    async def correlate(request: Request, call_next):
        given = request.headers.get("x-correlation-id", "")
        cid = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid4())
        request.state.correlation_id = cid
        # Same rule as TextileFlow: a cross-site form cannot set this header.
        if request.method not in SAFE and request.headers.get("x-requested-with") not in (
            "textileflow",
            "visionqc",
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
