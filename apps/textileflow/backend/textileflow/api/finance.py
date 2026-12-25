from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..models import (
    GoodsReceipt,
    Invoice,
    InvoiceLine,
    InvoiceMatch,
    Material,
    Supplier,
    SupplierPO,
    SupplierPOLine,
    User,
)
from ..security import Perm, allowed
from ..services import finance, finance_agent
from .deps import Ctx, Paged, requires

router = APIRouter(prefix="/finance", tags=["finance"], dependencies=[requires(Perm.FINANCE_READ)])


class ReviewIn(BaseModel):
    decision: Literal["ACCEPTED", "DISPUTED"]
    comment: str = Field(max_length=1000)


@router.post("/matching/run")
def run_matching(ctx: Ctx) -> dict:
    counts = finance.run_matching(ctx)
    return {"counts": counts, "summary": finance.summary(ctx)}


@router.get("/matching/summary")
def matching_summary(ctx: Ctx) -> dict:
    return finance.summary(ctx)


@router.get("/matches")
def matches(
    ctx: Ctx,
    page: Paged,
    status: Literal["MATCHED", "DISCREPANCY", ""] = "",
    review: Literal["OPEN", "ACCEPTED", "DISPUTED", ""] = "",
    issue: str = "",
    q: str = "",
) -> dict:
    query = (
        select(InvoiceMatch, Invoice, SupplierPO.po_no, Supplier.name)
        .join(Invoice, Invoice.id == InvoiceMatch.invoice_id)
        .outerjoin(SupplierPO, SupplierPO.id == Invoice.supplier_po_id)
        .outerjoin(Supplier, Supplier.id == SupplierPO.supplier_id)
        .where(InvoiceMatch.factory_id == ctx.factory_id)
        .order_by(InvoiceMatch.amount_at_risk.desc(), Invoice.issue_date.desc(), Invoice.id.desc())
    )
    if status:
        query = query.where(InvoiceMatch.status == status)
    if review == "OPEN":
        query = query.where(InvoiceMatch.status == "DISCREPANCY", InvoiceMatch.review.is_(None))
    elif review:
        query = query.where(InvoiceMatch.review == review)
    if issue:
        query = query.where(InvoiceMatch.issues["items"].contains([{"code": issue}]))
    if q:
        query = query.where(
            Invoice.invoice_no.icontains(q, autoescape=True)
            | SupplierPO.po_no.icontains(q, autoescape=True)
            | Supplier.name.icontains(q, autoescape=True)
        )
    return page.run(
        ctx.db,
        query,
        lambda row, inv, po_no, supplier: {
            "id": row.id,
            "invoice_id": inv.id,
            "invoice_no": inv.invoice_no,
            "supplier": supplier,
            "po_no": po_no,
            "issue_date": inv.issue_date,
            "currency": inv.currency,
            "total": inv.total,
            "status": row.status,
            "issues": [i["code"] for i in row.issues["items"]],
            "amount_at_risk": row.amount_at_risk,
            "review": row.review,
        },
    )


@router.get("/matches/{match_id}")
def match_detail(ctx: Ctx, match_id: int) -> dict:
    row = ctx.load(InvoiceMatch, match_id)
    inv = ctx.db.get_one(Invoice, row.invoice_id)
    po = ctx.db.get(SupplierPO, inv.supplier_po_id) if inv.supplier_po_id else None
    supplier = ctx.db.get(Supplier, po.supplier_id) if po else None
    names = {
        m.id: (m.code, m.name, m.uom)
        for m in ctx.db.scalars(select(Material).where(Material.factory_id == ctx.factory_id))
    }

    def material(material_id: int | None) -> dict:
        code, name, uom = names.get(material_id, (None, None, None)) if material_id else (None, None, None)
        return {"material_id": material_id, "material": code, "name": name, "uom": uom}

    po_lines = (
        list(ctx.db.scalars(select(SupplierPOLine).where(SupplierPOLine.supplier_po_id == po.id)))
        if po
        else []
    )
    receipts = (
        ctx.db.execute(
            select(GoodsReceipt, SupplierPOLine.material_id)
            .join(SupplierPOLine, SupplierPOLine.id == GoodsReceipt.supplier_po_line_id)
            .where(SupplierPOLine.supplier_po_id == po.id)
            .order_by(GoodsReceipt.received_date)
        ).all()
        if po
        else []
    )
    same_number = ctx.db.scalar(
        select(func.count()).where(
            Invoice.factory_id == ctx.factory_id,
            Invoice.kind == "SUPPLIER",
            Invoice.supplier_po_id == inv.supplier_po_id,
            Invoice.invoice_no == inv.invoice_no,
        )
    )
    reviewer = ctx.db.get(User, row.reviewed_by) if row.reviewed_by else None
    return {
        "id": row.id,
        "status": row.status,
        "issues": row.issues["items"],
        "amount_at_risk": row.amount_at_risk,
        "rules_version": row.rules_version,
        "checked_at": row.checked_at,
        "review": row.review,
        "review_comment": row.review_comment,
        "reviewed_by": reviewer.full_name if reviewer else None,
        "reviewed_at": row.reviewed_at,
        "can_review": row.status == "DISCREPANCY"
        and not row.review
        and allowed(ctx.user.role, Perm.FINANCE_WRITE),
        "invoice": {
            "id": inv.id,
            "invoice_no": inv.invoice_no,
            "issue_date": inv.issue_date,
            "due_date": inv.due_date,
            "currency": inv.currency,
            "total": inv.total,
            "copies_with_this_number": same_number,
            "lines": [
                {
                    "description": x.description,
                    "quantity": x.quantity,
                    "unit_price": x.unit_price,
                    "amount": x.amount,
                }
                | material(x.material_id)
                for x in ctx.db.scalars(
                    select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id).order_by(InvoiceLine.id)
                )
            ],
        },
        "purchase_order": {
            "po_no": po.po_no,
            "supplier": supplier.name if supplier else None,
            "order_date": po.order_date,
            "expected_date": po.expected_date,
            "currency": po.currency,
            "lines": [
                {"quantity": x.quantity, "unit_price": x.unit_price} | material(x.material_id)
                for x in po_lines
            ],
        }
        if po
        else None,
        "receipts": [
            {
                "grn_no": g.grn_no,
                "batch_no": g.batch_no,
                "received_date": g.received_date,
                "qty_received": g.qty_received,
                "qty_accepted": g.qty_accepted,
                "qty_rejected": g.qty_rejected,
            }
            | material(material_id)
            for g, material_id in receipts
        ],
    }


@router.post("/matches/{match_id}/review")
def review_match(ctx: Ctx, match_id: int, body: ReviewIn) -> dict:
    row = finance.review(ctx, match_id, body.decision, body.comment)
    return {"id": row.id, "review": row.review}


@router.post("/matches/{match_id}/dispute-draft")
def dispute_draft(ctx: Ctx, match_id: int) -> dict:
    """Ask the finance agent for a reviewer note and supplier letter. Needs FULL_AI; the result waits for approval."""
    return finance_agent.run(ctx, match_id)
