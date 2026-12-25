"""Order lifecycle, amendments, material requirements and margin."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_UP, Decimal

from garmentos_contracts.events import (
    MaterialRequirement,
    MaterialRequirementCreated,
    OrderApproved,
    OrderCancelled,
    OrderCreated,
    OrderLinePayload,
    OrderUpdated,
)
from sqlalchemy import func, select

from ..context import Context
from ..errors import Conflict, DomainError, NotFound
from ..models import (
    BomItem,
    Buyer,
    FxRate,
    InventoryMovement,
    Location,
    Material,
    MaterialReservation,
    MovementType,
    OrderAmendment,
    OrderStatusHistory,
    Product,
    ProductionRecord,
    SalesOrder,
    SalesOrderLine,
    Sku,
)
from ..models import OrderStatus as S
from ..security import Perm
from . import approvals, stock

ZERO = Decimal(0)
CENT = Decimal("0.01")

TRANSITIONS: dict[S, set[S]] = {
    S.DRAFT: {S.VALIDATION_REQUIRED, S.CANCELLED},
    S.VALIDATION_REQUIRED: {S.APPROVAL_PENDING, S.DRAFT, S.CANCELLED},
    S.APPROVAL_PENDING: {S.APPROVED, S.DRAFT, S.VALIDATION_REQUIRED, S.CANCELLED},
    S.APPROVED: {S.MATERIAL_PENDING, S.PRODUCTION_READY, S.VALIDATION_REQUIRED, S.CANCELLED},
    S.MATERIAL_PENDING: {S.PRODUCTION_READY, S.VALIDATION_REQUIRED, S.CANCELLED},
    S.PRODUCTION_READY: {S.IN_PRODUCTION, S.VALIDATION_REQUIRED, S.CANCELLED},
    S.IN_PRODUCTION: {S.QUALITY_CONTROL, S.CANCELLED},
    # Rework sends the order back to the line. Stock does not move: the pieces stay booked as finished
    # goods and are reworked in place. After quality control an order can no longer be cancelled here,
    # because finished goods exist; that needs a manager outside this workflow.
    S.QUALITY_CONTROL: {S.PACKAGING, S.IN_PRODUCTION},
    S.PACKAGING: {S.READY_TO_SHIP},
    S.READY_TO_SHIP: {S.SHIPPED},
    S.SHIPPED: {S.COMPLETED},
    S.COMPLETED: set(),
    S.CANCELLED: set(),
}
AMENDABLE = {
    S.DRAFT,
    S.VALIDATION_REQUIRED,
    S.APPROVAL_PENDING,
    S.APPROVED,
    S.MATERIAL_PENDING,
    S.PRODUCTION_READY,
}
CLOSED = {S.SHIPPED, S.COMPLETED, S.CANCELLED}

# What a person can ask for directly: action -> (from states, target, permission).
# Approval is absent on purpose, because it only happens through an approval request.
ACTIONS: dict[str, tuple[set[S], S, Perm]] = {
    "submit": ({S.DRAFT}, S.VALIDATION_REQUIRED, Perm.ORDER_WRITE),
    "request_approval": ({S.VALIDATION_REQUIRED}, S.APPROVAL_PENDING, Perm.ORDER_WRITE),
    "check_materials": ({S.APPROVED, S.MATERIAL_PENDING}, S.PRODUCTION_READY, Perm.ORDER_WRITE),
    "start_production": ({S.PRODUCTION_READY}, S.IN_PRODUCTION, Perm.ORDER_PRODUCE),
    "finish_production": ({S.IN_PRODUCTION}, S.QUALITY_CONTROL, Perm.ORDER_PRODUCE),
    "pass_quality": ({S.QUALITY_CONTROL}, S.PACKAGING, Perm.ORDER_PRODUCE),
    "send_to_rework": ({S.QUALITY_CONTROL}, S.IN_PRODUCTION, Perm.ORDER_PRODUCE),
    "finish_packing": ({S.PACKAGING}, S.READY_TO_SHIP, Perm.ORDER_PRODUCE),
    "ship": ({S.READY_TO_SHIP}, S.SHIPPED, Perm.ORDER_SHIP),
    "complete": ({S.SHIPPED}, S.COMPLETED, Perm.ORDER_WRITE),
    "cancel": (
        {s for s, targets in TRANSITIONS.items() if S.CANCELLED in targets},
        S.CANCELLED,
        Perm.ORDER_WRITE,
    ),
}


@dataclass(frozen=True)
class NewLine:
    sku_id: int
    quantity: int
    unit_price: Decimal
    delivery_date: date


@dataclass(frozen=True)
class Requirement:
    material: Material
    required: Decimal
    available: Decimal

    @property
    def shortage(self) -> Decimal:
        return max(ZERO, self.required - self.available)


def _move(ctx: Context, order: SalesOrder, target: S, reason: str) -> None:
    """The only place an order's status changes."""
    current = S(order.status)
    if target not in TRANSITIONS[current]:
        raise Conflict("bad_transition", f"An order cannot go from {current} to {target}")
    order.status = target
    ctx.db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=current,
            to_status=target,
            user_id=ctx.user.id,
            reason=reason,
            at=datetime.now(UTC),
        )
    )
    ctx.audit("order.status_changed", "sales_order", order.id, before=current, after=target, reason=reason)
    ctx.emit(
        "order.updated",
        OrderUpdated(order_no=order.order_no, order_version=order.version, status=target),
        "order",
        order.order_no,
    )


def create(
    ctx: Context,
    *,
    buyer_id: int,
    buyer_po_ref: str,
    currency: str,
    order_date: date,
    delivery_date: date,
    lines: list[NewLine],
    source_document_id: int | None = None,
) -> SalesOrder:
    ctx.require(Perm.ORDER_WRITE)
    buyer = ctx.load(Buyer, buyer_id)
    if ctx.db.get(FxRate, currency) is None:
        raise DomainError("unknown_currency", f"No exchange rate is configured for {currency}")
    if not lines:
        raise DomainError("no_lines", "An order needs at least one line")
    if delivery_date < order_date or any(x.delivery_date < order_date for x in lines):
        raise DomainError("bad_dates", "Delivery cannot be before the order date")
    if any(x.quantity <= 0 or x.unit_price < 0 for x in lines):
        raise DomainError("bad_line", "Quantities must be positive and prices cannot be negative")
    if ctx.db.scalar(
        select(SalesOrder.id).where(SalesOrder.buyer_id == buyer.id, SalesOrder.buyer_po_ref == buyer_po_ref)
    ):
        raise Conflict("duplicate_order", f"{buyer.name} already has an order with reference {buyer_po_ref}")
    skus = [ctx.load(Sku, x.sku_id) for x in lines]
    ctx.db.execute(select(func.pg_advisory_xact_lock(3, ctx.factory_id)))  # order numbers are sequential
    last = (
        ctx.db.scalar(
            select(func.max(func.cast(func.substr(SalesOrder.order_no, 4), SalesOrder.id.type))).where(
                SalesOrder.factory_id == ctx.factory_id
            )
        )
        or 1000
    )
    order = SalesOrder(
        factory_id=ctx.factory_id,
        order_no=f"PO-{last + 1}",
        buyer=buyer,
        buyer_po_ref=buyer_po_ref,
        status=S.DRAFT,
        currency=currency,
        order_date=order_date,
        delivery_date=delivery_date,
        source_document_id=source_document_id,
    )
    order.lines = [
        SalesOrderLine(
            line_no=i + 1,
            sku=sku,
            quantity=x.quantity,
            unit_price=x.unit_price,
            delivery_date=x.delivery_date,
        )
        for i, (x, sku) in enumerate(zip(lines, skus, strict=True))
    ]
    ctx.db.add(order)
    ctx.db.flush()
    ctx.db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=None,
            to_status=S.DRAFT,
            user_id=ctx.user.id,
            reason="Order created",
            at=datetime.now(UTC),
        )
    )
    ctx.audit(
        "order.created",
        "sales_order",
        order.id,
        order_no=order.order_no,
        source_document_id=source_document_id,
    )
    ctx.emit(
        "order.created",
        OrderCreated(
            order_no=order.order_no,
            buyer_code=buyer.code,
            delivery_date=delivery_date,
            lines=[OrderLinePayload(sku_code=x.sku.code, quantity=x.quantity) for x in order.lines],
        ),
        "order",
        order.order_no,
    )
    return order


def amend(
    ctx: Context,
    order_id: int,
    expected_version: int,
    reason: str,
    *,
    delivery_date: date | None,
    lines: dict[int, tuple[int | None, Decimal | None]],
) -> SalesOrder:
    """Change quantities, prices or the delivery date. An approved order has to be approved again."""
    ctx.require(Perm.ORDER_WRITE)
    order = ctx.load(SalesOrder, order_id, lock=True)
    if order.version != expected_version:
        raise Conflict(
            "stale_version", "Someone changed this order while you were editing. Reload it and try again"
        )
    if S(order.status) not in AMENDABLE:
        raise Conflict("not_amendable", f"An order in {order.status} can no longer be amended")
    changes: list[dict[str, str]] = []

    def change(target: object, attribute: str, label: str, new: object) -> None:
        old = getattr(target, attribute)
        if new is not None and new != old:
            changes.append({"field": label, "from": str(old), "to": str(new)})
            setattr(target, attribute, new)

    by_no = {x.line_no: x for x in order.lines}
    if delivery_date:
        if delivery_date < order.order_date:
            raise DomainError("bad_dates", "Delivery cannot be before the order date")
        change(order, "delivery_date", "delivery_date", delivery_date)
        for line in order.lines:
            line.delivery_date = delivery_date
    for line_no, (quantity, unit_price) in lines.items():
        if line_no not in by_no:
            raise NotFound(f"Line {line_no}")
        change(by_no[line_no], "quantity", f"line {line_no} quantity", quantity)
        change(by_no[line_no], "unit_price", f"line {line_no} unit price", unit_price)
    if not changes:
        raise DomainError("no_changes", "Nothing was changed")
    order.version += 1
    ctx.db.add(
        OrderAmendment(
            order_id=order.id, to_version=order.version, changes=changes, reason=reason, user_id=ctx.user.id
        )
    )
    ctx.audit("order.amended", "sales_order", order.id, version=order.version, changes=changes, reason=reason)
    approvals.invalidate(ctx, "sales_order", order.id, f"Order amended to version {order.version}")
    release_reservations(ctx, order)
    if S(order.status) not in {S.DRAFT, S.VALIDATION_REQUIRED}:
        _move(ctx, order, S.VALIDATION_REQUIRED, f"Amended: {reason}")
    return order


# --- materials ------------------------------------------------------------------------------------
def requirements(ctx: Context, items: list[tuple[int, int]]) -> list[Requirement]:
    """Materials for (sku_id, quantity) pairs: quantity x consumption x (1 + wastage), rounded up to 0.01."""
    need: dict[int, Decimal] = defaultdict(lambda: ZERO)
    products = {
        row.id: row.product_id
        for row in ctx.db.execute(select(Sku.id, Sku.product_id).where(Sku.id.in_([i for i, _ in items])))
    }
    bom: dict[int, list[BomItem]] = defaultdict(list)
    for part in ctx.db.scalars(select(BomItem).where(BomItem.product_id.in_(set(products.values())))):
        bom[part.product_id].append(part)
    for sku_id, quantity in items:
        parts = bom[products[sku_id]]
        if not parts:
            raise DomainError(
                "no_bom", "This product has no bill of materials, so requirements cannot be calculated"
            )
        for part in parts:
            need[part.material_id] += quantity * part.qty_per_unit * (1 + part.wastage_rate)
    materials = ctx.db.scalars(select(Material).where(Material.id.in_(need)).order_by(Material.id))
    return [Requirement(m, need[m.id].quantize(CENT, ROUND_UP), stock.available(ctx, m)) for m in materials]


def order_requirements(ctx: Context, order: SalesOrder) -> list[Requirement]:
    return requirements(ctx, [(x.sku_id, x.quantity) for x in order.lines])


def reservations(ctx: Context, order: SalesOrder) -> list[MaterialReservation]:
    return list(ctx.db.scalars(select(MaterialReservation).where(MaterialReservation.order_id == order.id)))


def release_reservations(ctx: Context, order: SalesOrder) -> None:
    for row in reservations(ctx, order):
        ctx.db.delete(row)
    ctx.db.flush()


def _reserve(ctx: Context, order: SalesOrder) -> list[Requirement]:
    """Reserve everything or nothing. Returns the requirements; any shortage means nothing was reserved."""
    release_reservations(ctx, order)
    stock.lock_items(ctx, [r.material for r in order_requirements(ctx, order)])
    rows = order_requirements(ctx, order)
    if not any(r.shortage for r in rows):
        for r in rows:
            ctx.db.add(
                MaterialReservation(
                    factory_id=ctx.factory_id,
                    order_id=order.id,
                    material_id=r.material.id,
                    quantity=r.required,
                )
            )
        ctx.db.flush()
    return rows


def _check_materials(ctx: Context, order: SalesOrder, reason: str) -> None:
    rows = _reserve(ctx, order)
    ctx.emit(
        "material.requirement.created",
        MaterialRequirementCreated(
            order_no=order.order_no,
            requirements=[
                MaterialRequirement(
                    material_code=r.material.code,
                    required=r.required,
                    shortage=r.shortage,
                    uom=r.material.uom,
                )
                for r in rows
            ],
        ),
        "order",
        order.order_no,
    )
    short = [r for r in rows if r.shortage]
    if not short:
        _move(ctx, order, S.PRODUCTION_READY, reason or "All materials reserved")
    elif S(order.status) == S.APPROVED:
        _move(ctx, order, S.MATERIAL_PENDING, "Short of " + ", ".join(r.material.code for r in short))


def _start_production(ctx: Context, order: SalesOrder) -> None:
    held = reservations(ctx, order)
    if not held:
        if short := [r.material.code for r in _reserve(ctx, order) if r.shortage]:
            raise DomainError("insufficient_stock", f"Not enough stock of {', '.join(short)}")
        held = reservations(ctx, order)
    materials = {
        m.id: m
        for m in ctx.db.scalars(select(Material).where(Material.id.in_([h.material_id for h in held])))
    }
    stock.lock_items(ctx, materials.values())
    for row in held:
        m = materials[row.material_id]
        stock.transfer(
            ctx,
            m,
            Location.RAW,
            Location.WIP,
            row.quantity,
            kind=MovementType.ISSUE,
            key=f"issue:{order.id}:{m.id}",
            ref_type="sales_order",
            ref_id=order.id,
            unit_cost=m.standard_cost_usd,
        )
    release_reservations(ctx, order)


def _order_wip(ctx: Context, order: SalesOrder) -> list[tuple[Material, Decimal]]:
    total = func.sum(InventoryMovement.quantity)
    return [
        (m, held)
        for m, held in ctx.db.execute(
            select(Material, total)
            .join(InventoryMovement, InventoryMovement.material_id == Material.id)
            .where(
                InventoryMovement.ref_type == "sales_order",
                InventoryMovement.ref_id == order.id,
                InventoryMovement.location == Location.WIP,
            )
            .group_by(Material.id)
            .having(total > 0)
            .order_by(Material.id)
        )
    ]


def _finish_production(ctx: Context, order: SalesOrder) -> None:
    """Consume what the order still holds in WIP and book the pieces not already booked."""
    stock.lock_items(ctx, [m for m, _ in _order_wip(ctx, order)] + [x.sku for x in order.lines])
    for m, quantity in _order_wip(ctx, order):
        stock.post(
            ctx,
            m,
            Location.WIP,
            MovementType.CONSUME,
            -quantity,
            key=f"consume:{order.id}:{m.id}",
            ref_type="sales_order",
            ref_id=order.id,
            unit_cost=m.standard_cost_usd,
        )
    pieces = sum(x.quantity for x in order.lines)
    unit_cost = (_consumed_cost(ctx, order) / pieces).quantize(Decimal("0.0001"))
    done: dict[int, Decimal] = {
        k: v
        for k, v in ctx.db.execute(
            select(InventoryMovement.sku_id, func.sum(InventoryMovement.quantity))
            .where(
                InventoryMovement.ref_type == "sales_order",
                InventoryMovement.ref_id == order.id,
                InventoryMovement.movement_type == MovementType.PRODUCE,
            )
            .group_by(InventoryMovement.sku_id)
        )
        if k
    }
    for line in order.lines:
        booked = min(done.get(line.sku_id, ZERO), Decimal(line.quantity))
        done[line.sku_id] = done.get(line.sku_id, ZERO) - booked
        if line.quantity > booked:
            stock.post(
                ctx,
                line.sku,
                Location.FINISHED,
                MovementType.PRODUCE,
                line.quantity - booked,
                key=f"produce:{order.id}:{line.line_no}",
                ref_type="sales_order",
                ref_id=order.id,
                unit_cost=unit_cost,
            )


def _ship(ctx: Context, order: SalesOrder) -> None:
    stock.lock_items(ctx, [x.sku for x in order.lines])
    for line in order.lines:
        stock.post(
            ctx,
            line.sku,
            Location.FINISHED,
            MovementType.SHIP,
            Decimal(-line.quantity),
            key=f"ship:{order.id}:{line.line_no}",
            ref_type="sales_order",
            ref_id=order.id,
            unit_cost=ZERO,
        )
    order.shipped_date = ctx.today


def _cancel(ctx: Context, order: SalesOrder, reason: str) -> None:
    # Pieces booked by finish_production stay in finished stock under this order. Rework returns an
    # order to IN_PRODUCTION, from where cancel is otherwise legal, so refuse it once pieces exist:
    # what happens to made goods is a decision for a person, not a side effect of cancelling.
    produced = ctx.db.scalar(
        select(func.coalesce(func.sum(InventoryMovement.quantity), 0)).where(
            InventoryMovement.ref_type == "sales_order",
            InventoryMovement.ref_id == order.id,
            InventoryMovement.movement_type == MovementType.PRODUCE,
        )
    )
    if produced:
        raise Conflict(
            "finished_goods_exist",
            f"{produced:.0f} finished pieces are booked to this order. Finish and ship the order, "
            "or record what happens to the pieces, before it can be cancelled",
        )
    release_reservations(ctx, order)
    approvals.invalidate(ctx, "sales_order", order.id, "Order cancelled")
    wip = _order_wip(ctx, order)
    stock.lock_items(ctx, [m for m, _ in wip])
    for m, quantity in wip:
        stock.transfer(
            ctx,
            m,
            Location.WIP,
            Location.RAW,
            quantity,
            key=f"cancel:{order.id}:{m.id}",
            ref_type="sales_order",
            ref_id=order.id,
            unit_cost=m.standard_cost_usd,
            reason=reason,
        )
    ctx.emit(
        "order.cancelled", OrderCancelled(order_no=order.order_no, reason=reason), "order", order.order_no
    )


def act(ctx: Context, order_id: int, action: str, expected_version: int, reason: str = "") -> SalesOrder:
    sources, target, permission = ACTIONS[action]
    ctx.require(permission)
    order = ctx.load(SalesOrder, order_id, lock=True)
    if order.version != expected_version:
        raise Conflict("stale_version", "Someone changed this order. Reload it and try again")
    if S(order.status) not in sources:
        raise Conflict("bad_transition", f"'{action}' is not possible while the order is {order.status}")
    if action == "check_materials":
        _check_materials(ctx, order, reason)
        return order
    if action in ("cancel", "send_to_rework") and not reason.strip():
        raise DomainError(
            "reason_required", f"Give a reason for the {'cancellation' if action == 'cancel' else 'rework'}"
        )
    if action == "cancel":
        _cancel(ctx, order, reason)
    elif action == "request_approval":
        order_requirements(ctx, order)  # refuses an order whose product has no BOM
        approvals.request(
            ctx, "sales_order", order.id, order.version, f"Order {order.order_no} for {order.buyer.name}"
        )
    elif action == "start_production":
        _start_production(ctx, order)
    elif action == "finish_production":
        _finish_production(ctx, order)
    elif action == "ship":
        _ship(ctx, order)
    _move(ctx, order, target, reason or action.replace("_", " ").capitalize())
    return order


def _approved(ctx: Context, order: SalesOrder, comment: str) -> None:
    _move(ctx, order, S.APPROVED, comment or "Approved")
    ctx.emit(
        "order.approved",
        OrderApproved(order_no=order.order_no, order_version=order.version),
        "order",
        order.order_no,
    )


def _declined(ctx: Context, order: SalesOrder, comment: str) -> None:
    _move(ctx, order, S.DRAFT, comment)


approvals.HANDLERS["sales_order"] = approvals.Handler(SalesOrder, Perm.ORDER_APPROVE, _approved, _declined)  # type: ignore[arg-type]


def approve_from_document(ctx: Context, order: SalesOrder, comment: str) -> None:
    """The approver already reviewed these exact values on the document, so the order is not reviewed twice."""
    for status, reason in (
        (S.VALIDATION_REQUIRED, "Extracted fields validated"),
        (S.APPROVAL_PENDING, "Document submitted for approval"),
    ):
        _move(ctx, order, status, reason)
    _approved(ctx, order, comment or "Approved with source document")


# --- margin ---------------------------------------------------------------------------------------
def _consumed_cost(ctx: Context, order: SalesOrder) -> Decimal:
    ctx.db.flush()
    return (
        ctx.db.scalar(
            select(
                func.coalesce(func.sum(-InventoryMovement.quantity * InventoryMovement.unit_cost_usd), 0)
            ).where(
                InventoryMovement.ref_type == "sales_order",
                InventoryMovement.ref_id == order.id,
                InventoryMovement.movement_type == MovementType.CONSUME,
            )
        )
        or ZERO
    )


def profitability(ctx: Context, order: SalesOrder) -> dict[str, object]:
    """Gross margin in USD. Actual cost once production has finished, standard cost before that."""
    fx = ctx.db.get_one(FxRate, order.currency)
    revenue = sum((x.quantity * x.unit_price for x in order.lines), ZERO)
    minutes = (
        ctx.db.scalar(
            select(func.coalesce(func.sum(ProductionRecord.labour_minutes), 0)).where(
                ProductionRecord.order_id == order.id
            )
        )
        or 0
    )
    actual = (
        S(order.status) in {S.QUALITY_CONTROL, S.PACKAGING, S.READY_TO_SHIP, S.SHIPPED, S.COMPLETED}
        and minutes > 0
    )
    if actual:
        material = _consumed_cost(ctx, order)
        labour_minutes = Decimal(minutes)
    else:
        material = sum(
            (r.required * r.material.standard_cost_usd for r in order_requirements(ctx, order)), ZERO
        )
        labour_minutes = (
            ctx.db.scalar(
                select(func.sum(SalesOrderLine.quantity * Product.standard_minutes))
                .join(Sku, SalesOrderLine.sku_id == Sku.id)
                .join(Product, Sku.product_id == Product.id)
                .where(SalesOrderLine.order_id == order.id)
            )
            or ZERO
        )
    labour = labour_minutes * ctx.factory.labour_cost_per_minute_usd
    overhead = (material + labour) * ctx.factory.overhead_rate
    revenue_usd = revenue * fx.usd_per_unit
    margin = revenue_usd - material - labour - overhead
    return {
        "basis": "actual" if actual else "standard",
        "currency": order.currency,
        "revenue": revenue.quantize(CENT),
        "usd_per_unit": fx.usd_per_unit,
        "revenue_usd": revenue_usd.quantize(CENT),
        "material_usd": material.quantize(CENT),
        "labour_usd": labour.quantize(CENT),
        "overhead_usd": overhead.quantize(CENT),
        "margin_usd": margin.quantize(CENT),
        "margin_rate": (margin / revenue_usd).quantize(Decimal("0.0001")) if revenue_usd else None,
    }
