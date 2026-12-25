"""Build, store, approve and release production plans from TextileFlow's own records.

The arithmetic lives in planning/scheduler.py. This module turns orders, lines and stock into its inputs,
keeps every method's result side by side, and runs the approval and release workflow. Release does not
start production: it announces the planned line and dates (`production.order.released`); starting stays
an order action that a person takes.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from garmentos_contracts.events import ProductionOrderReleased, ProductionScheduleCreated
from sqlalchemy import func, select, text

from ..context import Context
from ..errors import Conflict, DomainError
from ..models import OrderStatus as S
from ..models import ProductionLine, ProductionSchedule, SalesOrder, SupplierPO, SupplierPOLine
from ..planning import scheduler as core
from ..security import Perm
from . import approvals
from .orders import order_requirements

ENTITY = "production_schedule"
PLANNABLE = (S.APPROVED, S.MATERIAL_PENDING, S.PRODUCTION_READY)
WEEKLY_HOLIDAY = 4  # Friday (Monday is 0)
SHIFT_START_HOUR = 8


class Calendar:
    """Working days from a start date, skipping the weekly holiday; `day_minutes` per working day."""

    def __init__(self, start: date, day_minutes: int) -> None:
        self.start, self.day_minutes = start, day_minutes

    def minute(self, d: date) -> int:
        """Working minutes from the start of `start` to the start of day `d` (negative for past days)."""
        sign, a, b = (1, self.start, d) if d >= self.start else (-1, d, self.start)
        days = sum(1 for k in range((b - a).days) if (a + timedelta(days=k)).weekday() != WEEKLY_HOLIDAY)
        return sign * days * self.day_minutes

    def end_of(self, d: date) -> int:
        """Working minute at the close of day `d`: an order due on `d` should be finished by then."""
        return self.minute(d + timedelta(days=1))

    def date_at(self, minute: int) -> date:
        day, n = self.start, max(0, minute) // self.day_minutes
        while day.weekday() == WEEKLY_HOLIDAY:
            day += timedelta(days=1)
        while n:
            day += timedelta(days=1)
            if day.weekday() != WEEKLY_HOLIDAY:
                n -= 1
        return day


EFFICIENCY_SQL = text(
    """
    WITH sam AS (
        SELECT l.order_id, sum(l.quantity * pr.standard_minutes) / sum(l.quantity) AS minutes
        FROM sales_order_line l JOIN sku s ON s.id = l.sku_id JOIN product pr ON pr.id = s.product_id
        GROUP BY l.order_id
    )
    SELECT sum(r.qty_good * sam.minutes), sum(r.labour_minutes), count(*)
    FROM production_record r JOIN sam ON sam.order_id = r.order_id
    WHERE r.factory_id = :f AND r.labour_minutes > 0
    """
)


def measured_efficiency(ctx: Context) -> tuple[float, int]:
    """Standard minutes produced per labour minute over the recorded line-hours, and how many hours."""
    produced, labour, n = ctx.db.execute(EFFICIENCY_SQL, {"f": ctx.factory_id}).one()
    if not labour:
        return core.Params().efficiency, 0
    return round(float(Decimal(produced) / Decimal(labour)), 4), int(n)


def _release_minute(ctx: Context, order: SalesOrder, cal: Calendar) -> tuple[int | None, str]:
    """When the order's material is there: now if reserved or free, else the latest arrival needed."""
    short = [r for r in order_requirements(ctx, order) if r.shortage > 0]
    if order.status == S.PRODUCTION_READY or not short:
        return 0, "material reserved or in stock"
    arrivals = []
    for r in short:
        expected = ctx.db.scalar(
            select(func.min(SupplierPO.expected_date))
            .join(SupplierPOLine, SupplierPOLine.supplier_po_id == SupplierPO.id)
            .where(
                SupplierPO.factory_id == ctx.factory_id,
                SupplierPO.status == "OPEN",
                SupplierPOLine.material_id == r.material.id,
            )
        )
        if expected is None:
            return None, f"{r.material.code} is short and no supplier order is open for it"
        arrivals.append((max(expected, ctx.today), r.material.code))
    when, code = max(arrivals)
    return max(0, cal.minute(when)), f"waits for {code}, expected {when.isoformat()}"


def build_inputs(
    ctx: Context, downtime: list[tuple[str, date, int]] | None = None
) -> tuple[
    list[core.Job], list[core.Line], dict[str, list[tuple[int, int]]], dict[str, Any], list[dict[str, str]]
]:
    """Jobs, lines and downtime windows in working minutes from today, the inputs as stored, and the orders left out."""
    lines_db = ctx.db.scalars(
        select(ProductionLine)
        .where(ProductionLine.factory_id == ctx.factory_id)
        .order_by(ProductionLine.code)
    ).all()
    if not lines_db:
        raise DomainError("no_lines", "No production lines are set up")
    day_minutes = max(x.hours_per_day for x in lines_db) * 60
    cal = Calendar(ctx.today, day_minutes)
    lines = [
        core.Line(x.code, x.operators, frozenset(x.capabilities) if x.capabilities else None)
        for x in lines_db
    ]
    windows: dict[str, list[tuple[int, int]]] = {}
    for code, first, days in downtime or []:
        if code not in {x.code for x in lines}:
            raise DomainError("unknown_line", f"No production line {code}")
        if first < ctx.today:
            raise DomainError("past_downtime", "Downtime must start today or later")
        start = cal.minute(first)
        windows.setdefault(code, []).append((start, start + days * day_minutes))
    orders = ctx.db.scalars(
        select(SalesOrder)
        .where(SalesOrder.factory_id == ctx.factory_id, SalesOrder.status.in_(PLANNABLE))
        .order_by(SalesOrder.id)
    ).all()
    jobs: list[core.Job] = []
    waiting: list[dict[str, str]] = []
    described: list[dict[str, Any]] = []
    for o in orders:
        release, why = _release_minute(ctx, o, cal)
        if release is None:
            waiting.append({"order_no": o.order_no, "reason": why})
            continue
        categories = {x.sku.product.category for x in o.lines}
        if len(categories) != 1:
            waiting.append({"order_no": o.order_no, "reason": "Lines of more than one product category"})
            continue
        sew = sum(float(x.sku.product.standard_minutes) * x.quantity for x in o.lines)
        job = core.Job(
            order_no=o.order_no,
            category=categories.pop(),
            pieces=sum(x.quantity for x in o.lines),
            sew_minutes=round(sew, 2),
            release=release,
            due=cal.end_of(o.delivery_date),
            order_date=o.order_date.isoformat(),
        )
        jobs.append(job)
        described.append(
            asdict(job)
            | {"version": o.version, "delivery_date": o.delivery_date.isoformat(), "release_note": why}
        )
    inputs = {
        "starts_on": ctx.today.isoformat(),
        "day_minutes": day_minutes,
        "weekly_holiday": "Friday",
        "orders": described,
        "lines": [
            {
                "code": x.code,
                "operators": x.operators,
                "capabilities": sorted(x.capabilities) if x.capabilities else None,
            }
            for x in lines
        ],
        "downtime": [{"line": c, "starts_on": d.isoformat(), "days": n} for c, d, n in downtime or []],
    }
    return jobs, lines, windows, inputs, waiting


def _results(
    jobs: list[core.Job],
    lines: list[core.Line],
    downtime: dict[str, list[tuple[int, int]]],
    p: core.Params,
    cal: Calendar,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    edd = core.list_schedule(jobs, lines, downtime, p, "EDD")
    fifo = core.list_schedule(jobs, lines, downtime, p, "FIFO")
    hint = edd if not p.hard_due_dates else None  # under hard due dates the EDD plan may itself be infeasible
    for plan in (core.solve(jobs, lines, downtime, p, hint), fifo, edd):
        out[plan.method] = {
            "status": plan.status,
            "runtime_ms": plan.runtime_ms,
            "objective": plan.objective,
            "metrics": core.evaluate(plan, lines, cal.day_minutes),
            "violations": core.violations(plan, jobs, lines, downtime, p),
            "unscheduled": plan.unscheduled,
            "assignments": [
                a
                | {
                    "start_date": cal.date_at(a["cut_start"]).isoformat(),
                    "finish_date": cal.date_at(max(a["finish_end"] - 1, 0)).isoformat(),
                    "late_days": round(max(0, a["finish_end"] - a["due"]) / cal.day_minutes, 2),
                }
                for a in plan.assignments
            ],
        }
    return out


def propose(
    ctx: Context, params: dict[str, Any] | None = None, downtime: list[tuple[str, date, int]] | None = None
) -> ProductionSchedule:
    """Plan every plannable order three ways, store all three, and ask for approval of the best feasible one."""
    ctx.require(Perm.ORDER_PRODUCE)
    efficiency, samples = measured_efficiency(ctx)
    settings: dict[str, Any] = {"efficiency": efficiency} | (params or {})
    p = core.Params(**settings)
    jobs, lines, windows, inputs, waiting = build_inputs(ctx, downtime)
    if not jobs:
        raise DomainError("nothing_to_plan", "No approved order can be planned now", waiting=waiting)
    cal = Calendar(ctx.today, inputs["day_minutes"])
    results = _results(jobs, lines, windows, p, cal)
    feasible = results["CP_SAT"]["status"] in ("OPTIMAL", "FEASIBLE") and not results["CP_SAT"]["violations"]
    method = "CP_SAT" if feasible else "EDD"
    count = ctx.db.scalar(select(func.count()).where(ProductionSchedule.factory_id == ctx.factory_id)) or 0
    row = ProductionSchedule(
        factory_id=ctx.factory_id,
        schedule_no=f"PLAN-{count + 1:04d}",
        method=method,
        starts_on=ctx.today,
        params=asdict(p)
        | {"efficiency_source": f"measured over {samples} recorded line-hours" if samples else "default"},
        inputs=inputs | {"waiting": waiting},
        results=results,
        created_by=ctx.user.id,
        created_at=datetime.now(UTC),
    )
    ctx.db.add(row)
    ctx.db.flush()
    m = results[method]["metrics"]
    ctx.audit("plan.proposed", ENTITY, row.id, schedule_no=row.schedule_no, method=method)
    ctx.emit(
        "production.schedule.created",
        ProductionScheduleCreated(
            schedule_no=row.schedule_no,
            method=method,  # type: ignore[arg-type]
            orders=m["orders"],
            late_orders=m["late_orders"],
            total_tardiness_days=m["total_tardiness_days"],
            solver_status=results["CP_SAT"]["status"],
        ),
        ENTITY,
        row.schedule_no,
    )
    approvals.request(
        ctx,
        ENTITY,
        row.id,
        row.version,
        f"Production plan {row.schedule_no} ({method}): {m['orders']} orders, {m['late_orders']} late, "
        f"{m['total_tardiness_days']} days of tardiness in total",
    )
    return row


def _approved(ctx: Context, row: Any, comment: str) -> None:
    row.status = "APPROVED"
    ctx.audit("plan.approved", ENTITY, row.id, comment=comment)


def _declined(ctx: Context, row: Any, comment: str) -> None:
    row.status = "REJECTED"
    ctx.audit("plan.declined", ENTITY, row.id, comment=comment)


approvals.HANDLERS[ENTITY] = approvals.Handler(ProductionSchedule, Perm.PLAN_APPROVE, _approved, _declined)


def release(ctx: Context, row: ProductionSchedule, expected_version: int) -> ProductionSchedule:
    """Announce the approved plan's lines and dates, if no order changed since the plan was built."""
    ctx.require(Perm.ORDER_PRODUCE)
    if row.version != expected_version:
        raise Conflict("stale_version", "The plan changed. Reload it and try again")
    if row.status != "APPROVED":
        raise Conflict(
            "not_approved", f"Plan {row.schedule_no} is {row.status}; only an approved plan is released"
        )
    versions = {o["order_no"]: o["version"] for o in row.inputs["orders"]}
    current = {
        o.order_no: (o.version, o.status)
        for o in ctx.db.scalars(
            select(SalesOrder).where(
                SalesOrder.order_no.in_(list(versions)), SalesOrder.factory_id == ctx.factory_id
            )
        )
    }
    changed = sorted(
        n
        for n, v in versions.items()
        if n not in current or current[n][0] != v or current[n][1] not in PLANNABLE
    )
    if changed:  # refused, and the refusal rolls back: the plan stays APPROVED but cannot be released
        raise Conflict(
            "stale_plan",
            f"Orders changed after the plan was made: {', '.join(changed[:5])}. Make a new plan",
            changed=changed,
        )
    for a in row.results[row.method]["assignments"]:
        ctx.emit(
            "production.order.released",
            ProductionOrderReleased(
                order_no=a["order_no"],
                schedule_no=row.schedule_no,
                line_code=a["line"],
                planned_start=date.fromisoformat(a["start_date"]),
                planned_finish=date.fromisoformat(a["finish_date"]),
                due=next(
                    date.fromisoformat(o["delivery_date"])
                    for o in row.inputs["orders"]
                    if o["order_no"] == a["order_no"]
                ),
            ),
            "order",
            a["order_no"],
        )
    row.status = "RELEASED"
    row.released_by, row.released_at = ctx.user.id, datetime.now(UTC)
    row.version += 1
    ctx.audit("plan.released", ENTITY, row.id, orders=len(row.results[row.method]["assignments"]))
    return row
