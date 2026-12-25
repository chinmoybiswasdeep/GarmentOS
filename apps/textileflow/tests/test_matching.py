"""Three-way matching rules, as a pure function. The API tests are in test_finance.py."""

from datetime import date
from decimal import Decimal as D

from textileflow.services import matching as m

ORDER = m.PurchaseOrder(
    "SPO-1", supplier_id=7, currency="USD", lines=(m.OrderLine(3, D("500"), D("4.0000")),)
)
RECEIPT = m.Receipt("GRN-1", material_id=3, qty_accepted=D("480"))


def invoice(
    quantity="480", price="4.0000", extra=None, number="SI-1", invoice_id=10, total=None, currency="USD"
):
    lines = [m.InvoiceLine("Fabric", 3, D(quantity), D(price), (D(quantity) * D(price)).quantize(D("0.01")))]
    if extra:
        lines.append(m.InvoiceLine("Handling surcharge", None, D(1), D(extra), D(extra)))
    computed = sum((x.amount for x in lines), D(0))
    return m.SupplierInvoice(
        invoice_id, number, 7, currency, date(2026, 11, 2), D(total) if total else computed, tuple(lines)
    )


def codes(result):
    return [i.code for i in result.issues]


def test_a_clean_invoice_matches():
    result = m.match(invoice(), ORDER, [RECEIPT], [])
    assert (result.status, result.issues, result.amount_at_risk) == ("MATCHED", [], D("0.00"))


def test_price_within_half_a_percent_is_rounding_and_above_it_is_flagged():
    assert m.match(invoice(price="4.0200"), ORDER, [RECEIPT], []).status == "MATCHED"
    result = m.match(invoice(price="4.2000"), ORDER, [RECEIPT], [])
    assert codes(result) == [m.PRICE_ABOVE_ORDER]
    assert result.amount_at_risk == D("96.00")  # 0.20 too much on 480 units


def test_billing_more_than_was_accepted():
    result = m.match(invoice(quantity="490"), ORDER, [RECEIPT], [])
    assert codes(result) == [m.QUANTITY_OVER_RECEIPT]
    assert result.amount_at_risk == D("40.00")
    assert codes(m.match(invoice(quantity="520"), ORDER, [m.Receipt("G", 3, D("520"))], [])) == [
        m.QUANTITY_OVER_ORDER
    ]


def test_charges_not_on_the_order_are_unsupported():
    result = m.match(invoice(extra="120.50"), ORDER, [RECEIPT], [])
    assert codes(result) == [m.UNSUPPORTED_CHARGE]
    assert result.amount_at_risk == D("120.50")


def test_the_second_copy_of_a_number_is_a_duplicate_whatever_its_spacing():
    first = invoice(invoice_id=10)
    again = invoice(invoice_id=11, number="si 1")
    assert m.match(first, ORDER, [RECEIPT], []).status == "MATCHED"
    result = m.match(again, ORDER, [RECEIPT], [first])
    assert codes(result) == [m.DUPLICATE_INVOICE]
    assert result.amount_at_risk == again.total
    other_supplier = m.SupplierInvoice(9, "SI-1", 8, "USD", date(2026, 11, 1), D("1"), ())
    assert m.match(first, ORDER, [RECEIPT], [other_supplier]).status == "MATCHED"


def test_missing_receipt_and_missing_order():
    assert codes(m.match(invoice(), ORDER, [], [])) == [m.MISSING_RECEIPT]
    assert codes(m.match(invoice(), None, [], [])) == [m.MISSING_RECEIPT]


def test_arithmetic_and_currency():
    assert codes(m.match(invoice(total="2000.00"), ORDER, [RECEIPT], [])) == [m.TOTAL_MISMATCH]
    assert codes(m.match(invoice(currency="EUR"), ORDER, [RECEIPT], [])) == [m.CURRENCY_MISMATCH]


def test_several_problems_are_all_reported():
    result = m.match(invoice(quantity="490", price="4.5000", extra="50"), ORDER, [RECEIPT], [])
    assert codes(result) == [m.QUANTITY_OVER_RECEIPT, m.PRICE_ABOVE_ORDER, m.UNSUPPORTED_CHARGE]


def test_a_line_amount_may_round_half_cents_either_way_but_not_more():
    """3 x 0.0050 = 0.015: suppliers write 0.02 (half up) or 0.01 (half even). 0.04 is wrong."""
    order = m.PurchaseOrder("SPO-2", 7, "USD", (m.OrderLine(3, D("3"), D("0.0050")),))
    receipt = m.Receipt("G", 3, D("3"))
    for amount, ok in (("0.02", True), ("0.01", True), ("0.04", False)):
        line = m.InvoiceLine("Thread", 3, D("3"), D("0.0050"), D(amount))
        bill = m.SupplierInvoice(1, "SI-2", 7, "USD", date(2026, 11, 2), D(amount), (line,))
        assert (m.match(bill, order, [receipt], []).status == "MATCHED") is ok, amount


def test_overlapping_issues_are_not_counted_twice():
    # 520 billed, 480 accepted, 500 ordered: the 20 over the order are part of the 40 over the receipt.
    over_both = m.match(invoice(quantity="520"), ORDER, [RECEIPT], [])
    assert codes(over_both) == [m.QUANTITY_OVER_RECEIPT, m.QUANTITY_OVER_ORDER]
    assert [i.amount_at_risk for i in over_both.issues] == [D("160.00"), D("80.00")]  # each on its own
    assert over_both.amount_at_risk == D("160.00")  # what would actually be overpaid
    # 10 too many at a price 0.50 too high: 2205.00 billed, 480 x 4.00 = 1920.00 payable.
    both = m.match(invoice(quantity="490", price="4.5000"), ORDER, [RECEIPT], [])
    assert both.amount_at_risk == D("285.00")
    # A repeated invoice puts its whole total at risk, once, whatever else is wrong with it.
    first = invoice(number="SI-9", invoice_id=1)
    repeat = m.match(
        invoice(quantity="490", price="4.5000", number="SI-9", invoice_id=2), ORDER, [RECEIPT], [first]
    )
    assert repeat.amount_at_risk == D("2205.00")


def test_a_second_invoice_for_the_same_goods_under_a_new_number_is_flagged():
    # The audit's case: the order was received and billed in full, then billed again as SI-2.
    first = m.SupplierInvoice(10, "SI-1", 7, "USD", date(2026, 11, 2), D("1920.00"), invoice().lines, "SPO-1")
    again = m.SupplierInvoice(11, "SI-2", 7, "USD", date(2026, 11, 9), D("1920.00"), invoice().lines, "SPO-1")
    assert m.match(first, ORDER, [RECEIPT], []).status == "MATCHED"
    result = m.match(again, ORDER, [RECEIPT], [first])
    assert codes(result) == [m.QUANTITY_OVER_RECEIPT, m.QUANTITY_OVER_ORDER]
    over = result.issues[0]
    assert (over.expected, over.actual) == ("480", "960") and "480 billed on earlier invoices" in over.message
    assert result.amount_at_risk == D("1920.00")


def test_partial_invoices_are_fine_until_they_add_up_to_more_than_was_received():
    def part(invoice_id, number, quantity):
        x = invoice(quantity=quantity)
        return m.SupplierInvoice(invoice_id, number, 7, "USD", date(2026, 11, 2), x.total, x.lines, "SPO-1")

    a, b, c = part(10, "SI-1", "200"), part(11, "SI-2", "280"), part(12, "SI-3", "10")
    assert m.match(a, ORDER, [RECEIPT], []).status == "MATCHED"
    assert m.match(b, ORDER, [RECEIPT], [a]).status == "MATCHED"  # 480 billed, 480 received
    result = m.match(c, ORDER, [RECEIPT], [a, b])
    assert codes(result) == [
        m.QUANTITY_OVER_RECEIPT
    ]  # 490 billed: above the 480 received, within the 500 ordered
    assert result.amount_at_risk == D("40.00")  # 10 more than received, at 4.00


def test_earlier_invoices_on_another_order_or_repeated_numbers_do_not_count():
    other = m.SupplierInvoice(10, "SI-1", 7, "USD", date(2026, 11, 2), D("1920.00"), invoice().lines, "SPO-9")
    first = m.SupplierInvoice(11, "SI-2", 7, "USD", date(2026, 11, 3), D("1920.00"), invoice().lines, "SPO-1")
    copy = m.SupplierInvoice(12, "si 2", 7, "USD", date(2026, 11, 4), D("1920.00"), invoice().lines, "SPO-1")
    assert m.match(first, ORDER, [RECEIPT], [other]).status == "MATCHED"
    # The copy is flagged once, as a duplicate, not again for the quantities it repeats.
    assert codes(m.match(copy, ORDER, [RECEIPT], [other, first])) == [m.DUPLICATE_INVOICE]
    # A later invoice is judged against the one real bill, not against the rejected copy as well.
    later = m.SupplierInvoice(13, "SI-3", 7, "USD", date(2026, 11, 5), D("0.00"), (), "SPO-1")
    assert m.match(later, ORDER, [RECEIPT], [other, first, copy]).status == "MATCHED"
