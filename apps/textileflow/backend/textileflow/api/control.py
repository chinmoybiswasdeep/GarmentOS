"""The Control Tower's cross-application reads: timeline, alert inbox, and CSV exports."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field

from ..services import control, exports
from .deps import COOKIE, Ctx

router = APIRouter(tags=["control tower"])


@router.get("/control/timeline")
def timeline(
    ctx: Ctx,
    request: Request,
    order: Annotated[str, Query(max_length=60)] = "",
    batch: Annotated[str, Query(max_length=40)] = "",
) -> dict:
    """What happened to an order or a batch in each application, oldest first."""
    return control.timeline(
        ctx, request.cookies.get(COOKIE, ""), order.strip() or None, batch.strip() or None
    )


@router.get("/control/health")
def health(ctx: Ctx, request: Request) -> dict:
    """Whether each application answers its readiness check now."""
    return control.health(ctx, request.cookies.get(COOKIE, ""))


@router.get("/control/alerts")
def alerts(ctx: Ctx, request: Request) -> dict:
    """Current alerts from the three applications, with what people said about each."""
    return control.alerts(ctx, request.cookies.get(COOKIE, ""))


class AlertStateIn(BaseModel):
    key: str = Field(min_length=3, max_length=200)
    state: Literal["ACKNOWLEDGED", "RESOLVED"]
    note: str = Field(default="", max_length=1000)


@router.post("/control/alerts/state")
def alert_state(ctx: Ctx, request: Request, body: AlertStateIn) -> dict:
    return control.mark(ctx, body.key, body.state, body.note, request.cookies.get(COOKIE, ""))


@router.get("/exports/{kind}")
def export(ctx: Ctx, kind: str) -> Response:
    """A CSV of records the caller may read, at most 5,000 rows, with spreadsheet formulas neutralised."""
    text, rows, truncated = exports.export(ctx, kind)
    return Response(
        text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{kind}.csv"',
            "X-Export-Rows": str(rows),
            "X-Export-Truncated": "true" if truncated else "false",
            "Cache-Control": "no-store",
        },
    )
