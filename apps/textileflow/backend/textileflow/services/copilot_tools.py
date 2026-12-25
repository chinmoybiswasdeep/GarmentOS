"""Read-only tools for the management copilot.

Each tool has a typed argument model, a permission, and returns data with its sources: the record, the
service that owns it, a link, and how old the copy is when it comes from another application. Tools compute
everything; a model, when one is used, only chooses tools and words the answer (services/copilot.py).
No tool writes, runs SQL from text, or reaches a shell.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from ..context import Context
from ..errors import DomainError, Forbidden, NotFound
from ..models import (
    ApprovalRequest,
    ApprovalStatus,
    FloorBatch,
    InvoiceMatch,
    Location,
    Material,
    ProductionSchedule,
    QualityResult,
    SalesOrder,
    Supplier,
)
from ..models import OrderStatus as S
from ..security import FLOOR_READERS, QUALITY_READERS, Perm, allowed
from . import inventory, metrics, procurement
from .orders import order_requirements

ACTIVE = (
    S.APPROVAL_PENDING,
    S.APPROVED,
    S.MATERIAL_PENDING,
    S.PRODUCTION_READY,
    S.IN_PRODUCTION,
    S.QUALITY_CONTROL,
    S.PACKAGING,
    S.READY_TO_SHIP,
)


class NoArgs(BaseModel):
    pass


class OrderArgs(BaseModel):
    order_no: str = Field(min_length=2, max_length=40, description="Order number, for example PO-1139")


class MaterialArgs(BaseModel):
    material_code: str = Field(min_length=2, max_length=40, description="Material code, for example MAT-002")


class SupplierArgs(BaseModel):
    supplier_code: str | None = Field(
        None, max_length=40, description="Supplier code; omit for all suppliers"
    )


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    permission: Perm | None  # TextileFlow permission; None when `roles` decides
    run: Callable[[Context, Any], dict[str, Any]]
    roles: frozenset[str] | None = None  # read rights of the owning application, for copies

    def allowed(self, role: str) -> bool:
        if self.roles is not None:
            return role in self.roles
        return self.permission is not None and allowed(role, self.permission)


def _src(
    kind: str, ref: str, link: str | None, owner: str = "TextileFlow", as_of: Any = None
) -> dict[str, Any]:
    return {"kind": kind, "ref": ref, "link": link, "owner": owner, "as_of": as_of}


def _order(ctx: Context, order_no: str) -> SalesOrder:
    order = ctx.db.scalar(
        select(SalesOrder).where(
            SalesOrder.factory_id == ctx.factory_id, SalesOrder.order_no == order_no.strip()
        )
    )
    if order is None:
        raise NotFound(f"Order {order_no}")
    return order


def _latest_plan(ctx: Context) -> ProductionSchedule | None:
    return ctx.db.scalar(
        select(ProductionSchedule)
        .where(
            ProductionSchedule.factory_id == ctx.factory_id,
            ProductionSchedule.status.in_(("APPROVED", "RELEASED")),
        )
        .order_by(ProductionSchedule.id.desc())
    )


def _planned(plan: ProductionSchedule | None, order_no: str) -> dict[str, Any] | None:
    if plan is None:
        return None
    for a in plan.results[plan.method]["assignments"]:
        if a["order_no"] == order_no:
            return {
                "schedule_no": plan.schedule_no,
                "status": plan.status,
                "line": a["line"],
                "start": a["start_date"],
                "finish": a["finish_date"],
                "late_days": a["late_days"],
            }
    return None


def order_status(ctx: Context, a: OrderArgs) -> dict[str, Any]:
    o = _order(ctx, a.order_no)
    short = (
        [r for r in order_requirements(ctx, o) if r.shortage > 0]
        if o.status in (S.APPROVED, S.MATERIAL_PENDING)
        else []
    )
    plan = _latest_plan(ctx)
    planned = _planned(plan, o.order_no)
    sources = [_src("order", o.order_no, f"/orders/{o.id}")]
    data: dict[str, Any] = {
        "order_no": o.order_no,
        "buyer": o.buyer.name,
        "status": o.status,
        "pieces": sum(x.quantity for x in o.lines),
        "delivery_date": o.delivery_date,
        "days_to_delivery": (o.delivery_date - ctx.today).days,
        "short_materials": [
            {"material": r.material.code, "short": r.shortage, "uom": r.material.uom} for r in short
        ],
        "plan": planned,
    }
    if planned and plan:
        sources.append(_src("production plan", plan.schedule_no, f"/planning?plan={plan.id}"))
    if ctx.user.role in FLOOR_READERS:
        batches = ctx.db.scalars(
            select(FloorBatch).where(
                FloorBatch.factory_id == ctx.factory_id, FloorBatch.order_ref == o.order_no
            )
        ).all()
        data["floor_batches"] = [
            {"batch": b.batch_code, "station": b.station, "status": b.status} for b in batches
        ]
        sources += [
            _src(
                "floor batch",
                b.batch_code,
                f"/floor/batches/{b.batch_code}",
                "FactoryTrack (copy)",
                b.updated_at,
            )
            for b in batches
        ]
    if ctx.user.role in QUALITY_READERS:
        results = ctx.db.scalars(
            select(QualityResult).where(
                QualityResult.factory_id == ctx.factory_id, QualityResult.order_ref == o.order_no
            )
        ).all()
        data["inspections"] = [
            {"inspection": q.inspection_id, "decision": q.decision, "disposition": q.disposition}
            for q in results
        ]
        sources += [
            _src(
                "inspection",
                str(q.inspection_id),
                f"/quality/{q.inspection_id}",
                "VisionQC (copy)",
                q.reviewed_at or q.inspected_at,
            )
            for q in results
        ]
    data["delay_reasons"] = _delay_reasons(ctx, o, data)
    return {
        "data": data,
        "sources": sources,
        "caveats": [] if planned else ["No approved or released production plan includes this order."],
    }


def _delay_reasons(ctx: Context, o: SalesOrder, d: dict[str, Any]) -> list[str]:
    """Facts that put delivery at risk, each from a record above. Empty does not mean on time."""
    out = []
    if o.status in ACTIVE and o.delivery_date < ctx.today:
        out.append(f"Delivery date {o.delivery_date} has passed and the order is {o.status}.")
    for s in d["short_materials"]:
        out.append(f"{s['material']} is short by {s['short']} {s['uom']}.")
    if d["plan"] and d["plan"]["late_days"] > 0:
        out.append(
            f"Plan {d['plan']['schedule_no']} finishes it {d['plan']['late_days']} working days after its delivery date."
        )
    for b in d.get("floor_batches", []):
        if b["status"] == "QUARANTINED":
            out.append(f"Batch {b['batch']} is held after a quality rejection.")
    return out


def late_orders(ctx: Context, _: NoArgs) -> dict[str, Any]:
    plan = _latest_plan(ctx)
    planned_late = (
        {a["order_no"]: a for a in plan.results[plan.method]["assignments"] if a["late_days"] > 0}
        if plan
        else {}
    )
    orders = ctx.db.scalars(
        select(SalesOrder)
        .where(SalesOrder.factory_id == ctx.factory_id, SalesOrder.status.in_(ACTIVE))
        .order_by(SalesOrder.delivery_date)
    ).all()
    rows = []
    for o in orders:
        overdue = o.delivery_date < ctx.today
        p = planned_late.get(o.order_no)
        if overdue or p:
            rows.append(
                {
                    "id": o.id,
                    "order_no": o.order_no,
                    "status": o.status,
                    "delivery_date": o.delivery_date,
                    "overdue": overdue,
                    "planned_late_days": p["late_days"] if p else None,
                }
            )
    sources = [_src("order", str(r["order_no"]), f"/orders/{r['id']}") for r in rows[:50]]
    if plan:
        sources.append(_src("production plan", plan.schedule_no, f"/planning?plan={plan.id}"))
    caveats = (
        []
        if plan
        else ["No approved or released plan: only orders already past their delivery date are listed."]
    )
    return {
        "data": {"count": len(rows), "orders": rows[:50], "as_of": ctx.today},
        "sources": sources,
        "caveats": caveats,
    }


def material_position(ctx: Context, a: MaterialArgs) -> dict[str, Any]:
    m = ctx.db.scalar(
        select(Material).where(
            Material.factory_id == ctx.factory_id, Material.code == a.material_code.strip()
        )
    )
    if m is None:
        raise NotFound(f"Material {a.material_code}")
    row = next(r for r in metrics.shortages(ctx) if r["id"] == m.id)
    q = Decimal("0.0001")
    data = {
        "material": m.code,
        "name": m.name,
        "unit": m.uom,
        "on_hand": {
            loc.value: inventory.on_hand(ctx, m, loc).quantize(q)
            for loc in (Location.RAW, Location.QUARANTINE)
        },
        "reserved": Decimal(row["reserved"]).quantize(q),
        "incoming_on_open_supplier_orders": Decimal(row["incoming"]).quantize(q),
        "demand_of_unreserved_orders": Decimal(row["demand"]).quantize(q),
        "safety_stock": Decimal(row["safety_stock"]).quantize(q),
        "shortage": Decimal(row["shortage"]).quantize(q),
    }
    return {
        "data": data,
        "sources": [_src("stock ledger", m.code, "/inventory")],
        "caveats": ["Shortage = demand + safety stock - (RAW on hand - reserved) - incoming."],
    }


def quarantine(ctx: Context, _: NoArgs) -> dict[str, Any]:
    stock = [
        (inventory.on_hand(ctx, m, Location.QUARANTINE), m)
        for m in ctx.db.scalars(
            select(Material).where(Material.factory_id == ctx.factory_id).order_by(Material.code)
        )
    ]
    rows = [
        {"material": m.code, "uom": m.uom, "quantity": q}
        for q, m in sorted((x for x in stock if x[0] != 0), key=lambda x: (-x[0], x[1].code))
    ]
    pending = (
        ctx.db.scalar(
            select(func.count()).where(
                ApprovalRequest.factory_id == ctx.factory_id,
                ApprovalRequest.entity_type == "quarantine_disposition",
                ApprovalRequest.status == ApprovalStatus.PENDING,
            )
        )
        or 0
    )
    data: dict[str, Any] = {"materials": rows, "pending_dispositions": pending}
    sources = [_src("stock ledger", "QUARANTINE", "/inventory?view=dispositions")]
    if ctx.user.role in FLOOR_READERS:
        held = ctx.db.scalars(
            select(FloorBatch).where(
                FloorBatch.factory_id == ctx.factory_id, FloorBatch.status == "QUARANTINED"
            )
        ).all()
        data["held_floor_batches"] = [
            {"batch": b.batch_code, "order": b.order_ref, "station": b.station} for b in held
        ]
        sources += [
            _src(
                "floor batch",
                b.batch_code,
                f"/floor/batches/{b.batch_code}",
                "FactoryTrack (copy)",
                b.updated_at,
            )
            for b in held
        ]
    return {
        "data": data,
        "sources": sources,
        "caveats": [
            "Held floor batches are TextileFlow's copy of FactoryTrack's record. Their stock was moved to "
            "quarantine in the ledger when TextileFlow accepted the hold; see each batch's ledger answer."
        ],
    }


def supplier_performance(ctx: Context, a: SupplierArgs) -> dict[str, Any]:
    query = select(Supplier).where(Supplier.factory_id == ctx.factory_id).order_by(Supplier.code)
    if a.supplier_code:
        query = query.where(Supplier.code == a.supplier_code.strip())
    suppliers = ctx.db.scalars(query).all()
    if a.supplier_code and not suppliers:
        raise NotFound(f"Supplier {a.supplier_code}")
    history = procurement.supplier_history(ctx, [s.id for s in suppliers])
    rows = []
    for s in suppliers:
        h = history.get(s.id)
        rows.append(
            {
                "supplier": s.code,
                "name": s.name,
                "inspected_receipts": h.receipts if h else 0,
                "acceptance": h.acceptance if h else None,
                "on_time": h.on_time if h else None,
            }
        )
    return {
        "data": {"suppliers": sorted(rows, key=_supplier_rank)},
        "sources": [_src("goods receipts", s.code, "/procurement?view=receipts") for s in suppliers[:20]],
        "caveats": ["Rates count inspected receipts only; a supplier with no inspected receipt has no rate."],
    }


def _supplier_rank(r: dict[str, Any]) -> tuple:
    """Best on-time rate first, then acceptance; suppliers without inspected receipts last."""
    none = r["on_time"] is None
    return (none, -(r["on_time"] or 0), -(r["acceptance"] or 0), r["supplier"])


def invoice_matching(ctx: Context, _: NoArgs) -> dict[str, Any]:
    rows = ctx.db.execute(
        select(InvoiceMatch.status, func.count(), func.coalesce(func.sum(InvoiceMatch.amount_at_risk), 0))
        .where(InvoiceMatch.factory_id == ctx.factory_id)
        .group_by(InvoiceMatch.status)
    ).all()
    data = {"by_status": {s: {"invoices": n, "amount_at_risk_usd": Decimal(r)} for s, n, r in rows}}
    return {
        "data": data,
        "sources": [_src("invoice matches", "all", "/finance")],
        "caveats": [
            "Amounts at risk are in USD at the stored rates; nothing is paid or disputed by this summary."
        ],
    }


def production_plan(ctx: Context, _: NoArgs) -> dict[str, Any]:
    plan = ctx.db.scalar(
        select(ProductionSchedule)
        .where(ProductionSchedule.factory_id == ctx.factory_id)
        .order_by(ProductionSchedule.id.desc())
    )
    if plan is None:
        return {"data": None, "sources": [], "caveats": ["No production plan has been made."]}
    m = plan.results[plan.method]["metrics"]
    data = {
        "schedule_no": plan.schedule_no,
        "status": plan.status,
        "method": plan.method,
        "solver_status": plan.results["CP_SAT"]["status"],
        "starts_on": plan.starts_on,
        **m,
        "baselines": {k: plan.results[k]["metrics"] for k in ("EDD", "FIFO")},
        "not_planned": plan.inputs.get("waiting", []),
    }
    caveats = ["Cutting and finishing rates in the plan are assumptions, not measurements."]
    if plan.status not in ("APPROVED", "RELEASED"):
        caveats.append(f"This plan is {plan.status}: it is a proposal, not the plan in force.")
    return {
        "data": data,
        "sources": [_src("production plan", plan.schedule_no, f"/planning?plan={plan.id}")],
        "caveats": caveats,
    }


def inspections(ctx: Context, _: NoArgs) -> dict[str, Any]:
    rows = ctx.db.execute(
        select(
            QualityResult.decision,
            QualityResult.disposition,
            func.count(),
            func.max(QualityResult.inspected_at),
        )
        .where(QualityResult.factory_id == ctx.factory_id)
        .group_by(QualityResult.decision, QualityResult.disposition)
    ).all()
    latest = max((r[3] for r in rows if r[3]), default=None)
    data = {
        "groups": [{"model_decision": d, "person_disposition": p, "inspections": n} for d, p, n, _ in rows],
        "latest_inspection": latest,
    }
    return {
        "data": data,
        "sources": [_src("inspections", "all", "/quality", "VisionQC (copy)", latest)],
        "caveats": [
            "Counts are TextileFlow's copy of VisionQC's events; inspections not yet delivered are missing."
        ],
    }


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "order_status",
            "One order: status, delivery date, short materials, planned line and dates, floor batches, inspections and the facts that put delivery at risk.",
            OrderArgs,
            Perm.READ,
            order_status,
        ),
        Tool(
            "late_orders",
            "Active orders past their delivery date, or planned to finish after it in the approved plan.",
            NoArgs,
            Perm.READ,
            late_orders,
        ),
        Tool(
            "material_position",
            "One material: stock in RAW and QUARANTINE, reserved, incoming on open supplier orders, demand and shortage.",
            MaterialArgs,
            Perm.READ,
            material_position,
        ),
        Tool(
            "quarantine",
            "Quantities in quarantine by material, largest first; pending dispositions; batches held on the floor.",
            NoArgs,
            Perm.READ,
            quarantine,
        ),
        Tool(
            "supplier_performance",
            "Acceptance and on-time rates of suppliers from inspected goods receipts, best on-time rate first.",
            SupplierArgs,
            Perm.READ,
            supplier_performance,
        ),
        Tool(
            "invoice_matching",
            "Supplier invoices matched against orders and receipts: counts and amount at risk by status.",
            NoArgs,
            Perm.FINANCE_READ,
            invoice_matching,
        ),
        Tool(
            "production_plan",
            "The latest production plan: method, late orders, tardiness, makespan, baselines and orders not planned.",
            NoArgs,
            Perm.READ,
            production_plan,
        ),
        Tool(
            "inspections",
            "Fabric inspections by model decision and by the person's disposition.",
            NoArgs,
            None,
            inspections,
            frozenset(QUALITY_READERS),
        ),
    )
}


def run(ctx: Context, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one tool for the signed-in user. Arguments are validated; the user's rights are checked first."""
    tool = TOOLS.get(name)
    if tool is None:
        raise DomainError("unknown_tool", f"No tool {name}")
    if not tool.allowed(ctx.user.role):
        raise Forbidden("forbidden", f"Your role cannot use {name}")
    try:
        parsed = tool.args.model_validate(args)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'args'}: {x['msg']}" for x in e.errors())
        raise DomainError("bad_arguments", f"Arguments for {name} are not valid: {problems}") from e
    out = tool.run(ctx, parsed)
    return {"tool": name, "args": parsed.model_dump(), "ran_at": datetime.now(UTC), **out}


def catalogue(role: str) -> list[dict[str, Any]]:
    """The tools this role may use, with their argument schemas, for the page and for the model."""
    return [
        {"name": t.name, "description": t.description, "parameters": t.args.model_json_schema()}
        for t in TOOLS.values()
        if t.allowed(role)
    ]
