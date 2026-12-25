"""The stock ledger. Balances are sums of movements; nothing else stores a quantity on hand."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal

from garmentos_contracts.events import InventoryUpdated
from sqlalchemy import func, select, text

from ..context import Context
from ..errors import Conflict, DomainError
from ..models import (
    InventoryMovement,
    Location,
    Material,
    MaterialReservation,
    MovementType,
    Sku,
    StockAdjustment,
    StockCount,
)

ZERO = Decimal(0)
Item = Material | Sku


def _column(item: Item):
    return InventoryMovement.material_id if isinstance(item, Material) else InventoryMovement.sku_id


def lock_items(ctx: Context, items: Iterable[Item]) -> None:
    """Serialise writers per item. A fixed order means two transactions cannot deadlock."""
    keys = sorted({(1 if isinstance(i, Material) else 2, i.id) for i in items})
    for space, item_id in keys:
        ctx.db.execute(text("SELECT pg_advisory_xact_lock(:space, :id)"), {"space": space, "id": item_id})


def on_hand(ctx: Context, item: Item, location: Location) -> Decimal:
    ctx.db.flush()
    return (
        ctx.db.scalar(
            select(func.coalesce(func.sum(InventoryMovement.quantity), 0)).where(
                InventoryMovement.factory_id == ctx.factory_id,
                _column(item) == item.id,
                InventoryMovement.location == location,
            )
        )
        or ZERO
    )


def reserved(ctx: Context, material_id: int) -> Decimal:
    ctx.db.flush()
    return (
        ctx.db.scalar(
            select(func.coalesce(func.sum(MaterialReservation.quantity), 0)).where(
                MaterialReservation.factory_id == ctx.factory_id,
                MaterialReservation.material_id == material_id,
            )
        )
        or ZERO
    )


def available(ctx: Context, material: Material) -> Decimal:
    return on_hand(ctx, material, Location.RAW) - reserved(ctx, material.id)


def post(
    ctx: Context,
    item: Item,
    location: Location,
    kind: MovementType,
    quantity: Decimal,
    *,
    key: str,
    ref_type: str,
    ref_id: int | None,
    unit_cost: Decimal,
    reason: str | None = None,
    batch_no: str | None = None,
) -> InventoryMovement:
    """Add one movement. Refuses a repeated key and anything that would take the balance below zero."""
    lock_items(ctx, [item])
    if ctx.db.scalar(select(InventoryMovement.id).where(InventoryMovement.idempotency_key == key)):
        raise Conflict("duplicate_movement", "This stock movement is already recorded", key=key)
    if quantity < 0 and (have := on_hand(ctx, item, location)) + quantity < 0:
        raise DomainError(
            "insufficient_stock",
            f"{item.code}: {have:f} in {location}, {-quantity:f} needed",
            item=item.code,
            on_hand=str(have),
            needed=str(-quantity),
        )
    uom = item.uom if isinstance(item, Material) else "PCS"
    move = InventoryMovement(
        factory_id=ctx.factory_id,
        material_id=item.id if isinstance(item, Material) else None,
        sku_id=item.id if isinstance(item, Sku) else None,
        location=location,
        movement_type=kind,
        quantity=quantity,
        uom=uom,
        unit_cost_usd=unit_cost,
        batch_no=batch_no,
        ref_type=ref_type,
        ref_id=ref_id,
        reason=reason,
        source_system=ctx.source,
        idempotency_key=key,
        created_by=ctx.user.id,
        occurred_at=datetime.now(UTC),
    )
    ctx.db.add(move)
    ctx.emit(
        "inventory.updated",
        InventoryUpdated(
            item_code=item.code, location=location, movement_type=kind, quantity=quantity, uom=uom
        ),
        "inventory_item",
        item.code,
    )
    return move


def transfer(
    ctx: Context,
    item: Item,
    source: Location,
    target: Location,
    quantity: Decimal,
    *,
    key: str,
    kind: MovementType = MovementType.TRANSFER,
    ref_type: str,
    ref_id: int | None,
    unit_cost: Decimal,
    reason: str | None = None,
) -> None:
    if quantity <= 0:
        raise DomainError("bad_quantity", "Quantity must be greater than zero")
    if source == target:
        raise DomainError("same_location", "Choose two different locations")
    if isinstance(item, Material) and source == Location.RAW and kind == MovementType.TRANSFER:
        lock_items(ctx, [item])
        if (free := available(ctx, item)) < quantity:
            raise DomainError(
                "insufficient_stock", f"{item.code}: only {free:f} is not reserved", item=item.code
            )
    common = {"ref_type": ref_type, "ref_id": ref_id, "unit_cost": unit_cost, "reason": reason}
    post(ctx, item, source, kind, -quantity, key=f"{key}:out", **common)  # type: ignore[arg-type]
    post(ctx, item, target, kind, quantity, key=f"{key}:in", **common)  # type: ignore[arg-type]


def record_count(
    ctx: Context, material: Material, location: Location, counted: Decimal
) -> tuple[StockCount, Decimal]:
    """Store a physical count and return it with the difference from the ledger."""
    lock_items(ctx, [material])
    book = on_hand(ctx, material, location)
    count = StockCount(
        factory_id=ctx.factory_id,
        material_id=material.id,
        location=location,
        counted_qty=counted,
        counted_at=datetime.now(UTC),
        counted_by=ctx.user.id,
    )
    ctx.db.add(count)
    ctx.db.flush()
    ctx.audit(
        "stock.counted", "material", material.id, location=location, counted=str(counted), ledger=str(book)
    )
    return count, counted - book


def propose_adjustment(
    ctx: Context, material: Material, location: Location, quantity: Decimal, reason: str
) -> StockAdjustment:
    if quantity == 0:
        raise DomainError("bad_quantity", "The adjustment cannot be zero")
    if location == Location.QUARANTINE:
        # Stock leaves quarantine only by a disposition that someone with quality rights approves; an
        # adjustment there, paired with one in RAW, would get round that (audit F6).
        raise DomainError(
            "use_disposition",
            "Quarantined stock is changed by a disposition (release, return or write-off) under Inventory, "
            "Quarantine, not by an adjustment",
        )
    row = StockAdjustment(
        factory_id=ctx.factory_id,
        material_id=material.id,
        location=location,
        quantity=quantity,
        reason=reason,
        requested_by=ctx.user.id,
    )
    ctx.db.add(row)
    ctx.db.flush()
    ctx.audit("stock.adjustment_requested", "stock_adjustment", row.id, quantity=str(quantity), reason=reason)
    return row


def post_adjustment(ctx: Context, row: StockAdjustment) -> None:
    material = ctx.db.get_one(Material, row.material_id)
    post(
        ctx,
        material,
        Location(row.location),
        MovementType.ADJUST,
        row.quantity,
        key=f"adjustment:{row.id}",
        ref_type="stock_adjustment",
        ref_id=row.id,
        unit_cost=material.standard_cost_usd,
        reason=row.reason,
    )
    row.posted = True
