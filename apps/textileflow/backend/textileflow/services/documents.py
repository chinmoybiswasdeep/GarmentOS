"""Document pipeline: receive, deduplicate, classify, extract, validate, review, approve, commit."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import func, select

from ..config import get_settings
from ..context import Context
from ..docintel import extract, reader
from ..errors import Conflict, DomainError
from ..models import (
    Buyer,
    DocStatus,
    Document,
    ExtractedField,
    FieldCorrection,
    FxRate,
    Product,
    SalesOrder,
    Sku,
)
from ..models import FieldStatus as F
from ..security import Perm
from . import approvals, orders

PRICE_TOLERANCE = Decimal("0.25")
OPTIONAL = {"total", "color", "size", "amount"}

MAX_QUANTITY = 10_000_000  # as api/orders.py Quantity
PRICE_DECIMALS = 4  # as api/orders.py Price and the order line column
MAX_PRICE = Decimal("99999999.9999")  # 12 digits, 4 after the point


def stored_path(doc: Document) -> Path:
    """The stored name is the content hash, so nothing a user typed ever reaches the file system."""
    return get_settings().upload_dir / str(doc.factory_id) / doc.sha256


def upload(ctx: Context, filename: str, data: bytes) -> Document:
    ctx.require(Perm.DOCUMENT_WRITE)
    if not data:
        raise DomainError("empty_file", "The file is empty")
    media_type = reader.sniff(data, filename)
    digest = hashlib.sha256(data).hexdigest()
    ctx.db.execute(select(func.pg_advisory_xact_lock(4, int(digest[:7], 16))))
    if existing := ctx.db.scalar(
        select(Document).where(Document.factory_id == ctx.factory_id, Document.sha256 == digest)
    ):
        raise Conflict(
            "duplicate_document",
            f"This file was already uploaded as {existing.filename}",
            document_id=existing.id,
        )
    doc = Document(
        factory_id=ctx.factory_id,
        filename=Path(filename).name[:200] or "upload",
        media_type=media_type,
        size_bytes=len(data),
        sha256=digest,
        doc_type="UNKNOWN",
        status=DocStatus.STORED,
        extraction_method="none",
        text_content="",
        uploaded_by=ctx.user.id,
    )
    path = stored_path(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    ctx.db.add(doc)
    try:
        content = reader.read(data, media_type, get_settings().max_pdf_pages)
    except DomainError as exc:
        doc.status, doc.error = DocStatus.FAILED, exc.message
    else:
        doc.extraction_method, doc.text_content = content.method, content.text.replace("\x00", "")
        doc.doc_type = extract.classify(content)
        if doc.doc_type == "PURCHASE_ORDER":
            doc.status = DocStatus.NEEDS_REVIEW
            doc.fields = [
                ExtractedField(
                    path=p,
                    extracted_value=f.value,
                    value=f.value,
                    page=f.page,
                    source=f.source,
                    status=F.VALID,
                    read_note=f.note,
                )
                for p, f in extract.extract_purchase_order(content).items()
            ]
            ctx.db.flush()
            validate(ctx, doc)
    ctx.db.flush()
    ctx.audit(
        "document.uploaded",
        "document",
        doc.id,
        filename=doc.filename,
        sha256=digest,
        doc_type=doc.doc_type,
        status=doc.status,
    )
    return doc


def _number(value: str | None) -> Decimal | None:
    try:
        number = Decimal(value or "")
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value or "")
    except ValueError:
        return None


def validate(ctx: Context, doc: Document) -> None:
    """Set each field's status from business records and arithmetic, never from a model's confidence."""
    f = {x.path: x for x in doc.fields}
    doubts_before = {x.path: x.message for x in doc.fields}

    def mark(path: str, status: F, message: str | None = None) -> None:
        f[path].status, f[path].message = status, message

    for path, field in f.items():
        empty = not (field.value or "").strip()
        if empty and path.split(".")[-1] not in OPTIONAL:
            mark(path, F.MISSING, "Not found in the document")
        elif not empty and field.read_note and field.value == field.extracted_value:
            mark(path, F.UNCERTAIN, field.read_note)
        else:
            mark(path, F.VALID)

    def text(path: str) -> str | None:
        return (f[path].value or "").strip() or None if path in f else None

    scanned = doc.extraction_method == "ocr"
    if (ref := text("buyer_po_ref")) and scanned:
        mark("buyer_po_ref", F.UNCERTAIN, "Read from an image; compare it with the document")

    buyers = list(ctx.db.scalars(select(Buyer).where(Buyer.factory_id == ctx.factory_id)))
    buyer = None
    if name := text("buyer_name"):

        def squash(s: str) -> str:
            return "".join(ch for ch in s.lower() if ch.isalnum())

        buyer = next((b for b in buyers if name.lower() in (b.name.lower(), b.code.lower())), None)
        if buyer is None:
            similar = next((b for b in buyers if squash(b.name) == squash(name)), None)
            if similar:
                buyer = similar
                mark("buyer_name", F.UNCERTAIN, f"Matched to {similar.name}; confirm it")
            else:
                mark("buyer_name", F.INVALID, "No registered buyer has this name")
    if (
        buyer
        and ref
        and ctx.db.scalar(
            select(SalesOrder.order_no).where(SalesOrder.buyer_id == buyer.id, SalesOrder.buyer_po_ref == ref)
        )
    ):
        mark("buyer_po_ref", F.INVALID, "This buyer already has an order with this reference")

    currency = text("currency")
    fx = ctx.db.get(FxRate, currency) if currency else None
    if currency and not fx:
        mark("currency", F.INVALID, "No exchange rate is configured for this currency")
    elif buyer and currency and currency != buyer.currency:
        mark("currency", F.UNCERTAIN, f"{buyer.name} usually orders in {buyer.currency}")

    parsed_dates = {}
    for path in ("order_date", "delivery_date"):
        if value := text(path):
            parsed_dates[path] = _date(value)
            if parsed_dates[path] is None:
                mark(path, F.INVALID, "Use the format YYYY-MM-DD")
            elif scanned and f[path].status == F.VALID:
                mark(path, F.UNCERTAIN, "Read from an image; compare it with the document")
    if (
        (start := parsed_dates.get("order_date"))
        and (end := parsed_dates.get("delivery_date"))
        and end < start
    ):
        mark("delivery_date", F.INVALID, "Delivery is before the order date")

    lines: dict[int, dict[str, str | None]] = defaultdict(dict)
    for path in f:
        if path.startswith("lines."):
            _, number, name = path.split(".")
            lines[int(number)][name] = text(path)
    codes = [x["sku_code"] for x in lines.values() if x.get("sku_code")]
    skus = {
        s.code: s
        for s in ctx.db.scalars(select(Sku).where(Sku.factory_id == ctx.factory_id, Sku.code.in_(codes)))
    }
    total: Decimal | None = Decimal(0)
    for n, line in lines.items():
        p = f"lines.{n}."
        sku = skus.get(line["sku_code"] or "")
        if line["sku_code"] and not sku:
            mark(p + "sku_code", F.INVALID, "This SKU is not in the catalogue")
        for name in ("color", "size"):
            if sku and line[name] and line[name].lower() != getattr(sku, name).lower():  # type: ignore[union-attr]
                mark(p + name, F.UNCERTAIN, f"The catalogue says {getattr(sku, name)} for this SKU")
        quantity, price, amount = (_number(line[k]) for k in ("quantity", "unit_price", "amount"))
        # The same limits as an order entered through the API (api/orders.py), so an approved value is
        # stored exactly as approved: never rounded, never refused only when the order is created.
        if line["quantity"] and (
            quantity is None or quantity <= 0 or quantity != int(quantity) or quantity > MAX_QUANTITY
        ):
            mark(p + "quantity", F.INVALID, f"Enter a whole number from 1 to {MAX_QUANTITY:,}")
            quantity = None
        if line["unit_price"] and (
            price is None or price < 0 or price > MAX_PRICE or -price.as_tuple().exponent > PRICE_DECIMALS  # type: ignore[operator]
        ):
            mark(
                p + "unit_price",
                F.INVALID,
                f"Enter a price such as 4.25, with at most {PRICE_DECIMALS} decimals",
            )
            price = None
        ties = (
            quantity is not None
            and price is not None
            and amount is not None
            and abs(quantity * price - amount) <= Decimal("0.01")
        )
        if line["amount"] and not ties:
            mark(p + "amount", F.UNCERTAIN, "Quantity x price does not equal this amount")
        elif scanned and not ties:
            for name in ("quantity", "unit_price"):
                if f[p + name].status == F.VALID:
                    mark(p + name, F.UNCERTAIN, "Read from an image and not confirmed by a line amount")
        if sku and price is not None and fx:
            listed = ctx.db.get_one(Product, sku.product_id).list_price_usd
            if listed and abs(price * fx.usd_per_unit - listed) / listed > PRICE_TOLERANCE:
                mark(
                    p + "unit_price",
                    F.UNCERTAIN,
                    f"More than 25% away from the list price of USD {listed:.2f}",
                )
        total = (
            total + quantity * price
            if total is not None and quantity is not None and price is not None
            else None
        )
    if stated := text("total"):
        if _number(stated) is None:
            mark("total", F.INVALID, "Enter a number such as 1250.00")
        elif total is not None and abs(_number(stated) - total) > Decimal("0.01"):  # type: ignore[operator]
            mark("total", F.UNCERTAIN, f"The lines add up to {total:.2f}")

    # A confirmation answers one specific doubt. If the doubt is gone or different, ask again.
    for path, field in f.items():
        if field.status != F.UNCERTAIN or field.message != doubts_before[path]:
            field.confirmed = False


def _editable(ctx: Context, document_id: int, version: int) -> Document:
    ctx.require(Perm.DOCUMENT_WRITE)
    doc = ctx.load(Document, document_id, lock=True)
    if doc.version != version:
        raise Conflict("stale_version", "Someone changed this document. Reload it and try again")
    if doc.status != DocStatus.NEEDS_REVIEW:
        raise Conflict("not_editable", f"A document in {doc.status} cannot be edited")
    return doc


def review_field(
    ctx: Context, document_id: int, version: int, path: str, value: str | None, confirm: bool
) -> Document:
    """Correct a value, or confirm that an uncertain one is right. The original reading is kept either way."""
    doc = _editable(ctx, document_id, version)
    field = next((x for x in doc.fields if x.path == path), None)
    if field is None:
        raise DomainError("unknown_field", f"{path} is not a field of this document")
    if confirm:
        if field.status != F.UNCERTAIN:
            raise DomainError(
                "not_confirmable", "Only an uncertain value can be confirmed; correct this one instead"
            )
        field.confirmed = True
        ctx.audit("document.field_confirmed", "document", doc.id, path=path, value=field.value)
    else:
        new = (value or "").strip() or None
        if new == field.value:
            raise DomainError("no_changes", "The value is unchanged")
        field.corrections.append(FieldCorrection(old_value=field.value, new_value=new, user_id=ctx.user.id))
        ctx.audit("document.field_corrected", "document", doc.id, path=path, before=field.value, after=new)
        field.value, field.confirmed = new, False
        validate(ctx, doc)
    doc.version += 1
    ctx.db.flush()
    return doc


def blockers(doc: Document) -> list[ExtractedField]:
    return [
        x
        for x in doc.fields
        if x.status in (F.MISSING, F.INVALID) or (x.status == F.UNCERTAIN and not x.confirmed)
    ]


def _line_numbers(doc: Document) -> list[int]:
    return sorted({int(x.path.split(".")[1]) for x in doc.fields if x.path.startswith("lines.")})


def implications(ctx: Context, doc: Document) -> list[orders.Requirement]:
    """What the order would need from stock, for the lines that can already be understood."""
    v = {x.path: x.value for x in doc.fields}
    pairs = []
    for n in _line_numbers(doc):
        sku = ctx.db.scalar(
            select(Sku).where(Sku.factory_id == ctx.factory_id, Sku.code == v[f"lines.{n}.sku_code"])
        )
        quantity = _number(v[f"lines.{n}.quantity"])
        if sku and quantity and quantity > 0:
            pairs.append((sku.id, int(quantity)))
    return orders.requirements(ctx, pairs) if pairs else []


def submit(ctx: Context, document_id: int, version: int) -> Document:
    doc = _editable(ctx, document_id, version)
    validate(ctx, doc)
    if not _line_numbers(doc):
        raise DomainError("no_lines", "No order lines were found in this document")
    if open_fields := blockers(doc):
        raise DomainError(
            "review_incomplete",
            f"{len(open_fields)} fields still need attention",
            fields=[x.path for x in open_fields],
        )
    v = {x.path: x.value for x in doc.fields}
    doc.status = DocStatus.APPROVAL_PENDING
    approvals.request(
        ctx, "document", doc.id, doc.version, f"Purchase order {v['buyer_po_ref']} from {v['buyer_name']}"
    )
    return doc


def reject(ctx: Context, document_id: int, version: int, reason: str) -> Document:
    doc = _editable(ctx, document_id, version)
    doc.status, doc.error = DocStatus.REJECTED, reason
    ctx.audit("document.rejected", "document", doc.id, reason=reason)
    return doc


def _commit(ctx: Context, doc: Document, comment: str) -> None:
    validate(ctx, doc)  # the catalogue or the buyer's orders may have changed since submission
    if blockers(doc):
        raise Conflict(
            "no_longer_valid",
            "Business records changed after submission. Request changes and review it again",
        )
    v = {x.path: x.value for x in doc.fields}
    name = (v["buyer_name"] or "").lower()
    buyer = next(
        b
        for b in ctx.db.scalars(select(Buyer).where(Buyer.factory_id == ctx.factory_id))
        if name in (b.name.lower(), b.code.lower())
        or "".join(c for c in b.name.lower() if c.isalnum()) == "".join(c for c in name if c.isalnum())
    )
    delivery = date.fromisoformat(v["delivery_date"] or "")
    lines = []
    for n in _line_numbers(doc):
        sku_id = ctx.db.scalars(
            select(Sku.id).where(Sku.factory_id == ctx.factory_id, Sku.code == v[f"lines.{n}.sku_code"])
        ).one()
        lines.append(
            orders.NewLine(
                sku_id,
                int(Decimal(v[f"lines.{n}.quantity"] or "")),
                Decimal(v[f"lines.{n}.unit_price"] or ""),
                delivery,
            )
        )
    order = orders.create(
        ctx,
        buyer_id=buyer.id,
        buyer_po_ref=v["buyer_po_ref"] or "",
        currency=v["currency"] or "",
        order_date=date.fromisoformat(v["order_date"] or ""),
        delivery_date=delivery,
        lines=lines,
        source_document_id=doc.id,
    )
    orders.approve_from_document(ctx, order, comment)
    doc.status = DocStatus.COMMITTED


def _declined(ctx: Context, doc: Document, comment: str) -> None:
    doc.status, doc.version = DocStatus.NEEDS_REVIEW, doc.version + 1


approvals.HANDLERS["document"] = approvals.Handler(Document, Perm.ORDER_APPROVE, _commit, _declined)  # type: ignore[arg-type]
