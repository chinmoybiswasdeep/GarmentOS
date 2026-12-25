"""Procurement: rank suppliers for a shortage, propose a requisition, receive and inspect what arrives.

Ranking is arithmetic on stored records, shown in full so a manager can see why one supplier came first:
each criterion is scored 0 to 1 against the best eligible offer, and the total is the weighted mean.
Nothing here contacts a supplier. An approved requisition becomes an internal supplier order that a
person sends; receipts go into quarantine until someone other than the receiver records the inspection.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from garmentos_contracts.events import ProcurementApproved, ProcurementRequested
from sqlalchemy import case, func, select

from ..context import Context
from ..errors import Conflict, DomainError, Forbidden
from ..models import (
    FxRate,
    GoodsReceipt,
    Location,
    Material,
    MovementType,
    PurchaseRequisition,
    Supplier,
    SupplierPO,
    SupplierPOLine,
    SupplierQuotation,
)
from ..security import Perm
from . import approvals, stock

ENTITY = "purchase_requisition"
CRITERIA = ("price", "lead_time", "quality", "reliability")
DEFAULT_WEIGHTS = {
    "price": Decimal("0.4"),
    "lead_time": Decimal("0.2"),
    "quality": Decimal("0.2"),
    "reliability": Decimal("0.2"),
}
# A supplier without receipts gets this score for quality and reliability, and the option says so.
NO_HISTORY = Decimal("0.5")
FOUR = Decimal("0.0001")


@dataclass(frozen=True)
class History:
    receipts: int
    acceptance: Decimal | None  # accepted / received over inspected receipts
    on_time: Decimal | None  # receipts on or before the order's expected date


def supplier_history(ctx: Context, supplier_ids: list[int] | None = None) -> dict[int, History]:
    received = func.sum(GoodsReceipt.qty_received)
    accepted = func.sum(GoodsReceipt.qty_accepted)
    on_time = func.sum(case((GoodsReceipt.received_date <= SupplierPO.expected_date, 1), else_=0))
    query = (
        select(SupplierPO.supplier_id, func.count(GoodsReceipt.id), received, accepted, on_time)
        .join(SupplierPOLine, SupplierPOLine.id == GoodsReceipt.supplier_po_line_id)
        .join(SupplierPO, SupplierPO.id == SupplierPOLine.supplier_po_id)
        .where(GoodsReceipt.factory_id == ctx.factory_id, GoodsReceipt.inspection_status == "DONE")
        .group_by(SupplierPO.supplier_id)
    )
    if supplier_ids is not None:
        query = query.where(SupplierPO.supplier_id.in_(supplier_ids or [0]))
    return {
        sid: History(
            receipts=n,
            acceptance=(acc / rec).quantize(FOUR) if rec else None,
            on_time=(Decimal(ok) / n).quantize(FOUR) if n else None,
        )
        for sid, n, rec, acc, ok in ctx.db.execute(query)
    }


def _weights(given: dict[str, Any] | None) -> dict[str, Decimal]:
    weights = {k: Decimal(str(v)) for k, v in (given or DEFAULT_WEIGHTS).items()}
    if set(weights) != set(CRITERIA):
        raise DomainError("bad_weights", f"Give a weight for each of: {', '.join(CRITERIA)}")
    if any(w < 0 for w in weights.values()) or sum(weights.values()) <= 0:
        raise DomainError("bad_weights", "Weights must be zero or more, and not all zero")
    total = sum(weights.values())
    return {k: (v / total).quantize(FOUR) for k, v in weights.items()}


def rank(
    ctx: Context,
    material: Material,
    quantity: Decimal,
    needed_by: date,
    weights: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Every quotation for the material, eligible ones ranked, ineligible ones listed with the reason."""
    if quantity <= 0:
        raise DomainError("bad_quantity", "Quantity must be greater than zero")
    w = _weights(weights)
    today = ctx.today
    rates = {r.currency: r.usd_per_unit for r in ctx.db.scalars(select(FxRate))}
    quotes = ctx.db.execute(
        select(SupplierQuotation, Supplier)
        .join(Supplier, Supplier.id == SupplierQuotation.supplier_id)
        .where(SupplierQuotation.factory_id == ctx.factory_id, SupplierQuotation.material_id == material.id)
        .order_by(SupplierQuotation.id)
    ).all()
    history = supplier_history(ctx, [s.id for _, s in quotes])
    eligible: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for q, s in quotes:
        base: dict[str, Any] = {"quotation_id": q.id, "supplier_id": s.id, "supplier": f"{s.code} {s.name}"}
        if q.valid_until < today:
            excluded.append(base | {"reason": f"Quotation expired on {q.valid_until.isoformat()}"})
            continue
        if q.currency not in rates:
            excluded.append(base | {"reason": f"No exchange rate for {q.currency}"})
            continue
        order_qty = max(quantity, q.min_order_qty)
        unit_usd = (q.unit_price * rates[q.currency]).quantize(FOUR)
        arrives = today + timedelta(days=q.lead_time_days)
        h = history.get(s.id, History(0, None, None))
        notes = []
        if order_qty > quantity:
            notes.append(
                f"Minimum order {q.min_order_qty:f} {material.uom}: {order_qty - quantity:f} more than needed"
            )
        if arrives > needed_by:
            notes.append(f"Arrives {arrives.isoformat()}, after {needed_by.isoformat()}")
        if h.receipts == 0:
            notes.append(f"No inspected receipts yet: quality and reliability scored {NO_HISTORY}")
        eligible.append(
            base
            | {
                "unit_price": q.unit_price,
                "currency": q.currency,
                "unit_price_usd": unit_usd,
                "lead_time_days": q.lead_time_days,
                "arrives": arrives,
                "late": arrives > needed_by,
                "min_order_qty": q.min_order_qty,
                "order_qty": order_qty,
                "total_usd": (order_qty * unit_usd).quantize(Decimal("0.01")),
                "receipts": h.receipts,
                "acceptance": h.acceptance,
                "on_time": h.on_time,
                "notes": notes,
            }
        )
    if eligible:
        # Price is compared on the cost of what must actually be bought, so a large minimum order counts.
        best_cost = min(o["total_usd"] for o in eligible) or Decimal("0.01")
        best_lead = min(o["lead_time_days"] for o in eligible) or 1
        for o in eligible:
            scores = {
                "price": (best_cost / o["total_usd"]).quantize(FOUR) if o["total_usd"] else Decimal(1),
                "lead_time": (Decimal(best_lead) / max(o["lead_time_days"], 1)).quantize(FOUR),
                "quality": o["acceptance"] if o["acceptance"] is not None else NO_HISTORY,
                "reliability": o["on_time"] if o["on_time"] is not None else NO_HISTORY,
            }
            o["scores"] = scores
            o["total_score"] = sum((w[k] * scores[k] for k in CRITERIA), Decimal(0)).quantize(FOUR)
        eligible.sort(key=lambda o: (-o["total_score"], o["total_usd"], o["quotation_id"]))
        for i, o in enumerate(eligible, 1):
            o["rank"] = i
    return {
        "material": {"id": material.id, "code": material.code, "name": material.name, "uom": material.uom},
        "quantity": quantity,
        "needed_by": needed_by,
        "as_of": today,
        "weights": w,
        "method": (
            "Each criterion is scored 0 to 1 against the best eligible offer: price = lowest total cost / "
            "this total cost (minimum order included, converted to USD at the stored rates); lead time = "
            "shortest lead time / this lead time; quality = accepted / received over inspected receipts; "
            "reliability = share of receipts on or before the expected date. Total = weighted mean."
        ),
        "options": eligible,
        "excluded": excluded,
    }


def _json(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json(v) for v in value]
    if isinstance(value, Decimal | date):
        return str(value)
    return value


def propose(
    ctx: Context,
    material: Material,
    quantity: Decimal,
    needed_by: date,
    quotation_id: int,
    reason: str,
    weights: dict[str, Any] | None = None,
) -> PurchaseRequisition:
    """Store a requisition for one ranked option, with the whole ranking, and ask for approval."""
    ranking = rank(ctx, material, quantity, needed_by, weights)
    chosen = next((o for o in ranking["options"] if o["quotation_id"] == quotation_id), None)
    if chosen is None:
        raise DomainError("not_eligible", "That quotation is not an eligible option for this material")
    if chosen["rank"] != 1 and len(reason.strip()) < 15:
        raise DomainError(
            "reason_required",
            "Say why you chose an option other than the first ranked (15 characters or more)",
        )
    count = ctx.db.scalar(select(func.count()).where(PurchaseRequisition.factory_id == ctx.factory_id)) or 0
    row = PurchaseRequisition(
        factory_id=ctx.factory_id,
        req_no=f"PR-{count + 1:05d}",
        material_id=material.id,
        quantity=chosen["order_qty"],
        needed_by=needed_by,
        supplier_id=chosen["supplier_id"],
        quotation_id=quotation_id,
        unit_price=chosen["unit_price"],
        currency=chosen["currency"],
        weights=_json(ranking["weights"]),
        ranking=_json(ranking["options"]),
        reason=reason,
        requested_by=ctx.user.id,
        requested_at=datetime.now(UTC),
        correlation_id=ctx.correlation_id,
    )
    ctx.db.add(row)
    ctx.db.flush()
    supplier = ctx.db.get_one(Supplier, row.supplier_id)
    ctx.audit(
        "procurement.requested",
        ENTITY,
        row.id,
        req_no=row.req_no,
        quotation=quotation_id,
        rank=chosen["rank"],
    )
    ctx.emit(
        "procurement.requested",
        ProcurementRequested(
            requisition_no=row.req_no,
            material_code=material.code,
            quantity=row.quantity,
            uom=material.uom,
            supplier_code=supplier.code,
            unit_price=row.unit_price,
            currency=row.currency,
            needed_by=needed_by,
        ),
        "purchase_requisition",
        row.req_no,
    )
    approvals.request(
        ctx,
        ENTITY,
        row.id,
        row.version,
        f"Buy {row.quantity:f} {material.uom} of {material.code} from {supplier.name} at "
        f"{row.currency} {row.unit_price:f} ({row.req_no}, ranked {chosen['rank']} of {len(ranking['options'])})",
    )
    return row


def _approved(ctx: Context, row: Any, comment: str) -> None:
    material = ctx.db.get_one(Material, row.material_id)
    quote = ctx.db.get_one(SupplierQuotation, row.quotation_id)
    count = ctx.db.scalar(select(func.count()).where(SupplierPO.factory_id == ctx.factory_id)) or 0
    po = SupplierPO(
        factory_id=ctx.factory_id,
        po_no=f"SPO-R{count + 1:05d}",
        supplier_id=row.supplier_id,
        status="OPEN",
        currency=row.currency,
        order_date=ctx.today,
        expected_date=ctx.today + timedelta(days=quote.lead_time_days),
        requisition_id=row.id,
    )
    ctx.db.add(po)
    ctx.db.flush()
    ctx.db.add(
        SupplierPOLine(
            supplier_po_id=po.id,
            material_id=row.material_id,
            quantity=row.quantity,
            unit_price=row.unit_price,
        )
    )
    row.status = "APPROVED"
    ctx.audit("procurement.approved", ENTITY, row.id, supplier_po=po.po_no, comment=comment)
    ctx.emit(
        "procurement.approved",
        ProcurementApproved(
            requisition_no=row.req_no,
            supplier_po_no=po.po_no,
            material_code=material.code,
            quantity=row.quantity,
            uom=material.uom,
            approved_by=ctx.user.full_name,
        ),
        "purchase_requisition",
        row.req_no,
    )


def _declined(ctx: Context, row: Any, comment: str) -> None:
    row.status = "REJECTED"
    ctx.audit("procurement.declined", ENTITY, row.id, comment=comment)


approvals.HANDLERS[ENTITY] = approvals.Handler(
    PurchaseRequisition, Perm.PROCUREMENT_APPROVE, _approved, _declined
)


def receive(
    ctx: Context, line: SupplierPOLine, quantity: Decimal, batch_no: str, received: date | None = None
) -> GoodsReceipt:
    """Book material that arrived. It goes into quarantine until someone records the inspection."""
    if quantity <= 0:
        raise DomainError("bad_quantity", "Quantity must be greater than zero")
    po = ctx.load(SupplierPO, line.supplier_po_id, lock=True)
    if po.status != "OPEN":
        raise Conflict("po_closed", f"Supplier order {po.po_no} is {po.status}")
    already = ctx.db.scalar(
        select(func.coalesce(func.sum(GoodsReceipt.qty_received), 0)).where(
            GoodsReceipt.supplier_po_line_id == line.id
        )
    )
    # Over-delivery is booked: the material is physically here. Invoice matching flags it later.
    material = ctx.db.get_one(Material, line.material_id)
    count = ctx.db.scalar(select(func.count()).where(GoodsReceipt.factory_id == ctx.factory_id)) or 0
    receipt = GoodsReceipt(
        factory_id=ctx.factory_id,
        grn_no=f"GRN-L{count + 1:06d}",
        supplier_po_line_id=line.id,
        batch_no=batch_no,
        received_date=received or ctx.today,
        qty_received=quantity,
        qty_accepted=Decimal(0),
        qty_rejected=Decimal(0),
        inspection_status="PENDING",
        received_by=ctx.user.id,
    )
    ctx.db.add(receipt)
    ctx.db.flush()
    stock.post(
        ctx,
        material,
        Location.QUARANTINE,
        MovementType.RECEIPT,
        quantity,
        key=f"receipt:{receipt.id}",
        ref_type="goods_receipt",
        ref_id=receipt.id,
        unit_cost=line.unit_price,
        reason="Received; waiting for inspection",
        batch_no=batch_no,
    )
    ctx.audit(
        "procurement.received",
        "goods_receipt",
        receipt.id,
        grn=receipt.grn_no,
        po=po.po_no,
        quantity=str(quantity),
        received_before=str(already),
    )
    return receipt


def record_inspection(
    ctx: Context, receipt: GoodsReceipt, accepted: Decimal, rejected: Decimal, note: str
) -> GoodsReceipt:
    """A person with quality rights, not the receiver, splits the receipt into accepted and rejected.

    Accepted material moves to the raw store and becomes available; rejected material stays in quarantine
    for a return or write-off (services/quarantine.py)."""
    ctx.require(Perm.QUARANTINE_DECIDE)
    if receipt.inspection_status != "PENDING":
        raise Conflict("already_inspected", f"{receipt.grn_no} was already inspected")
    if receipt.received_by == ctx.user.id:
        raise Forbidden("same_person", "The person who received the material cannot also accept it")
    if accepted < 0 or rejected < 0 or accepted + rejected != receipt.qty_received:
        raise DomainError(
            "bad_split", f"Accepted and rejected must add up to the {receipt.qty_received:f} received"
        )
    line = ctx.db.get_one(SupplierPOLine, receipt.supplier_po_line_id)
    material = ctx.db.get_one(Material, line.material_id)
    receipt.qty_accepted, receipt.qty_rejected = accepted, rejected
    receipt.inspection_status = "DONE"
    receipt.inspected_by, receipt.inspected_at, receipt.inspection_note = ctx.user.id, datetime.now(UTC), note
    if accepted:
        stock.transfer(
            ctx,
            material,
            Location.QUARANTINE,
            Location.RAW,
            accepted,
            key=f"receipt-accepted:{receipt.id}",
            ref_type="goods_receipt",
            ref_id=receipt.id,
            unit_cost=line.unit_price,
            reason=note,
        )
    ctx.audit(
        "procurement.inspected",
        "goods_receipt",
        receipt.id,
        accepted=str(accepted),
        rejected=str(rejected),
        note=note,
    )
    return receipt
