from __future__ import annotations

import json
import logging
import re
import time
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Form, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from garmentos_integration import hardening
from garmentos_integration.signing import REQUESTED_WITH
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from ..config import get_settings
from ..errors import DomainError
from ..models import User
from ..security import GRANTS, issue_token, throttle, verify_password
from ..services import stock
from . import (
    ai,
    approvals,
    catalogue,
    control,
    copilot,
    delivery,
    documents,
    events,
    finance,
    inventory,
    knowledge,
    orders,
    planning,
    procurement,
)
from .deps import COOKIE, Ctx, Db, Unauthenticated

UNAVAILABLE = "The database could not complete the request. Try again shortly, and quote the correlation ID if it persists"

log = logging.getLogger("textileflow")
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class TooManyAttempts(DomainError):
    status = 429


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"time": self.formatTime(record), "level": record.levelname, "message": record.getMessage()}
        entry |= getattr(record, "extra_fields", {})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def _error(status: int, code: str, message: str, correlation_id: str, **detail: object) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": message, "detail": detail, "correlation_id": correlation_id},
        status,
        headers={"X-Correlation-ID": correlation_id},
    )


def check_settings() -> None:
    """Refuse to start on settings that are only safe on a developer's machine (see garmentos_integration.hardening)."""
    s = get_settings()
    hardening.refuse(
        "TextileFlow",
        s.mode,
        hardening.problems(
            s.mode,
            secrets={
                "TEXTILEFLOW_JWT_SECRET": s.jwt_secret.get_secret_value(),
                "GARMENTOS_EVENT_SECRET": s.event_secret,
            },
            urls={"TEXTILEFLOW_LLM_URL": s.llm_url},
            cookie_secure=s.cookie_secure,
        ),
    )
    if s.mode != "OFFLINE_DEMO" and (why := hardening.remote_model_refused(s.llm_url, s.allow_remote_llm)):
        raise RuntimeError(why)


def create_app() -> FastAPI:
    check_settings()
    app = FastAPI(
        title="TextileFlow API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
    )
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False

    @app.middleware("http")
    async def correlate(request: Request, call_next):
        given = request.headers.get("x-correlation-id", "")
        cid = given if re.fullmatch(r"[A-Za-z0-9-]{8,64}", given) else str(uuid4())
        request.state.correlation_id = cid
        # A cross-site form cannot set this header, so its presence rules out request forgery.
        if request.method not in SAFE_METHODS and request.headers.get("x-requested-with") not in (
            "textileflow",
            REQUESTED_WITH,  # the event relay of another GarmentOS service; its events are signed
        ):
            return _error(403, "missing_header", "The X-Requested-With header is required", cid)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except OperationalError:
            # The database did not answer (or asked for a retry): not a fault in the request.
            log.exception(
                "database unavailable",
                extra={"extra_fields": {"correlation_id": cid, "path": request.url.path}},
            )
            return _error(503, "database_unavailable", UNAVAILABLE, cid)
        except Exception:
            log.exception(
                "unhandled error", extra={"extra_fields": {"correlation_id": cid, "path": request.url.path}}
            )
            return _error(
                500, "internal_error", "Something went wrong. Quote the correlation ID when reporting it", cid
            )
        response.headers["X-Correlation-ID"] = cid
        log.info(
            "request",
            extra={
                "extra_fields": {
                    "correlation_id": cid,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "ms": round((time.perf_counter() - started) * 1000, 1),
                }
            },
        )
        return response

    @app.middleware("http")
    async def harden(request: Request, call_next):
        # Registered after `correlate`, so it wraps it and also covers the answers `correlate` gives itself.
        return hardening.secure(await call_next(request), https=get_settings().cookie_secure)

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return _error(exc.status, exc.code, exc.message, request.state.correlation_id, **exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        fields = {".".join(str(p) for p in e["loc"][1:]): e["msg"] for e in exc.errors()}
        return _error(
            422,
            "invalid_request",
            "Check the highlighted fields",
            request.state.correlation_id,
            fields=fields,
        )

    @app.get("/health", tags=["operations"])
    def health() -> dict:
        return {"status": "ok", "mode": get_settings().mode}

    @app.get("/ready", tags=["operations"])
    def ready(db: Db) -> dict:
        db.execute(text("SELECT 1 FROM factory LIMIT 1"))
        return {"status": "ready"}

    def me(user: User) -> dict:
        return {
            "id": user.id,
            "name": user.full_name,
            "email": user.email,
            "role": user.role,
            "permissions": sorted(p for p, roles in GRANTS.items() if user.role in roles),
        }

    @app.post("/api/v1/session", tags=["session"])
    def sign_in(
        request: Request,
        response: Response,
        db: Db,
        email: Annotated[str, Form()],
        password: Annotated[str, Form()],
    ) -> dict:
        key = f"{request.client.host if request.client else '-'}|{email.lower()}"
        if throttle.blocked(key):
            raise TooManyAttempts("too_many_attempts", "Too many attempts. Wait a minute and try again")
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if (
            not verify_password(user.password_hash if user and user.is_active else None, password)
            or user is None
        ):
            throttle.failed(key)
            raise Unauthenticated("bad_credentials", "The email or password is wrong")
        s = get_settings()
        response.set_cookie(
            COOKIE,
            issue_token(user.id),
            max_age=s.session_minutes * 60,
            httponly=True,
            samesite="strict",
            secure=s.cookie_secure,
        )
        return me(user)

    @app.get("/api/v1/session", tags=["session"])
    def current(ctx: Ctx) -> dict:
        return me(ctx.user) | {
            "factory_id": ctx.factory.id,
            "factory": ctx.factory.name,
            "today": ctx.today,
            "timezone": ctx.factory.timezone,
            "mode": get_settings().mode,
            "stock_source": stock.SOURCE,
        }

    @app.delete("/api/v1/session", tags=["session"], status_code=204)
    def sign_out(response: Response) -> None:
        response.delete_cookie(COOKIE)

    for module in (
        catalogue,
        orders,
        inventory,
        documents,
        approvals,
        finance,
        knowledge,
        ai,
        events,
        procurement,
        planning,
        copilot,
        delivery,
        control,
    ):
        app.include_router(module.router, prefix="/api/v1")
    return app
