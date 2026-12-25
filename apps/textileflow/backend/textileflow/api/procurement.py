"""Shortages, supplier ranking, requisitions and receipts. Nothing here sends anything to a supplier."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..errors import NotFound
from ..models import (
    ApprovalRequest,
    GoodsReceipt,
    Material,
    PurchaseRequisition,
    Supplier,
    SupplierPO,
    SupplierPOLine,
    User,
)
from ..security import Perm
from ..services import metrics, procurement
from .deps import Ctx, Paged, requires

router = APIRouter(prefix="/procurement", tags=["procurement"])
Quantity = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)]
Weight = Annotated[Decimal, Field(ge=0, le=100, max_digits=8, decimal_places=4)]


class Weights(BaseModel):
    price: Weight = Decimal("0.4")
    lead_time: Weight = Decimal("0.2")
    quality: Weight = Decimal("0.2")
    reliability: Weight = Decimal("0.2")


class RankIn(BaseModel):
    material_id: int
    quantity: Quantity
    needed_by: date
    weights: Weights = Weights()


class RequisitionIn(RankIn):
    quotation_id: int
    reason: str = Field(min_length=5, max_length=1000)


class ReceiptIn(BaseModel):
    supplier_po_line_id: int
    quantity: Quantity
    batch_no: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9._/-]+$")


class InspectionIn(BaseModel):
    accepted: Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
    rejected: Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=4)]
    note: str = Field(min_length=5, max_length=1000)


@router.get("/shortages")
def shortages(ctx: Ctx) -> list[dict]:
    """Materials whose open demand and safety stock exceed free stock plus what is on order."""
    return [r for r in metrics.shortages(ctx) if r["shortage"] > 0]


@router.post("/rankings")
def rankings(ctx: Ctx, body: RankIn) -> dict[str, Any]:
    """Rank the suppliers' quotations for a need. Reading only: nothing is stored."""
    return procurement.rank(
        ctx, ctx.load(Material, body.material_id), body.quantity, body.needed_by, body.weights.model_dump()
    )


@router.post("/requisitions", status_code=201, dependencies=[requires(Perm.PROCUREMENT_WRITE)])
def create_requisition(ctx: Ctx, body: RequisitionIn) -> dict:
    row = procurement.propose(
        ctx,
        ctx.load(Material, body.material_id),
        body.quantity,
        body.needed_by,
        body.quotation_id,
        body.reason,
        body.weights.model_dump(),
    )
    return {"id": row.id, "req_no": row.req_no, "version": row.version}


def _requisition(ctx: Ctx, r: PurchaseRequisition) -> dict:
    material = ctx.db.get_one(Material, r.material_id)
    supplier = ctx.db.get_one(Supplier, r.supplier_id)
    po = ctx.db.scalar(select(SupplierPO).where(SupplierPO.requisition_id == r.id))
    approval = ctx.db.scalar(
        select(ApprovalRequest)
        .where(ApprovalRequest.entity_type == procurement.ENTITY, ApprovalRequest.entity_id == r.id)
        .order_by(ApprovalRequest.id.desc())
    )
    return {
        "id": r.id,
        "req_no": r.req_no,
        "material": {"id": material.id, "code": material.code, "name": material.name, "uom": material.uom},
        "quantity": r.quantity,
        "needed_by": r.needed_by,
        "supplier": {"id": supplier.id, "code": supplier.code, "name": supplier.name},
        "unit_price": r.unit_price,
        "currency": r.currency,
        "weights": r.weights,
        "ranking": r.ranking,
        "reason": r.reason,
        "status": r.status,
        "version": r.version,
        "requested_by": ctx.db.get_one(User, r.requested_by).full_name,
        "requested_at": r.requested_at,
        "approval_id": approval.id if approval else None,
        "approval_status": approval.status if approval else None,
        "supplier_po_no": po.po_no if po else None,
        "sent_to_supplier": False,  # GarmentOS never sends orders; see the module docstring
    }


@router.get("/requisitions")
def requisitions(ctx: Ctx, page: Paged) -> dict:
    query = (
        select(PurchaseRequisition)
        .where(PurchaseRequisition.factory_id == ctx.factory_id)
        .order_by(PurchaseRequisition.id.desc())
    )
    return page.run(ctx.db, query, lambda r: _requisition(ctx, r))


@router.get("/requisitions/{requisition_id}")
def requisition(ctx: Ctx, requisition_id: int) -> dict:
    return _requisition(ctx, ctx.load(PurchaseRequisition, requisition_id))


@router.get("/open-lines")
def open_lines(ctx: Ctx, material_id: int | None = None) -> list[dict]:
    """Lines of open supplier orders, with what has been received so far, for the receipt form."""
    received = (
        select(func.coalesce(func.sum(GoodsReceipt.qty_received), 0))
        .where(GoodsReceipt.supplier_po_line_id == SupplierPOLine.id)
        .scalar_subquery()
    )
    query = (
        select(SupplierPOLine, SupplierPO, Supplier, Material, received)
        .join(SupplierPO, SupplierPO.id == SupplierPOLine.supplier_po_id)
        .join(Supplier, Supplier.id == SupplierPO.supplier_id)
        .join(Material, Material.id == SupplierPOLine.material_id)
        .where(SupplierPO.factory_id == ctx.factory_id, SupplierPO.status == "OPEN")
        .order_by(SupplierPO.expected_date, SupplierPOLine.id)
        .limit(200)
    )
    if material_id is not None:
        query = query.where(SupplierPOLine.material_id == material_id)
    out = []
    for line, po, supplier, material, got in ctx.db.execute(query):
        out.append(
            {
                "line_id": line.id,
                "po_no": po.po_no,
                "supplier": supplier.name,
                "material": material.code,
                "uom": material.uom,
                "ordered": line.quantity,
                "received": got,
                "expected_date": po.expected_date,
                "from_requisition": po.requisition_id is not None,
            }
        )
    return out


@router.post("/receipts", status_code=201, dependencies=[requires(Perm.STOCK_WRITE)])
def create_receipt(ctx: Ctx, body: ReceiptIn) -> dict:
    line = ctx.db.get(SupplierPOLine, body.supplier_po_line_id)
    if line is None:  # the line's order is checked against the factory in procurement.receive
        raise NotFound(f"Supplier order line {body.supplier_po_line_id}")
    receipt = procurement.receive(ctx, line, body.quantity, body.batch_no)
    return {"id": receipt.id, "grn_no": receipt.grn_no}


@router.get("/receipts")
def receipts(ctx: Ctx, page: Paged, pending: Annotated[bool, Query()] = False) -> dict:
    query = (
        select(GoodsReceipt, SupplierPO.po_no, Material.code, Material.uom, Supplier.name)
        .join(SupplierPOLine, SupplierPOLine.id == GoodsReceipt.supplier_po_line_id)
        .join(SupplierPO, SupplierPO.id == SupplierPOLine.supplier_po_id)
        .join(Material, Material.id == SupplierPOLine.material_id)
        .join(Supplier, Supplier.id == SupplierPO.supplier_id)
        .where(GoodsReceipt.factory_id == ctx.factory_id)
        .order_by(GoodsReceipt.id.desc())
    )
    if pending:
        query = query.where(GoodsReceipt.inspection_status == "PENDING")
    return page.run(
        ctx.db,
        query,
        lambda g, po_no, code, uom, supplier: {
            "id": g.id,
            "grn_no": g.grn_no,
            "po_no": po_no,
            "supplier": supplier,
            "material": code,
            "uom": uom,
            "batch_no": g.batch_no,
            "received_date": g.received_date,
            "received": g.qty_received,
            "accepted": g.qty_accepted,
            "rejected": g.qty_rejected,
            "inspection_status": g.inspection_status,
            "inspection_note": g.inspection_note,
            "received_by": g.received_by,
        },
    )


@router.post("/receipts/{receipt_id}/inspection")
def inspect_receipt(ctx: Ctx, receipt_id: int, body: InspectionIn) -> dict:
    receipt = procurement.record_inspection(
        ctx, ctx.load(GoodsReceipt, receipt_id, lock=True), body.accepted, body.rejected, body.note
    )
    return {"id": receipt.id, "inspection_status": receipt.inspection_status}


@router.get("/supplier-performance")
def supplier_performance(ctx: Ctx) -> list[dict]:
    """Acceptance and on-time rates per supplier, from inspected receipts only."""
    history = procurement.supplier_history(ctx)
    suppliers = {
        s.id: s for s in ctx.db.scalars(select(Supplier).where(Supplier.factory_id == ctx.factory_id))
    }
    return sorted(
        (
            {
                "supplier_id": sid,
                "code": suppliers[sid].code,
                "name": suppliers[sid].name,
                "receipts": h.receipts,
                "acceptance": h.acceptance,
                "on_time": h.on_time,
            }
            for sid, h in history.items()
            if sid in suppliers
        ),
        key=lambda x: x["code"],
    )
