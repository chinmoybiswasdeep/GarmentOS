"""Production plans: propose (three methods side by side), read, approve through /approvals, release."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..models import ApprovalRequest, ProductionLine, ProductionSchedule, User
from ..security import Perm
from ..services import planning
from .deps import Ctx, Paged, requires

router = APIRouter(prefix="/planning", tags=["planning"])


class DowntimeIn(BaseModel):
    line_code: str = Field(min_length=1, max_length=20)
    starts_on: date
    days: Annotated[int, Field(ge=1, le=30)] = 1


class PlanIn(BaseModel):
    setup_minutes: Annotated[int, Field(ge=0, le=480)] = 90
    efficiency: Annotated[float | None, Field(gt=0.2, le=1.2)] = (
        None  # None: measured from production records
    )
    hard_due_dates: bool = False
    time_limit_s: Annotated[float, Field(gt=0, le=60)] = 10.0
    downtime: list[DowntimeIn] = Field(default_factory=list, max_length=50)


class ReleaseIn(BaseModel):
    version: int


@router.get("/lines")
def lines(ctx: Ctx) -> list[dict]:
    rows = ctx.db.scalars(
        select(ProductionLine)
        .where(ProductionLine.factory_id == ctx.factory_id)
        .order_by(ProductionLine.code)
    )
    return [
        {
            "code": x.code,
            "name": x.name,
            "operators": x.operators,
            "hours_per_day": x.hours_per_day,
            "capabilities": x.capabilities,
        }
        for x in rows
    ]


@router.get("/efficiency")
def efficiency(ctx: Ctx) -> dict:
    value, hours = planning.measured_efficiency(ctx)
    return {
        "efficiency": value,
        "line_hours": hours,
        "definition": "standard minutes of good pieces / labour minutes",
    }


@router.post("/schedules", status_code=201, dependencies=[requires(Perm.ORDER_PRODUCE)])
def create(ctx: Ctx, body: PlanIn) -> dict:
    params = {
        "setup_minutes": body.setup_minutes,
        "hard_due_dates": body.hard_due_dates,
        "time_limit_s": body.time_limit_s,
    }
    if body.efficiency is not None:
        params["efficiency"] = body.efficiency
    row = planning.propose(ctx, params, [(d.line_code, d.starts_on, d.days) for d in body.downtime])
    return {"id": row.id, "schedule_no": row.schedule_no, "method": row.method, "version": row.version}


def _schedule(ctx: Ctx, row: ProductionSchedule, full: bool) -> dict:
    approval = ctx.db.scalar(
        select(ApprovalRequest)
        .where(ApprovalRequest.entity_type == planning.ENTITY, ApprovalRequest.entity_id == row.id)
        .order_by(ApprovalRequest.id.desc())
    )
    out = {
        "id": row.id,
        "schedule_no": row.schedule_no,
        "method": row.method,
        "status": row.status,
        "starts_on": row.starts_on,
        "version": row.version,
        "created_by": ctx.db.get_one(User, row.created_by).full_name,
        "created_at": row.created_at,
        "released_by": ctx.db.get_one(User, row.released_by).full_name if row.released_by else None,
        "released_at": row.released_at,
        "approval_id": approval.id if approval else None,
        "approval_status": approval.status if approval else None,
        "summary": {m: {"status": r["status"], **r["metrics"]} for m, r in row.results.items()},
        "waiting": row.inputs.get("waiting", []),
    }
    if full:
        out |= {"params": row.params, "inputs": row.inputs, "results": row.results}
    return out


@router.get("/schedules")
def schedules(ctx: Ctx, page: Paged) -> dict:
    query = (
        select(ProductionSchedule)
        .where(ProductionSchedule.factory_id == ctx.factory_id)
        .order_by(ProductionSchedule.id.desc())
    )
    return page.run(ctx.db, query, lambda r: _schedule(ctx, r, False))


@router.get("/schedules/{schedule_id}")
def schedule(ctx: Ctx, schedule_id: int) -> dict:
    return _schedule(ctx, ctx.load(ProductionSchedule, schedule_id), True)


@router.post("/schedules/{schedule_id}/release", dependencies=[requires(Perm.ORDER_PRODUCE)])
def release(ctx: Ctx, schedule_id: int, body: ReleaseIn) -> dict:
    row = planning.release(ctx, ctx.load(ProductionSchedule, schedule_id, lock=True), body.version)
    return {"id": row.id, "status": row.status, "version": row.version}
