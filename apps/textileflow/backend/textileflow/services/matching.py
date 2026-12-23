"""Three-way matching of a supplier invoice against its purchase order and goods receipts.

The rules are a pure function over plain records, so the API and the offline evaluation run the same code.
Nothing here decides whether to pay: a discrepancy goes to a finance reviewer, who accepts or disputes it.

Tolerances are deliberately tight. Quantities are compared in the material's own unit, never converted.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

RULES_VERSION = "2"  # 2: amount at risk no longer counts overlapping issues twice
PRICE_TOLERANCE = Decimal("0.005")  # 0.5% above the ordered unit price is accepted as rounding
CENT = Decimal("0.01")
HALF_CENT = Decimal("0.005")

# Codes, in the order a reviewer should read them.
DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
TOTAL_MISMATCH = "TOTAL_MISMATCH"
MISSING_RECEIPT = "MISSING_RECEIPT"
QUANTITY_OVER_RECEIPT = "QUANTITY_OVER_RECEIPT"
QUANTITY_OVER_ORDER = "QUANTITY_OVER_ORDER"
PRICE_ABOVE_ORDER = "PRICE_ABOVE_ORDER"
UNSUPPORTED_CHARGE = "UNSUPPORTED_CHARGE"


@dataclass(frozen=True)
class OrderLine:
    material_id: int
    quantity: Decimal
    unit_price: Decimal


@dataclass(frozen=True)
class PurchaseOrder:
    po_no: str
    supplier_id: int
    currency: str
    lines: tuple[OrderLine, ...]


@dataclass(frozen=True)
class Receipt:
    grn_no: str
    material_id: int
    qty_accepted: Decimal


@dataclass(frozen=True)
class InvoiceLine:
    description: str
    material_id: int | None
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


@dataclass(frozen=True)
class SupplierInvoice:
    id: int
    invoice_no: str
    supplier_id: int
    currency: str
    issue_date: date
    total: Decimal
    lines: tuple[InvoiceLine, ...]


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    expected: str | None = None
    actual: str | None = None
    amount_at_risk: Decimal = Decimal(0)

    def as_dict(self) -> dict:
        return {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(self).items()}


@dataclass
class Result:
    issues: list[Issue] = field(default_factory=list)
    # What would be overpaid if the invoice were paid as billed. Issues can overlap (a quantity above both the
    # receipt and the order, or a price and a quantity on one line), so this is not the sum of their amounts.
    exposure: Decimal = Decimal(0)

    @property
    def status(self) -> str:
        return "DISCREPANCY" if self.issues else "MATCHED"

    @property
    def amount_at_risk(self) -> Decimal:
        return self.exposure.quantize(CENT) if self.issues else Decimal("0.00")


def same_number(a: str, b: str) -> bool:
    """Invoice numbers compare without case, spaces or punctuation: "SI-10064" equals "si 10064"."""
    keep = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())  # noqa: E731
    return keep(a) == keep(b)


def match(
    invoice: SupplierInvoice,
    order: PurchaseOrder | None,
    receipts: list[Receipt],
    earlier: list[SupplierInvoice],
) -> Result:
    """Check one invoice. ``earlier`` holds the supplier's invoices that came before this one."""
    result = Result()
    add = result.issues.append

    first = next(
        (
            e
            for e in earlier
            if e.supplier_id == invoice.supplier_id and same_number(e.invoice_no, invoice.invoice_no)
        ),
        None,
    )
    if first:
        add(
            Issue(
                DUPLICATE_INVOICE,
                f"Invoice number {invoice.invoice_no} was already received on {first.issue_date}",
                expected="one invoice per number",
                actual="a second invoice with the same number",
                amount_at_risk=invoice.total,
            )
        )

    lines_total = sum((x.amount for x in invoice.lines), Decimal(0))
    if lines_total.quantize(CENT) != invoice.total.quantize(CENT):
        add(
            Issue(
                TOTAL_MISMATCH,
                "The invoice total is not the sum of its lines",
                expected=str(lines_total.quantize(CENT)),
                actual=str(invoice.total.quantize(CENT)),
                amount_at_risk=abs(invoice.total - lines_total),
            )
        )
    for x in invoice.lines:
        # Any correct rounding to the cent is fine: suppliers round half up or half to even.
        if abs(x.amount - x.quantity * x.unit_price) > HALF_CENT:
            add(
                Issue(
                    TOTAL_MISMATCH,
                    f"Line '{x.description}': quantity times price is not the amount",
                    expected=str((x.quantity * x.unit_price).quantize(CENT, ROUND_HALF_UP)),
                    actual=str(x.amount.quantize(CENT)),
                    amount_at_risk=abs(x.amount - x.quantity * x.unit_price),
                )
            )

    if order is None:
        add(
            Issue(
                MISSING_RECEIPT, "No purchase order is linked to this invoice", amount_at_risk=invoice.total
            )
        )
        result.exposure = invoice.total
        return result
    if order.currency != invoice.currency:
        add(
            Issue(
                CURRENCY_MISMATCH,
                "The invoice currency differs from the purchase order",
                expected=order.currency,
                actual=invoice.currency,
                amount_at_risk=invoice.total,
            )
        )

    ordered = {x.material_id: x for x in order.lines}
    # Quantities still payable per material, shared across lines of the same material.
    accepted_left = {
        m: sum((r.qty_accepted for r in receipts if r.material_id == m), Decimal(0)) for m in ordered
    }
    ordered_left = {m: line.quantity for m, line in ordered.items()}
    exposure = max(invoice.total - lines_total, Decimal(0))  # billed above the sum of the lines
    for x in invoice.lines:
        payable = _payable(x, ordered, accepted_left, ordered_left)
        exposure += max(x.amount - payable, Decimal(0))
    for x in invoice.lines:
        line = ordered.get(x.material_id) if x.material_id is not None else None
        if line is None:
            add(
                Issue(
                    UNSUPPORTED_CHARGE,
                    f"'{x.description}' is not on purchase order {order.po_no}",
                    expected="only ordered materials",
                    actual=f"{x.amount} {invoice.currency}",
                    amount_at_risk=x.amount,
                )
            )
            continue
        accepted = sum((r.qty_accepted for r in receipts if r.material_id == x.material_id), Decimal(0))
        if not any(r.material_id == x.material_id for r in receipts):
            add(
                Issue(
                    MISSING_RECEIPT,
                    f"No goods receipt for '{x.description}'",
                    expected="a receipt before billing",
                    actual="none",
                    amount_at_risk=x.amount,
                )
            )
        elif x.quantity > accepted:
            add(
                Issue(
                    QUANTITY_OVER_RECEIPT,
                    "Billed more than was accepted on receipt",
                    expected=str(accepted),
                    actual=str(x.quantity),
                    amount_at_risk=((x.quantity - accepted) * x.unit_price).quantize(CENT),
                )
            )
        if x.quantity > line.quantity:
            add(
                Issue(
                    QUANTITY_OVER_ORDER,
                    "Billed more than was ordered",
                    expected=str(line.quantity),
                    actual=str(x.quantity),
                    amount_at_risk=((x.quantity - line.quantity) * x.unit_price).quantize(CENT),
                )
            )
        if x.unit_price > line.unit_price * (1 + PRICE_TOLERANCE):
            add(
                Issue(
                    PRICE_ABOVE_ORDER,
                    "Unit price is above the ordered price",
                    expected=str(line.unit_price),
                    actual=str(x.unit_price),
                    amount_at_risk=((x.unit_price - line.unit_price) * x.quantity).quantize(CENT),
                )
            )
    whole = {DUPLICATE_INVOICE, CURRENCY_MISMATCH}  # nothing on such an invoice is payable as billed
    result.exposure = (
        invoice.total if whole & {i.code for i in result.issues} else min(exposure, invoice.total)
    )
    return result


def _payable(
    x: InvoiceLine,
    ordered: dict[int, OrderLine],
    accepted_left: dict[int, Decimal],
    ordered_left: dict[int, Decimal],
) -> Decimal:
    """What the rules would pay for one invoice line: accepted and ordered quantity, at no more than the order price."""
    material = x.material_id
    line = ordered.get(material) if material is not None else None
    if line is None or material is None:
        return Decimal(0)  # an unsupported charge
    quantity = min(x.quantity, accepted_left[material], ordered_left[material])
    accepted_left[material] -= quantity
    ordered_left[material] -= quantity
    price = x.unit_price if x.unit_price <= line.unit_price * (1 + PRICE_TOLERANCE) else line.unit_price
    return quantity * price
