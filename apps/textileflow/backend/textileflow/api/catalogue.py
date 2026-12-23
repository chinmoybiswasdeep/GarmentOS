from fastapi import APIRouter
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
    User,
)
from ..security import Perm
from ..services import metrics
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
