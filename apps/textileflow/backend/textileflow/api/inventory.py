from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..errors import DomainError
from ..models import (
    ApprovalRequest,
    Disposition,
    FloorObservation,
    InventoryMovement,
    Location,
    Material,
    QuarantineDisposition,
    Sku,
    StockCount,
    Supplier,
    User,
)
from ..security import Perm
from ..services import metrics, quarantine, stock, stock_approvals
from .deps import Ctx, Paged, requires

router = APIRouter(prefix="/inventory", tags=["inventory"])
Amount = Annotated[Decimal, Field(max_digits=16, decimal_places=4)]


class CountIn(BaseModel):
    material_id: int
    location: Location
    counted_qty: Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]


class AdjustIn(BaseModel):
    material_id: int
    location: Location
    quantity: Amount
    reason: str = Field(min_length=5, max_length=1000)


class TransferIn(BaseModel):
    material_id: int
    source: Location
    target: Location
    quantity: Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)]
    reason: str = Field(min_length=5, max_length=1000)
    request_id: UUID  # made by the client, so a retried request cannot move stock twice


class DispositionIn(BaseModel):
    material_id: int
    action: Disposition
    quantity: Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)]
    reason: str = Field(min_length=5, max_length=1000)
    supplier_id: int | None = None
    evidence: str | None = Field(default=None, max_length=200)


@router.get("/materials")
def material_balances(ctx: Ctx) -> list[dict]:
    totals: dict[int | None, dict[str, Decimal]] = {}
    for material_id, location, quantity in ctx.db.execute(
        select(
            InventoryMovement.material_id, InventoryMovement.location, func.sum(InventoryMovement.quantity)
        )
        .where(InventoryMovement.factory_id == ctx.factory_id, InventoryMovement.material_id.is_not(None))
        .group_by(InventoryMovement.material_id, InventoryMovement.location)
    ):
        totals.setdefault(material_id, {})[location] = quantity
    zero = Decimal(0)
    return [
        {
            "id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "uom": r["uom"],
            "raw": r["on_hand"],
            "reserved": r["reserved"],
            "available": r["on_hand"] - r["reserved"],
            "wip": totals.get(r["id"], {}).get("WIP", zero),
            "quarantine": totals.get(r["id"], {}).get("QUARANTINE", zero),
            "incoming": r["incoming"],
            "demand": r["demand"],
            "safety_stock": r["safety_stock"],
            "shortage": r["shortage"],
        }
        for r in metrics.shortages(ctx)
    ]


@router.get("/finished")
def finished_goods(ctx: Ctx, page: Paged, q: str = "") -> dict:
    total = func.sum(InventoryMovement.quantity)
    query = (
        select(Sku, total)
        .join(InventoryMovement, InventoryMovement.sku_id == Sku.id)
        .where(
            InventoryMovement.factory_id == ctx.factory_id, InventoryMovement.location == Location.FINISHED
        )
        .group_by(Sku.id)
        .having(total != 0)
        .order_by(Sku.code)
    )
    if q:
        query = query.where(Sku.code.icontains(q, autoescape=True))
    return page.run(
        ctx.db,
        query,
        lambda s, qty: {"id": s.id, "code": s.code, "color": s.color, "size": s.size, "quantity": qty},
    )


@router.get("/movements")
def movements(
    ctx: Ctx, page: Paged, material_id: int | None = None, location: Location | None = None
) -> dict:
    query = (
        select(InventoryMovement, func.coalesce(Material.code, Sku.code), User.full_name)
        .outerjoin(Material, Material.id == InventoryMovement.material_id)
        .outerjoin(Sku, Sku.id == InventoryMovement.sku_id)
        .outerjoin(User, User.id == InventoryMovement.created_by)
        .where(InventoryMovement.factory_id == ctx.factory_id)
        .order_by(InventoryMovement.id.desc())
    )
    if material_id:
        query = query.where(InventoryMovement.material_id == material_id)
    if location:
        query = query.where(InventoryMovement.location == location)
    return page.run(
        ctx.db,
        query,
        lambda m, code, who: {
            "id": m.id,
            "at": m.occurred_at,
            "item": code,
            "location": m.location,
            "type": m.movement_type,
            "quantity": m.quantity,
            "uom": m.uom,
            "batch_no": m.batch_no,
            "ref_type": m.ref_type,
            "ref_id": m.ref_id,
            "reason": m.reason,
            "source_system": m.source_system,
            "who": who,
        },
    )


@router.get("/counts")
def counts(ctx: Ctx, page: Paged, only_differences: bool = True) -> dict:
    """Compare each count with the ledger as it stood at the moment of counting."""
    book = (
        select(func.coalesce(func.sum(InventoryMovement.quantity), 0))
        .where(
            InventoryMovement.factory_id == StockCount.factory_id,
            InventoryMovement.material_id == StockCount.material_id,
            InventoryMovement.location == StockCount.location,
            InventoryMovement.occurred_at < StockCount.counted_at,
        )
        .correlate(StockCount)
        .scalar_subquery()
    )
    base = select(StockCount.id, book.label("book")).where(StockCount.factory_id == ctx.factory_id).subquery()
    query = (
        select(StockCount, Material, base.c.book)
        .join(base, base.c.id == StockCount.id)
        .join(Material, Material.id == StockCount.material_id)
        .order_by(StockCount.id.desc())
    )
    if only_differences:
        query = query.where(StockCount.counted_qty != base.c.book)
    return page.run(
        ctx.db,
        query,
        lambda c, m, ledger: {
            "id": c.id,
            "at": c.counted_at,
            "material_id": m.id,
            "material": m.code,
            "name": m.name,
            "uom": m.uom,
            "location": c.location,
            "counted": c.counted_qty,
            "ledger": ledger,
            "difference": c.counted_qty - ledger,
        },
    )


@router.post("/counts", status_code=201, dependencies=[requires(Perm.STOCK_WRITE)])
def record_count(ctx: Ctx, body: CountIn) -> dict:
    count, difference = stock.record_count(
        ctx, ctx.load(Material, body.material_id), body.location, body.counted_qty
    )
    return {"id": count.id, "difference": difference}


@router.post("/adjustments", status_code=201, dependencies=[requires(Perm.STOCK_WRITE)])
def request_adjustment(ctx: Ctx, body: AdjustIn) -> dict:
    material = ctx.load(Material, body.material_id)
    row = stock.propose_adjustment(ctx, material, body.location, body.quantity, body.reason)
    stock_approvals.request(ctx, row, material.code)
    return {"id": row.id}


@router.post("/transfers", status_code=201, dependencies=[requires(Perm.STOCK_WRITE)])
def transfer(ctx: Ctx, body: TransferIn) -> dict:
    material = ctx.load(Material, body.material_id)
    if (body.source, body.target) == (Location.QUARANTINE, Location.RAW):
        raise DomainError(
            "use_disposition",
            "Material leaves quarantine only through a disposition that someone with quality rights approves",
        )
    if (body.source, body.target) != (Location.RAW, Location.QUARANTINE):
        raise DomainError(
            "bad_locations", "Material moves by hand only from RAW into QUARANTINE; orders move the rest"
        )
    stock.transfer(
        ctx,
        material,
        body.source,
        body.target,
        body.quantity,
        key=f"transfer:{body.request_id}",
        ref_type="transfer",
        ref_id=None,
        unit_cost=material.standard_cost_usd,
        reason=body.reason,
    )
    ctx.audit(
        "stock.transferred",
        "material",
        material.id,
        source=body.source,
        target=body.target,
        quantity=str(body.quantity),
        reason=body.reason,
    )
    return {"ok": True}


@router.post(
    "/quarantine/dispositions",
    status_code=201,
    dependencies=[requires(Perm.STOCK_WRITE, Perm.QUARANTINE_DECIDE)],
)
def request_disposition(ctx: Ctx, body: DispositionIn) -> dict:
    """Ask for quarantined material to be released, returned or written off. Nothing moves until approved."""
    row = quarantine.propose(
        ctx,
        ctx.load(Material, body.material_id),
        body.action,
        body.quantity,
        body.reason,
        supplier_id=body.supplier_id,
        evidence=body.evidence,
    )
    return {"id": row.id, "version": row.version}


@router.get("/quarantine/dispositions")
def dispositions(ctx: Ctx, page: Paged) -> dict:
    approval = (
        select(ApprovalRequest.status)
        .where(
            ApprovalRequest.entity_type == quarantine.ENTITY,
            ApprovalRequest.entity_id == QuarantineDisposition.id,
        )
        .order_by(ApprovalRequest.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    query = (
        select(QuarantineDisposition, Material.code, Material.uom, Supplier.name, User.full_name, approval)
        .join(Material, Material.id == QuarantineDisposition.material_id)
        .join(User, User.id == QuarantineDisposition.requested_by)
        .outerjoin(Supplier, Supplier.id == QuarantineDisposition.supplier_id)
        .where(QuarantineDisposition.factory_id == ctx.factory_id)
        .order_by(QuarantineDisposition.id.desc())
    )
    return page.run(
        ctx.db,
        query,
        lambda d, code, uom, supplier, who, status: {
            "id": d.id,
            "material": code,
            "uom": uom,
            "action": d.action,
            "quantity": d.quantity,
            "supplier": supplier,
            "reason": d.reason,
            "evidence": d.evidence,
            "requested_by": who,
            "requested_at": d.requested_at,
            "posted": d.posted,
            "approval_status": status,
        },
    )


FloorDecision = Literal["POSTED", "NO_EFFECT", "REJECTED"]


@router.get("/floor-observations")
def floor_observations(ctx: Ctx, page: Paged, decision: FloorDecision | None = None, q: str = "") -> dict:
    """What TextileFlow decided on each movement FactoryTrack observed; a rejection needs a person."""
    query = (
        select(FloorObservation)
        .where(FloorObservation.factory_id == ctx.factory_id)
        .order_by(FloorObservation.id.desc())
    )
    if decision:
        query = query.where(FloorObservation.decision == decision)
    if q:
        query = query.where(FloorObservation.batch_code.ilike(f"%{q}%"))
    return page.run(
        ctx.db,
        query,
        lambda o: {
            "id": o.id,
            "event_type": o.event_type,
            "batch_code": o.batch_code,
            "material_ref": o.material_ref,
            "order_ref": o.order_ref,
            "from_station": o.from_station,
            "to_station": o.to_station,
            "observed_at": o.observed_at,
            "decision": o.decision,
            "reason": o.reason,
            "ledger_ref": o.ledger_ref,
            "ledger_movement_id": o.ledger_movement_id,
            "decided_at": o.decided_at,
        },
    )
