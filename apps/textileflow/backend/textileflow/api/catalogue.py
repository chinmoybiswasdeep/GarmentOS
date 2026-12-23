from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import case, func, or_, select

from ..models import (
    AuditLog,
    Buyer,
    GoodsReceipt,
    Material,
    Product,
    SalesOrder,
    Supplier,
    SupplierPO,
    SupplierPOLine,
    SupplierQuotation,
    User,
)
from ..security import Perm
from ..services import catalogue, metrics
from ..services.orders import CLOSED
from .deps import Ctx, Paged, requires

router = APIRouter()


@router.get("/dashboard", tags=["dashboard"])
def dashboard(ctx: Ctx) -> metrics.Dashboard:
    return metrics.dashboard(ctx)


@router.get("/buyers", tags=["catalogue"])
def buyers(ctx: Ctx, page: Paged, q: str = "") -> dict:
    query = (
        select(
            Buyer,
            func.count(SalesOrder.id),
            func.count(SalesOrder.id).filter(SalesOrder.status.not_in(CLOSED)),
        )
        .outerjoin(SalesOrder, SalesOrder.buyer_id == Buyer.id)
        .where(Buyer.factory_id == ctx.factory_id)
        .group_by(Buyer.id)
        .order_by(Buyer.code)
    )
    if q:
        query = query.where(
            or_(Buyer.name.icontains(q, autoescape=True), Buyer.code.icontains(q, autoescape=True))
        )
    return page.run(
        ctx.db,
        query,
        lambda b, total, active: {
            "id": b.id,
            "code": b.code,
            "name": b.name,
            "country": b.country,
            "currency": b.currency,
            "payment_terms_days": b.payment_terms_days,
            "orders": total,
            "open_orders": active,
        },
    )


@router.get("/products", tags=["catalogue"])
def products(ctx: Ctx, page: Paged, q: str = "", category: str = "") -> dict:
    query = select(Product).where(Product.factory_id == ctx.factory_id).order_by(Product.code)
    if q:
        query = query.where(
            or_(Product.name.icontains(q, autoescape=True), Product.code.icontains(q, autoescape=True))
        )
    if category:
        query = query.where(Product.category == category)
    return page.run(
        ctx.db,
        query,
        lambda p: {
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "category": p.category,
            "standard_minutes": p.standard_minutes,
            "list_price_usd": p.list_price_usd,
        },
    )


@router.get("/products/{product_id}", tags=["catalogue"])
def product(ctx: Ctx, product_id: int) -> dict:
    p = ctx.load(Product, product_id)
    return {
        "id": p.id,
        "code": p.code,
        "name": p.name,
        "category": p.category,
        "standard_minutes": p.standard_minutes,
        "list_price_usd": p.list_price_usd,
        "specification": p.specification,
        "skus": [{"id": s.id, "code": s.code, "color": s.color, "size": s.size} for s in p.skus],
        "bom": [
            {
                "material_id": b.material_id,
                "material": b.material.code,
                "name": b.material.name,
                "uom": b.material.uom,
                "qty_per_unit": b.qty_per_unit,
                "wastage_rate": b.wastage_rate,
            }
            for b in p.bom
        ],
    }


@router.get("/suppliers", tags=["procurement"])
def suppliers(ctx: Ctx, page: Paged, q: str = "") -> dict:
    """Performance comes only from recorded receipts. It describes what happened, not who caused it."""
    late = case((GoodsReceipt.received_date > SupplierPO.expected_date, 1.0), else_=0.0)
    query = (
        select(
            Supplier,
            func.count(GoodsReceipt.id),
            100 * (1 - func.avg(late)),
            100 * func.avg(GoodsReceipt.qty_rejected / GoodsReceipt.qty_received),
        )
        .outerjoin(SupplierPO, SupplierPO.supplier_id == Supplier.id)
        .outerjoin(SupplierPOLine, SupplierPOLine.supplier_po_id == SupplierPO.id)
        .outerjoin(GoodsReceipt, GoodsReceipt.supplier_po_line_id == SupplierPOLine.id)
        .where(Supplier.factory_id == ctx.factory_id)
        .group_by(Supplier.id)
        .order_by(Supplier.code)
    )
    if q:
        query = query.where(
            or_(Supplier.name.icontains(q, autoescape=True), Supplier.code.icontains(q, autoescape=True))
        )
    return page.run(
        ctx.db,
        query,
        lambda s, receipts, on_time, rejected: {
            "id": s.id,
            "code": s.code,
            "name": s.name,
            "country": s.country,
            "category": s.category,
            "receipts": receipts,
            "on_time_percent": on_time,
            "rejected_percent": rejected,
        },
    )


@router.get("/materials", tags=["inventory"])
def materials(ctx: Ctx) -> list[dict]:
    rows = ctx.db.scalars(
        select(Material).where(Material.factory_id == ctx.factory_id).order_by(Material.code)
    )
    return [{"id": m.id, "code": m.code, "name": m.name, "uom": m.uom} for m in rows]


@router.get("/audit", tags=["governance"], dependencies=[requires(Perm.AUDIT_READ)])
def audit(ctx: Ctx, page: Paged, entity_type: str = "", entity_id: str = "") -> dict:
    query = (
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.factory_id == ctx.factory_id)
        .order_by(AuditLog.id.desc())
    )
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    return page.run(
        ctx.db,
        query,
        lambda a, who: {
            "id": a.id,
            "at": a.at,
            "who": who,
            "action": a.action,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "detail": a.detail,
            "correlation_id": a.correlation_id,
        },
    )


# --- writes ------------------------------------------------------------------------------------------
# Text is trimmed and must not be blank. Money and quantities are exact decimals; units come from the
# material and are never converted.

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Code = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"
    ),
]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Price = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BuyerIn(Strict):
    code: Code
    name: Text
    country: Text
    currency: Currency
    payment_terms_days: int = Field(ge=0, le=365)
    contact_email: Email | None = None


class BuyerPatch(Strict):
    code: Code | None = None
    name: Text | None = None
    country: Text | None = None
    currency: Currency | None = None
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    contact_email: Email | None = None


class ProductIn(Strict):
    code: Code
    name: Text
    category: Text
    standard_minutes: Decimal = Field(gt=0, le=600, max_digits=8, decimal_places=2)
    list_price_usd: Price
    specification: dict[str, Any] = Field(default_factory=dict)


class ProductPatch(Strict):
    code: Code | None = None
    name: Text | None = None
    category: Text | None = None
    standard_minutes: Decimal | None = Field(default=None, gt=0, le=600, max_digits=8, decimal_places=2)
    list_price_usd: Price | None = None
    specification: dict[str, Any] | None = None


class SkuIn(Strict):
    code: Code
    color: Text
    size: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8)]


class SkuPatch(Strict):
    code: Code | None = None
    color: Text | None = None
    size: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8)] | None = None


class BomLine(Strict):
    material_id: int
    qty_per_unit: Decimal = Field(gt=0, max_digits=12, decimal_places=6)
    wastage_rate: Decimal = Field(ge=0, le=Decimal("0.5"), max_digits=6, decimal_places=4)


class BomIn(Strict):
    items: list[BomLine] = Field(min_length=1, max_length=60)
    reason: Text


class QuotationIn(Strict):
    supplier_id: int
    material_id: int
    unit_price: Price
    currency: Currency
    lead_time_days: int = Field(ge=0, le=365)
    min_order_qty: Decimal = Field(ge=0, max_digits=14, decimal_places=3)
    valid_until: date


class QuotationPatch(Strict):
    unit_price: Price | None = None
    currency: Currency | None = None
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    min_order_qty: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    valid_until: date | None = None


def _set(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(exclude_unset=True)


@router.post("/buyers", tags=["catalogue"], status_code=201)
def create_buyer(ctx: Ctx, body: BuyerIn) -> dict:
    return {"id": catalogue.create_buyer(ctx, **body.model_dump()).id}


@router.patch("/buyers/{buyer_id}", tags=["catalogue"])
def update_buyer(ctx: Ctx, buyer_id: int, body: BuyerPatch) -> dict:
    return {"id": catalogue.update_buyer(ctx, buyer_id, **_set(body)).id}


@router.delete("/buyers/{buyer_id}", tags=["catalogue"], status_code=204)
def delete_buyer(ctx: Ctx, buyer_id: int) -> Response:
    catalogue.delete_buyer(ctx, buyer_id)
    return Response(status_code=204)


@router.post("/products", tags=["catalogue"], status_code=201)
def create_product(ctx: Ctx, body: ProductIn) -> dict:
    return {"id": catalogue.create_product(ctx, **body.model_dump()).id}


@router.patch("/products/{product_id}", tags=["catalogue"])
def update_product(ctx: Ctx, product_id: int, body: ProductPatch) -> dict:
    return {"id": catalogue.update_product(ctx, product_id, **_set(body)).id}


@router.delete("/products/{product_id}", tags=["catalogue"], status_code=204)
def delete_product(ctx: Ctx, product_id: int) -> Response:
    catalogue.delete_product(ctx, product_id)
    return Response(status_code=204)


@router.post("/products/{product_id}/skus", tags=["catalogue"], status_code=201)
def create_sku(ctx: Ctx, product_id: int, body: SkuIn) -> dict:
    return {"id": catalogue.create_sku(ctx, product_id, **body.model_dump()).id}


@router.patch("/skus/{sku_id}", tags=["catalogue"])
def update_sku(ctx: Ctx, sku_id: int, body: SkuPatch) -> dict:
    return {"id": catalogue.update_sku(ctx, sku_id, **_set(body)).id}


@router.delete("/skus/{sku_id}", tags=["catalogue"], status_code=204)
def delete_sku(ctx: Ctx, sku_id: int) -> Response:
    catalogue.delete_sku(ctx, sku_id)
    return Response(status_code=204)


@router.put("/products/{product_id}/bom", tags=["catalogue"])
def replace_bom(ctx: Ctx, product_id: int, body: BomIn) -> dict:
    items = [(x.material_id, x.qty_per_unit, x.wastage_rate) for x in body.items]
    return product(ctx, catalogue.replace_bom(ctx, product_id, items, body.reason).id)


@router.get("/quotations", tags=["procurement"])
def quotations(ctx: Ctx, page: Paged, material_id: int | None = None, supplier_id: int | None = None) -> dict:
    query = (
        select(SupplierQuotation, Supplier.name, Material.code, Material.uom)
        .join(Supplier, Supplier.id == SupplierQuotation.supplier_id)
        .join(Material, Material.id == SupplierQuotation.material_id)
        .where(SupplierQuotation.factory_id == ctx.factory_id)
        .order_by(Material.code, SupplierQuotation.unit_price, SupplierQuotation.id)
    )
    if material_id:
        query = query.where(SupplierQuotation.material_id == material_id)
    if supplier_id:
        query = query.where(SupplierQuotation.supplier_id == supplier_id)
    return page.run(
        ctx.db,
        query,
        lambda x, supplier, material, uom: {
            "id": x.id,
            "supplier_id": x.supplier_id,
            "supplier": supplier,
            "material_id": x.material_id,
            "material": material,
            "uom": uom,
            "unit_price": x.unit_price,
            "currency": x.currency,
            "lead_time_days": x.lead_time_days,
            "min_order_qty": x.min_order_qty,
            "valid_until": x.valid_until,
            "expired": x.valid_until < ctx.today,
        },
    )


@router.post("/quotations", tags=["procurement"], status_code=201)
def create_quotation(ctx: Ctx, body: QuotationIn) -> dict:
    return {"id": catalogue.create_quotation(ctx, **body.model_dump()).id}


@router.patch("/quotations/{quotation_id}", tags=["procurement"])
def update_quotation(ctx: Ctx, quotation_id: int, body: QuotationPatch) -> dict:
    return {"id": catalogue.update_quotation(ctx, quotation_id, **_set(body)).id}


@router.delete("/quotations/{quotation_id}", tags=["procurement"], status_code=204)
def delete_quotation(ctx: Ctx, quotation_id: int) -> Response:
    catalogue.delete_quotation(ctx, quotation_id)
    return Response(status_code=204)
