from __future__ import annotations

import logging
import re
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from . import services
from .context import Context
from .db import get_session
from .errors import DomainError
from .identity import COOKIE, Perm, User, lookup
from .models import Device, Inspection, ModelVersion, Station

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


@router.get("/stations")
def stations(ctx: Ctx) -> list[dict]:
    ctx.require(Perm.READ)
    rows = ctx.db.scalars(select(Station).where(Station.factory_id == ctx.factory_id).order_by(Station.code))
    out = []
    for s in rows:
        devices = ctx.db.scalars(select(Device).where(Device.station_id == s.id).order_by(Device.code))
        out.append(
            {
                "code": s.code,
                "name": s.name,
                "location": s.location,
                "devices": [
                    {"code": d.code, "kind": d.kind, "label": d.label, "last_seen_at": d.last_seen_at}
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


def _error(status: int, code: str, message: str, cid: str, **detail: object) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "detail": detail, "correlation_id": cid},
        status,
        headers={"X-Correlation-ID": cid},
    )


def create_app() -> FastAPI:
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
