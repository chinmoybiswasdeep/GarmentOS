"""Rule-based classification and purchase order extraction. No model is involved, so results repeat exactly."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .reader import Content

# The most specific titles come first: a packing list may also mention a purchase order.
TYPES: list[tuple[str, str]] = [
    ("SUPPLIER_QUOTATION", r"supplier quotation|\bquotation\b"),
    ("COMMERCIAL_INVOICE", r"commercial invoice|\binvoice (?:number|no)\b"),
    ("BILL_OF_MATERIALS", r"bill of materials"),
    ("PACKING_LIST", r"packing list"),
    ("QUALITY_INSPECTION", r"inspection report"),
    ("PRODUCTION_SCHEDULE", r"production schedule"),
    ("MATERIAL_SPECIFICATION", r"material specification"),
    ("PROCUREMENT_POLICY", r"document: procurement policy|\bprocurement policy\b"),
    ("INVENTORY_POLICY", r"document: inventory policy|\binventory policy\b"),
    ("OPERATING_PROCEDURE", r"operating procedure"),
    ("PURCHASE_ORDER", r"purchase order|\border sheet\b"),
]

LABELS = {
    "buyer_po_ref": ["po number", "p.o. no.", "p.o. no", "po no", "order ref", "purchase order no"],
    "buyer_name": ["buyer", "ordered by", "customer", "bill to"],
    "order_date": ["order date", "issue date", "date"],
    "delivery_date": ["delivery date", "ship by", "required delivery", "ex-factory date"],
    "currency": ["currency", "payment currency"],
    "total": ["order total", "grand total", "total amount"],
}
COLUMNS = {
    "sku_code": ["sku", "item code", "style/sku", "article"],
    "color": ["color", "colour"],
    "size": ["size"],
    "quantity": ["quantity", "qty", "order qty"],
    "unit_price": ["unit price", "price", "fob price"],
    "amount": ["amount", "total", "line total"],
}
REQUIRED_COLUMNS = {"sku_code", "quantity", "unit_price"}
LINE_FIELDS = ("sku_code", "color", "size", "quantity", "unit_price", "amount")


@dataclass
class Found:
    value: str | None
    page: int | None = None
    source: str | None = None
    note: str | None = None  # why a person should look at it


def classify(content: Content) -> str:
    """The title decides. The body is only consulted when no title in the first lines matches."""
    for text in ("\n".join(line.text for line in content.lines[:6]).lower(), content.text.lower()):
        for name, pattern in TYPES:
            if re.search(_loose(pattern), text):
                return name
    return "UNKNOWN"


def _loose(pattern: str) -> str:
    """OCR often drops the space between words, so a space in a pattern is optional."""
    return pattern.replace(" ", r"\s*")


def parse_number(text: str) -> Decimal | None:
    """Accept 1234, 1,234 and 1,234.50. Anything else, such as 1.234,50, is left for a person."""
    text = text.strip()
    if not re.fullmatch(r"\d+(\.\d+)?|\d{1,3}(,\d{3})+(\.\d+)?", text):
        return None
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def parse_date(text: str) -> tuple[date | None, str | None]:
    """Return the date and, when day and month could be swapped, a note saying so."""
    text = re.sub(r"\s+", " ", text.strip())
    for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d%b%Y", "%d%b %Y", "%d %b%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date(), None  # noqa: DTZ007 - a calendar date has no zone
        except ValueError:
            continue
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text):
        first, second, year = map(int, m.groups())
        try:
            if second > 12:
                return date(year, first, second), None
            note = (
                "Read as day-month-year; check it is not month-day-year"
                if first <= 12 and first != second
                else None
            )
            return date(year, second, first), note
        except ValueError:
            return None, None
    return None, None


def extract_purchase_order(content: Content) -> dict[str, Found]:
    fields: dict[str, Found] = {}
    labels = sorted(
        ((label, name) for name, options in LABELS.items() for label in options), key=lambda x: -len(x[0])
    )
    for line in content.lines:
        # Without a colon only a gap separates label and value, so a title such as
        # "Buyer Order Sheet" would read as a buyer named "Order Sheet".
        is_title = any(re.search(_loose(pattern), line.text, re.IGNORECASE) for _, pattern in TYPES)
        separator = r"\s*:\s*" if is_title else r"(?:\s*:\s*|\s+)"
        for label, name in labels:
            words = r"\s*".join(re.escape(w) for w in label.split())
            m = re.match(rf"{words}{separator}(.+)$", line.text, re.IGNORECASE)
            if m:
                fields.setdefault(name, Found(m[1].strip(), line.page, f"{line.where}: {line.text[:120]}"))
                break
    for name in LABELS:
        fields.setdefault(name, Found(None))
    for name in ("order_date", "delivery_date"):
        if raw := fields[name].value:
            parsed, note = parse_date(raw)
            if parsed:
                fields[name].value, fields[name].note = parsed.isoformat(), note
    if raw := fields["total"].value:
        number = parse_number(raw)
        fields["total"].value = f"{number:.2f}" if number is not None else raw
    return fields | _lines(content)


def _header(cells: list[str]) -> dict[int, str]:
    """Match column names with every space removed, because OCR often drops them ("ItemCode")."""
    names = {re.sub(r"\s+", "", alias): name for name, options in COLUMNS.items() for alias in options}
    return {i: names[k] for i, c in enumerate(cells) if (k := re.sub(r"\s+", "", c).lower()) in names}


def _split_glued(cells: list[str], width: int) -> list[str]:
    """Undo one joined pair such as "ST-0003-WHI-XLWhite", if exactly one cell has such a boundary."""
    joined = [
        (i, m)
        for i, c in enumerate(cells)
        if (m := re.fullmatch(r"([A-Z0-9-]*\d[A-Z0-9-]*) ?([A-Z][a-z]+)", c))
    ]
    if len(cells) != width - 1 or len(joined) != 1:
        return cells
    i, m = joined[0]
    return [*cells[:i], m[1], m[2], *cells[i + 1 :]]


def _lines(content: Content) -> dict[str, Found]:
    out: dict[str, Found] = {}
    columns: dict[int, str] = {}
    width = count = 0
    for row in content.rows:
        header = _header(row.cells)
        if REQUIRED_COLUMNS <= set(header.values()):
            columns, width = header, len(row.cells)
            continue
        if not columns:
            continue
        cells = row.cells if len(row.cells) == width else _split_glued(row.cells, width)
        if len(cells) != width and not (cells[0].isdigit() and len(cells) >= width / 2):
            continue
        count += 1
        where = f"{row.where}: {' | '.join(row.cells)[:120]}"
        for i, name in columns.items():
            # A numbered row that does not fit the header still counts as a line. Its fields stay empty,
            # so a reviewer sees them as missing instead of the line disappearing.
            value: str | None = (cells[i] or None) if len(cells) == width else None
            if (
                value
                and name in ("quantity", "unit_price", "amount")
                and (number := parse_number(value)) is not None
            ):
                value = str(int(number)) if name == "quantity" and number == int(number) else f"{number}"
            out[f"lines.{count}.{name}"] = Found(value, row.page, where)
        for name in LINE_FIELDS:
            out.setdefault(f"lines.{count}.{name}", Found(None, row.page, where))
    return out
