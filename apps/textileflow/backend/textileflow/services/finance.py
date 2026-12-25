"""Running three-way matching over stored supplier invoices, and the finance review of discrepancies.

The rules are in ``matching.py``. This module loads records, stores one result per invoice and keeps a review
honest: if a later run finds different issues, the earlier review no longer applies and is cleared.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from garmentos_contracts.events import InvoiceReconciliationCompleted
from sqlalchemy import select

from ..context import Context
from ..errors import Conflict, DomainError
from ..models import (
    GoodsReceipt,
    Invoice,
    InvoiceLine,
    InvoiceMatch,
    SupplierPO,
    SupplierPOLine,
)
from ..security import Perm
from . import matching as m


def _emit(ctx: Context, invoice: Invoice, po_no: str, outcome: str, row: InvoiceMatch) -> None:
    ctx.emit(
        "invoice.reconciliation.completed",
        InvoiceReconciliationCompleted(
            invoice_no=invoice.invoice_no,
            supplier_po_no=po_no,
            outcome=outcome,  # type: ignore[arg-type]
            issue_codes=[i["code"] for i in row.issues["items"]],
            amount_at_risk=row.amount_at_risk,
            currency=invoice.currency,
            rules_version=row.rules_version,
        ),
        "invoice",
        str(invoice.id),
    )


def run_matching(ctx: Context) -> dict[str, int]:
    """Match every supplier invoice of the factory, oldest first, so a repeated number is caught on its copy."""
    ctx.require(Perm.FINANCE_WRITE)
    f = ctx.factory_id
    pos = {p.id: p for p in ctx.db.scalars(select(SupplierPO).where(SupplierPO.factory_id == f))}
    po_lines: dict[int, list[SupplierPOLine]] = defaultdict(list)
    for line in ctx.db.scalars(select(SupplierPOLine).join(SupplierPO).where(SupplierPO.factory_id == f)):
        po_lines[line.supplier_po_id].append(line)
    line_by_id = {x.id: x for lines in po_lines.values() for x in lines}
    receipts: dict[int, list[m.Receipt]] = defaultdict(list)
    for g in ctx.db.scalars(select(GoodsReceipt).where(GoodsReceipt.factory_id == f)):
        line = line_by_id[g.supplier_po_line_id]
        receipts[line.supplier_po_id].append(m.Receipt(g.grn_no, line.material_id, g.qty_accepted))
    invoices = list(
        ctx.db.scalars(
            select(Invoice)
            .where(Invoice.factory_id == f, Invoice.kind == "SUPPLIER")
            .order_by(Invoice.issue_date, Invoice.id)
        )
    )
    inv_lines: dict[int, list[m.InvoiceLine]] = defaultdict(list)
    for x in ctx.db.scalars(
        select(InvoiceLine).join(Invoice).where(Invoice.factory_id == f, Invoice.kind == "SUPPLIER")
    ):
        inv_lines[x.invoice_id].append(
            m.InvoiceLine(x.description, x.material_id, x.quantity, x.unit_price, x.amount)
        )
    existing = {
        r.invoice_id: r for r in ctx.db.scalars(select(InvoiceMatch).where(InvoiceMatch.factory_id == f))
    }

    seen: dict[int, list[m.SupplierInvoice]] = defaultdict(list)
    counts = {"checked": 0, "matched": 0, "discrepancies": 0, "changed": 0, "reviews_cleared": 0}
    for inv in invoices:
        po = pos.get(inv.supplier_po_id) if inv.supplier_po_id else None
        supplier_id = po.supplier_id if po else -1
        candidate = m.SupplierInvoice(
            inv.id,
            inv.invoice_no,
            supplier_id,
            inv.currency,
            inv.issue_date,
            inv.total,
            tuple(inv_lines[inv.id]),
            po.po_no if po else None,
        )
        order = (
            m.PurchaseOrder(
                po.po_no,
                po.supplier_id,
                po.currency,
                tuple(m.OrderLine(x.material_id, x.quantity, x.unit_price) for x in po_lines[po.id]),
            )
            if po
            else None
        )
        result = m.match(candidate, order, receipts[po.id] if po else [], seen[supplier_id])
        seen[supplier_id].append(candidate)
        issues = {"items": [i.as_dict() for i in result.issues]}
        counts["checked"] += 1
        counts["matched" if result.status == "MATCHED" else "discrepancies"] += 1
        row = existing.get(inv.id)
        if row and row.issues == issues and row.rules_version == m.RULES_VERSION:
            continue
        counts["changed"] += 1
        if row is None:
            row = InvoiceMatch(factory_id=f, invoice_id=inv.id)
            ctx.db.add(row)
        elif row.review:
            counts["reviews_cleared"] += 1
            ctx.audit(
                "invoice_match.review_cleared", "invoice", inv.id, was=row.review, reason="issues changed"
            )
            row.review = row.review_comment = None
            row.reviewed_by = row.reviewed_at = None
        row.status, row.issues, row.amount_at_risk = result.status, issues, result.amount_at_risk
        row.rules_version, row.checked_at = m.RULES_VERSION, datetime.now(UTC)
        if result.status == "MATCHED":
            ctx.db.flush()
            _emit(ctx, inv, po.po_no if po else "", "MATCHED", row)
    ctx.audit("invoice_matching.run", "factory", f, rules_version=m.RULES_VERSION, **counts)
    return counts


def review(ctx: Context, match_id: int, decision: str, comment: str) -> InvoiceMatch:
    """Finance decides what a discrepancy means. Nothing is paid or sent to the supplier from here."""
    ctx.require(Perm.FINANCE_WRITE)
    if decision not in ("ACCEPTED", "DISPUTED"):
        raise DomainError("bad_decision", "Choose ACCEPTED or DISPUTED")
    if len(comment.strip()) < 5:
        raise DomainError("reason_required", "Explain the decision in a few words")
    row = ctx.load(InvoiceMatch, match_id, lock=True)
    if row.status != "DISCREPANCY":
        raise Conflict("nothing_to_review", "This invoice matched; there is nothing to review")
    if row.review:
        raise Conflict(
            "already_reviewed", f"Already {row.review.lower()}. Run matching again if the records changed"
        )
    row.review, row.review_comment = decision, comment.strip()
    row.reviewed_by, row.reviewed_at = ctx.user.id, datetime.now(UTC)
    invoice = ctx.db.get_one(Invoice, row.invoice_id)
    po = ctx.db.get(SupplierPO, invoice.supplier_po_id) if invoice.supplier_po_id else None
    ctx.audit(
        "invoice_match.reviewed",
        "invoice",
        invoice.id,
        decision=decision,
        comment=row.review_comment,
        issues=[i["code"] for i in row.issues["items"]],
        amount_at_risk=str(row.amount_at_risk),
    )
    _emit(ctx, invoice, po.po_no if po else "", decision, row)
    return row


def summary(ctx: Context) -> dict:
    rows = ctx.db.execute(
        select(InvoiceMatch.status, InvoiceMatch.review, InvoiceMatch.amount_at_risk, Invoice.currency)
        .join(Invoice, Invoice.id == InvoiceMatch.invoice_id)
        .where(InvoiceMatch.factory_id == ctx.factory_id)
    ).all()
    at_risk: dict[str, Decimal] = defaultdict(Decimal)
    open_rows = [r for r in rows if r.status == "DISCREPANCY" and not r.review]
    for r in open_rows:  # money in different currencies is never added together
        at_risk[r.currency] += r.amount_at_risk
    return {
        "checked": len(rows),
        "matched": sum(r.status == "MATCHED" for r in rows),
        "discrepancies": sum(r.status == "DISCREPANCY" for r in rows),
        "awaiting_review": len(open_rows),
        "accepted": sum(r.review == "ACCEPTED" for r in rows),
        "disputed": sum(r.review == "DISPUTED" for r in rows),
        "open_amount_at_risk": dict(sorted(at_risk.items())),
        "rules_version": m.RULES_VERSION,
        "price_tolerance": m.PRICE_TOLERANCE,
    }
