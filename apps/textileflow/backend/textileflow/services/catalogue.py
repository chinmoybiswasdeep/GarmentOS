"""Master data: buyers, products, SKUs, bills of materials and supplier quotations.

Every change is audited with the values before and after. A record that orders, receipts or other records
point to cannot be deleted; the database's foreign keys are the final word, and a race that slips past
the checks here still ends in a 409, not a 500.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..context import Context
from ..errors import Conflict, DomainError
from ..models import (
    BomItem,
    Buyer,
    FxRate,
    Material,
    OrderStatus,
    Product,
    SalesOrder,
    SalesOrderLine,
    Sku,
    Supplier,
    SupplierQuotation,
)
from ..security import Perm

# Orders in these states hold reservations or material on the line that were sized from the current BOM.
BOM_LOCKED = {
    OrderStatus.MATERIAL_PENDING,
    OrderStatus.PRODUCTION_READY,
    OrderStatus.IN_PRODUCTION,
    OrderStatus.QUALITY_CONTROL,
}


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal | date):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _snapshot(row: Any, fields: list[str]) -> dict[str, Any]:
    return {f: _plain(getattr(row, f)) for f in fields}


def _flush(ctx: Context, code: str, message: str) -> None:
    """Flush inside a savepoint so a constraint failure becomes a clean 409 and the session stays usable."""
    try:
        with ctx.db.begin_nested():
            ctx.db.flush()
    except IntegrityError as error:
        raise Conflict(code, message) from error


def _check_currency(ctx: Context, currency: str) -> None:
    if ctx.db.get(FxRate, currency) is None:
        raise DomainError("unknown_currency", f"No exchange rate is configured for {currency}")


def _taken(ctx: Context, model: Any, code: str, exclude: int | None = None) -> bool:
    query = select(model.id).where(model.factory_id == ctx.factory_id, func.lower(model.code) == code.lower())
    if exclude is not None:
        query = query.where(model.id != exclude)
    return ctx.db.scalar(query) is not None


def _update(ctx: Context, row: Any, entity: str, changes: dict[str, Any]) -> None:
    changes = {k: v for k, v in changes.items() if v is not None and getattr(row, k) != v}
    if not changes:
        return
    before = _snapshot(row, list(changes))
    for k, v in changes.items():
        setattr(row, k, v)
    _flush(ctx, f"{entity}_conflict", f"This {entity} clashes with another record")
    ctx.audit(f"{entity}.updated", entity, row.id, before=before, after=_snapshot(row, list(changes)))


def _delete(ctx: Context, row: Any, entity: str, label: str) -> None:
    ctx.db.delete(row)
    _flush(ctx, f"{entity}_in_use", f"{label} is used by other records and cannot be deleted")
    ctx.audit(f"{entity}.deleted", entity, row.id, code=getattr(row, "code", None))


# --- buyers ------------------------------------------------------------------------------------------

BUYER_FIELDS = ["code", "name", "country", "currency", "payment_terms_days", "contact_email"]


def create_buyer(ctx: Context, **values: Any) -> Buyer:
    ctx.require(Perm.CATALOGUE_WRITE)
    _check_currency(ctx, values["currency"])
    if _taken(ctx, Buyer, values["code"]):
        raise Conflict("duplicate_code", f"A buyer with code {values['code']} already exists")
    buyer = Buyer(factory_id=ctx.factory_id, **values)
    ctx.db.add(buyer)
    _flush(ctx, "duplicate_code", f"A buyer with code {values['code']} already exists")
    ctx.audit("buyer.created", "buyer", buyer.id, after=_snapshot(buyer, BUYER_FIELDS))
    return buyer


def update_buyer(ctx: Context, buyer_id: int, **values: Any) -> Buyer:
    ctx.require(Perm.CATALOGUE_WRITE)
    buyer = ctx.load(Buyer, buyer_id, lock=True)
    if values.get("currency") and values["currency"] != buyer.currency:
        _check_currency(ctx, values["currency"])
        if ctx.db.scalar(select(func.count()).where(SalesOrder.buyer_id == buyer.id)):
            raise Conflict("currency_in_use", "This buyer has orders, so its currency cannot change")
    if values.get("code") and _taken(ctx, Buyer, values["code"], exclude=buyer.id):
        raise Conflict("duplicate_code", f"A buyer with code {values['code']} already exists")
    _update(ctx, buyer, "buyer", values)
    return buyer


def delete_buyer(ctx: Context, buyer_id: int) -> None:
    ctx.require(Perm.CATALOGUE_WRITE)
    buyer = ctx.load(Buyer, buyer_id, lock=True)
    if ctx.db.scalar(select(func.count()).where(SalesOrder.buyer_id == buyer.id)):
        raise Conflict("buyer_in_use", f"{buyer.name} has orders and cannot be deleted")
    _delete(ctx, buyer, "buyer", buyer.name)


# --- products and SKUs -------------------------------------------------------------------------------

PRODUCT_FIELDS = ["code", "name", "category", "standard_minutes", "list_price_usd", "specification"]


def create_product(ctx: Context, **values: Any) -> Product:
    ctx.require(Perm.CATALOGUE_WRITE)
    if _taken(ctx, Product, values["code"]):
        raise Conflict("duplicate_code", f"A product with code {values['code']} already exists")
    product = Product(factory_id=ctx.factory_id, **values)
    ctx.db.add(product)
    _flush(ctx, "duplicate_code", f"A product with code {values['code']} already exists")
    ctx.audit("product.created", "product", product.id, after=_snapshot(product, PRODUCT_FIELDS))
    return product


def update_product(ctx: Context, product_id: int, **values: Any) -> Product:
    ctx.require(Perm.CATALOGUE_WRITE)
    product = ctx.load(Product, product_id, lock=True)
    if values.get("code") and _taken(ctx, Product, values["code"], exclude=product.id):
        raise Conflict("duplicate_code", f"A product with code {values['code']} already exists")
    _update(ctx, product, "product", values)
    return product


def delete_product(ctx: Context, product_id: int) -> None:
    ctx.require(Perm.CATALOGUE_WRITE)
    product = ctx.load(Product, product_id, lock=True)
    if product.skus:
        raise Conflict("product_in_use", "Delete the product's SKUs first")
    for item in product.bom:
        ctx.db.delete(item)
    _delete(ctx, product, "product", product.name)


SKU_FIELDS = ["code", "color", "size"]


def create_sku(ctx: Context, product_id: int, **values: Any) -> Sku:
    ctx.require(Perm.CATALOGUE_WRITE)
    product = ctx.load(Product, product_id, lock=True)
    if _taken(ctx, Sku, values["code"]):
        raise Conflict("duplicate_code", f"A SKU with code {values['code']} already exists")
    sku = Sku(factory_id=ctx.factory_id, product_id=product.id, **values)
    ctx.db.add(sku)
    _flush(ctx, "duplicate_sku", "That code, or that colour and size for this product, already exists")
    ctx.audit("sku.created", "sku", sku.id, product=product.code, after=_snapshot(sku, SKU_FIELDS))
    return sku


def update_sku(ctx: Context, sku_id: int, **values: Any) -> Sku:
    ctx.require(Perm.CATALOGUE_WRITE)
    sku = ctx.load(Sku, sku_id, lock=True)
    if values.get("code") and _taken(ctx, Sku, values["code"], exclude=sku.id):
        raise Conflict("duplicate_code", f"A SKU with code {values['code']} already exists")
    if (values.get("color") or values.get("size")) and ctx.db.scalar(
        select(func.count()).where(SalesOrderLine.sku_id == sku.id)
    ):
        raise Conflict("sku_in_use", "This SKU is on orders, so its colour and size cannot change")
    _update(ctx, sku, "sku", values)
    return sku


def delete_sku(ctx: Context, sku_id: int) -> None:
    ctx.require(Perm.CATALOGUE_WRITE)
    sku = ctx.load(Sku, sku_id, lock=True)
    if ctx.db.scalar(select(func.count()).where(SalesOrderLine.sku_id == sku.id)):
        raise Conflict("sku_in_use", f"{sku.code} is on orders and cannot be deleted")
    _delete(ctx, sku, "sku", sku.code)


def replace_bom(
    ctx: Context, product_id: int, items: list[tuple[int, Decimal, Decimal]], reason: str
) -> Product:
    """Replace the whole bill of materials. Items are (material id, quantity per piece, wastage rate)."""
    ctx.require(Perm.CATALOGUE_WRITE)
    if not reason.strip():
        raise DomainError("reason_required", "Say why the bill of materials changes")
    product = ctx.load(Product, product_id, lock=True)
    if len({m for m, _, _ in items}) != len(items):
        raise DomainError("duplicate_material", "Each material may appear once; combine the quantities")
    if not items:
        raise DomainError("empty_bom", "A bill of materials needs at least one material")
    busy = ctx.db.scalar(
        select(func.count(func.distinct(SalesOrder.id)))
        .join(SalesOrderLine, SalesOrderLine.order_id == SalesOrder.id)
        .join(Sku, Sku.id == SalesOrderLine.sku_id)
        .where(Sku.product_id == product.id, SalesOrder.status.in_(BOM_LOCKED))
    )
    if busy:
        raise Conflict(
            "bom_in_use",
            f"{busy} order(s) for this product already reserved or issued material from the current bill. "
            "Change it after they are finished, or cancel them",
        )
    materials = {m: ctx.load(Material, m) for m, _, _ in items}
    before = [
        {
            "material": b.material.code,
            "qty_per_unit": str(b.qty_per_unit),
            "wastage_rate": str(b.wastage_rate),
        }
        for b in product.bom
    ]
    for item in list(product.bom):
        ctx.db.delete(item)
    ctx.db.flush()
    for material_id, quantity, wastage in items:
        ctx.db.add(
            BomItem(
                product_id=product.id, material_id=material_id, qty_per_unit=quantity, wastage_rate=wastage
            )
        )
    _flush(ctx, "bom_conflict", "The bill of materials could not be saved")
    ctx.db.refresh(product, ["bom"])
    after = [
        {"material": materials[m].code, "qty_per_unit": str(q), "wastage_rate": str(w)} for m, q, w in items
    ]
    ctx.audit("product.bom_replaced", "product", product.id, reason=reason, before=before, after=after)
    return product


# --- supplier quotations -----------------------------------------------------------------------------

QUOTE_FIELDS = [
    "supplier_id",
    "material_id",
    "unit_price",
    "currency",
    "lead_time_days",
    "min_order_qty",
    "valid_until",
]


def create_quotation(ctx: Context, **values: Any) -> SupplierQuotation:
    ctx.require(Perm.PROCUREMENT_WRITE)
    ctx.load(Supplier, values["supplier_id"])
    ctx.load(Material, values["material_id"])
    _check_currency(ctx, values["currency"])
    quote = SupplierQuotation(factory_id=ctx.factory_id, **values)
    ctx.db.add(quote)
    _flush(ctx, "quotation_conflict", "The quotation could not be saved")
    ctx.audit("quotation.created", "supplier_quotation", quote.id, after=_snapshot(quote, QUOTE_FIELDS))
    return quote


def update_quotation(ctx: Context, quotation_id: int, **values: Any) -> SupplierQuotation:
    ctx.require(Perm.PROCUREMENT_WRITE)
    quote = ctx.load(SupplierQuotation, quotation_id, lock=True)
    if values.get("currency"):
        _check_currency(ctx, values["currency"])
    _update(ctx, quote, "supplier_quotation", values)
    return quote


def delete_quotation(ctx: Context, quotation_id: int) -> None:
    ctx.require(Perm.PROCUREMENT_WRITE)
    _delete(ctx, ctx.load(SupplierQuotation, quotation_id, lock=True), "supplier_quotation", "The quotation")
