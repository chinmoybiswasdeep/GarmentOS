from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from ..models import (
    Buyer,
    FloorBatch,
    OrderAmendment,
    OrderStatus,
    OrderStatusHistory,
    ProductionRecord,
    QualityResult,
    SalesOrder,
    SalesOrderLine,
    User,
)
from ..security import FLOOR_READERS, QUALITY_READERS, Perm, allowed
from ..services import approvals, orders
from .deps import Ctx, Paged

router = APIRouter(prefix="/orders", tags=["orders"])
Price = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
Quantity = Annotated[int, Field(gt=0, le=10_000_000)]


class LineIn(BaseModel):
    sku_id: int
    quantity: Quantity
    unit_price: Price
    delivery_date: date | None = None


class OrderIn(BaseModel):
    buyer_id: int
    buyer_po_ref: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    order_date: date
    delivery_date: date
    lines: list[LineIn] = Field(min_length=1, max_length=200)


class ActionIn(BaseModel):
    version: int
    reason: str = Field(default="", max_length=1000)


class LineChange(BaseModel):
    line_no: int
    quantity: Quantity | None = None
    unit_price: Price | None = None


class AmendIn(BaseModel):
    version: int
    reason: str = Field(min_length=3, max_length=1000)
    delivery_date: date | None = None
    lines: list[LineChange] = []


ActionName = Literal[
    "submit",
    "request_approval",
    "check_materials",
    "start_production",
    "finish_production",
    "pass_quality",
    "send_to_rework",
    "finish_packing",
    "ship",
    "complete",
    "cancel",
]


@router.get("")
def list_orders(
    ctx: Ctx,
    page: Paged,
    q: str = "",
    status: OrderStatus | None = None,
    view: Literal["", "open", "overdue", "shipped", "in_production"] = "",
    sort: Literal["delivery", "newest"] = "newest",
) -> dict:
    qty, value = (
        func.sum(SalesOrderLine.quantity),
        func.sum(SalesOrderLine.quantity * SalesOrderLine.unit_price),
    )
    query = (
        select(SalesOrder, Buyer.name, qty, value)
        .join(Buyer, Buyer.id == SalesOrder.buyer_id)
        .join(SalesOrderLine, SalesOrderLine.order_id == SalesOrder.id)
        .where(SalesOrder.factory_id == ctx.factory_id)
        .group_by(SalesOrder.id, Buyer.name)
    )
    query = (
        query.order_by(SalesOrder.delivery_date, SalesOrder.id)
        if sort == "delivery"
        else query.order_by(SalesOrder.id.desc())
    )
    if q:
        query = query.where(
            or_(
                SalesOrder.order_no.icontains(q, autoescape=True),
                SalesOrder.buyer_po_ref.icontains(q, autoescape=True),
                Buyer.name.icontains(q, autoescape=True),
            )
        )
    if status:
        query = query.where(SalesOrder.status == status)
    if view in ("open", "overdue"):
        query = query.where(SalesOrder.status.not_in(orders.CLOSED))
    if view == "overdue":
        query = query.where(SalesOrder.delivery_date < ctx.today)
    if view == "shipped":
        query = query.where(SalesOrder.shipped_date.is_not(None))
    if view == "in_production":
        query = query.where(SalesOrder.status == OrderStatus.IN_PRODUCTION)
    return page.run(
        ctx.db,
        query,
        lambda o, buyer, pieces, amount: {
            "id": o.id,
            "order_no": o.order_no,
            "buyer": buyer,
            "buyer_po_ref": o.buyer_po_ref,
            "status": o.status,
            "currency": o.currency,
            "order_date": o.order_date,
            "delivery_date": o.delivery_date,
            "shipped_date": o.shipped_date,
            "quantity": pieces,
            "value": amount,
            "overdue": o.delivery_date < ctx.today and OrderStatus(o.status) not in orders.CLOSED,
        },
    )


@router.post("", status_code=201)
def create_order(ctx: Ctx, body: OrderIn) -> dict:
    lines = [
        orders.NewLine(x.sku_id, x.quantity, x.unit_price, x.delivery_date or body.delivery_date)
        for x in body.lines
    ]
    order = orders.create(
        ctx,
        buyer_id=body.buyer_id,
        buyer_po_ref=body.buyer_po_ref.strip(),
        currency=body.currency,
        order_date=body.order_date,
        delivery_date=body.delivery_date,
        lines=lines,
    )
    return {"id": order.id, "order_no": order.order_no, "version": order.version}


@router.get("/{order_id}")
def get_order(ctx: Ctx, order_id: int) -> dict:
    order = ctx.load(SalesOrder, order_id)
    status = OrderStatus(order.status)
    needs = orders.order_requirements(ctx, order)
    held = {r.material_id: r.quantity for r in orders.reservations(ctx, order)}
    made, defects = ctx.db.execute(
        select(
            func.coalesce(func.sum(ProductionRecord.qty_good), 0),
            func.coalesce(func.sum(ProductionRecord.qty_defect), 0),
        ).where(ProductionRecord.order_id == order.id)
    ).one()
    history = ctx.db.execute(
        select(OrderStatusHistory, User.full_name)
        .outerjoin(User, User.id == OrderStatusHistory.user_id)
        .where(OrderStatusHistory.order_id == order.id)
        .order_by(OrderStatusHistory.id)
    ).all()
    amendments = ctx.db.execute(
        select(OrderAmendment, User.full_name)
        .join(User, User.id == OrderAmendment.user_id)
        .where(OrderAmendment.order_id == order.id)
        .order_by(OrderAmendment.id.desc())
    ).all()
    pending = approvals.open_request(ctx, "sales_order", order.id)
    return {
        "id": order.id,
        "order_no": order.order_no,
        "buyer_id": order.buyer_id,
        "buyer": order.buyer.name,
        "buyer_po_ref": order.buyer_po_ref,
        "status": status,
        "currency": order.currency,
        "order_date": order.order_date,
        "delivery_date": order.delivery_date,
        "shipped_date": order.shipped_date,
        "version": order.version,
        "source_document_id": order.source_document_id,
        "approval_id": pending.id if pending else None,
        "lines": [
            {
                "line_no": x.line_no,
                "sku_id": x.sku_id,
                "product_id": x.sku.product_id,
                "sku": x.sku.code,
                "color": x.sku.color,
                "size": x.sku.size,
                "quantity": x.quantity,
                "unit_price": x.unit_price,
                "delivery_date": x.delivery_date,
            }
            for x in order.lines
        ],
        "materials": [
            {
                "code": r.material.code,
                "name": r.material.name,
                "uom": r.material.uom,
                "required": r.required,
                "reserved": held.get(r.material.id, 0),
                "available": r.available,
                "shortage": 0 if r.material.id in held else r.shortage,
            }
            for r in needs
        ],
        "production": {"good": made, "defect": defects},
        "margin": orders.profitability(ctx, order) if allowed(ctx.user.role, Perm.FINANCE_READ) else None,
        "actions": [
            a
            for a, (sources, _, perm) in orders.ACTIONS.items()
            if status in sources and allowed(ctx.user.role, perm)
        ],
        "amendable": status in orders.AMENDABLE and allowed(ctx.user.role, Perm.ORDER_WRITE),
        "history": [
            {"from": h.from_status, "to": h.to_status, "at": h.at, "who": who, "reason": h.reason}
            for h, who in history
        ],
        "amendments": [
            {"version": a.to_version, "changes": a.changes, "reason": a.reason, "who": who, "at": a.at}
            for a, who in amendments
        ],
        **floor_and_quality(ctx, order.order_no),
    }


def floor_and_quality(ctx: Ctx, order_no: str) -> dict:
    """What FactoryTrack and VisionQC reported about this order, from their events (read-only copies).

    Each copy follows the read rights of the application that owns it (audit F11): None for a role that
    application would refuse, so the page can say it is not shown rather than that there is nothing."""
    out = _floor_and_quality(ctx, order_no)
    return {
        "floor": out["floor"] if ctx.user.role in FLOOR_READERS else None,
        "quality": out["quality"] if ctx.user.role in QUALITY_READERS else None,
    }


def _floor_and_quality(ctx: Ctx, order_no: str) -> dict:
    batches = list(
        ctx.db.scalars(
            select(FloorBatch)
            .where(FloorBatch.factory_id == ctx.factory_id, FloorBatch.order_ref == order_no)
            .order_by(FloorBatch.batch_code)
        )
    )
    codes = [b.batch_code for b in batches]
    results = ctx.db.scalars(
        select(QualityResult)
        .where(
            QualityResult.factory_id == ctx.factory_id,
            or_(QualityResult.order_ref == order_no, QualityResult.batch_ref.in_(codes or [""])),
        )
        .order_by(QualityResult.inspection_id.desc())
        .limit(50)
    )
    return {
        "floor": [
            {
                "batch_code": b.batch_code,
                "description": b.description,
                "quantity": b.quantity,
                "uom": b.uom,
                "station": b.station,
                "status": b.status,
                "hold_inspection_id": b.hold_inspection_id,
                "hold_reason": b.hold_reason,
                "last_moved_at": b.last_moved_at,
            }
            for b in batches
        ],
        "quality": [
            {
                "inspection_id": q.inspection_id,
                "batch_ref": q.batch_ref,
                "station": q.station_code,
                "status": q.status,
                "decision": q.decision,
                "score": q.score,
                "disposition": q.disposition,
                "inspected_at": q.inspected_at,
                "reviewed_at": q.reviewed_at,
            }
            for q in results
        ],
    }


@router.post("/{order_id}/actions/{action}")
def act(ctx: Ctx, order_id: int, action: ActionName, body: ActionIn) -> dict:
    order = orders.act(ctx, order_id, action, body.version, body.reason)
    return {"id": order.id, "status": order.status, "version": order.version}


@router.post("/{order_id}/amendments")
def amend(ctx: Ctx, order_id: int, body: AmendIn) -> dict:
    order = orders.amend(
        ctx,
        order_id,
        body.version,
        body.reason,
        delivery_date=body.delivery_date,
        lines={x.line_no: (x.quantity, x.unit_price) for x in body.lines},
    )
    return {"id": order.id, "status": order.status, "version": order.version}
