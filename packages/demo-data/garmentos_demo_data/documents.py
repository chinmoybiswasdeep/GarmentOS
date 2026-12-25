"""Representative enterprise documents plus the ground truth needed to score extraction.

Buyer purchase orders here are *new*: they are not in the database, so a user can process one end to end.
Three layouts are used so that an extractor cannot succeed by memorising a single template.
"""

from __future__ import annotations

import csv
import io
import json
import random
import re
import zipfile
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import NOTICE
from .generate import Dataset, q

Row = dict

POLICIES = {
    "OPERATING_PROCEDURE": [
        (
            "Fabric relaxation procedure",
            "Knit fabric must rest unrolled for 24 hours before cutting. Woven fabric must rest for 12 hours. The cutting supervisor records the start time on the relaxation card.",
        ),
        (
            "Needle control procedure",
            "A broken needle must be recovered in full before the machine restarts. All fragments are attached to the needle log. If a fragment is missing, the bundle goes to the metal detector.",
        ),
        (
            "Line changeover procedure",
            "The line chief confirms approved samples, thread cones and machine settings before a changeover. The target changeover time is 90 minutes.",
        ),
        (
            "Final inspection procedure",
            "Final inspection follows a sampling plan at AQL 2.5 for major defects and AQL 4.0 for minor defects. Critical defects are not accepted.",
        ),
    ],
    "PROCUREMENT_POLICY": [
        (
            "Supplier selection policy",
            "At least two valid quotations are required for any purchase above USD 5,000. The procurement officer records the reason when the lowest price is not selected.",
        ),
        (
            "Purchase approval policy",
            "Purchases above USD 25,000 require approval from the factory owner. No purchase order is sent to a supplier before approval.",
        ),
        (
            "Late delivery policy",
            "A supplier that delivers more than 7 days late three times in a quarter is placed under review.",
        ),
    ],
    "INVENTORY_POLICY": [
        (
            "Stock adjustment policy",
            "Every stock adjustment needs a written reason and an approval from a person other than the requester. Adjustments are never entered directly in the ledger.",
        ),
        (
            "Quarantine policy",
            "Rejected material moves to quarantine on the day of inspection. Quarantined material cannot be reserved for an order.",
        ),
        (
            "Cycle count policy",
            "Raw materials are counted once a month. A difference above 2 percent is investigated within 3 working days.",
        ),
    ],
}


def _pdf(
    path: Path, title: str, info: list[tuple[str, str]], table: list[list[str]] | None, notes: list[str]
) -> None:
    styles = getSampleStyleSheet()
    body = [Paragraph(NOTICE, styles["Italic"]), Paragraph(title, styles["Title"])]
    if info:
        body.append(Table([[k, v] for k, v in info], colWidths=[140, 330], hAlign="LEFT"))
        body.append(Spacer(1, 12))
    if table:
        t = Table(table, repeatRows=1, hAlign="LEFT")
        t.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ]
            )
        )
        body.append(t)
    for note in notes:
        body += [Spacer(1, 8), Paragraph(note, styles["BodyText"])]
    SimpleDocTemplate(
        str(path), pagesize=A4, title=title, author="GarmentOS synthetic data", invariant=1
    ).build(body)


def _txt(path: Path, title: str, info, table, notes) -> None:
    out = [NOTICE, "", title.upper(), ""] + [f"{k}: {v}" for k, v in info] + [""]
    if table:
        out += [" | ".join(row) for row in table] + [""]
    path.write_text("\n".join(out + notes) + "\n", encoding="utf-8")


def _csv(path: Path, title: str, info, table, notes) -> None:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows([[NOTICE], [title], *[[k, v] for k, v in info], []])
    writer.writerows(table or [])
    writer.writerows([[n] for n in notes])
    path.write_text(buffer.getvalue(), encoding="utf-8")


def _xlsx(path: Path, title: str, info, table, notes) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Document"
    for row in [[NOTICE], [title], *[[k, v] for k, v in info], [], *(table or []), *[[n] for n in notes]]:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    # openpyxl stamps the current time into the file, so write it again with constant timestamps.
    with zipfile.ZipFile(buffer) as source, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "docProps/core.xml":
                data = re.sub(rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", b"2026-01-01T00:00:00Z", data)
            target.writestr(zipfile.ZipInfo(item.filename, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)


def _png(path: Path, title: str, info, table, notes) -> None:
    """An image with no text layer, so reading it needs OCR."""
    font, small = ImageFont.load_default(30), ImageFont.load_default(24)
    image = Image.new("L", (1500, 420 + 46 * (len(info) + len(table or []) + len(notes))), 255)
    draw = ImageDraw.Draw(image)
    draw.text((60, 40), NOTICE, font=small, fill=90)
    draw.text((60, 100), title, font=font, fill=0)
    y = 170
    for k, v in info:
        draw.text((60, y), f"{k}: {v}", font=small, fill=20)
        y += 46
    y += 30
    width = 1380 // max(1, len((table or [[]])[0]))
    for row in table or []:
        for i, cell in enumerate(row):
            draw.text((60 + i * width, y), cell, font=small, fill=20)
        y += 46
    for note in notes:
        draw.text((60, y + 20), note, font=small, fill=20)
        y += 46
    image.save(path)


WRITERS: dict[str, Callable] = {"pdf": _pdf, "txt": _txt, "csv": _csv, "xlsx": _xlsx, "png": _png}

PO_LAYOUTS = [
    {
        "title": "Purchase Order",
        "ref": "PO Number",
        "buyer": "Buyer",
        "date": "Order Date",
        "delivery": "Delivery Date",
        "currency": "Currency",
        "fmt": "%Y-%m-%d",
        "cols": ["Line", "SKU", "Color", "Size", "Quantity", "Unit Price", "Amount"],
    },
    {
        "title": "PURCHASE ORDER",
        "ref": "P.O. No.",
        "buyer": "Ordered By",
        "date": "Issue Date",
        "delivery": "Ship By",
        "currency": "Currency",
        "fmt": "%d %b %Y",
        "cols": ["#", "Item Code", "Colour", "Size", "Qty", "Price", "Total"],
    },
    {
        "title": "Buyer Order Sheet - Purchase Order",
        "ref": "Order Ref",
        "buyer": "Customer",
        "date": "Date",
        "delivery": "Required Delivery",
        "currency": "Payment Currency",
        "fmt": "%d-%m-%Y",
        "cols": ["No", "Style/SKU", "Colour", "Size", "Order Qty", "FOB Price", "Line Total"],
    },
]


class DocumentWriter:
    def __init__(self, ds: Dataset, out: Path) -> None:
        self.ds, self.t, self.out = ds, ds.textileflow, out
        self.r = random.Random(f"{ds.config.seed}:documents")
        self.truth: list[Row] = []

    def write(self) -> list[Row]:
        self.out.mkdir(parents=True, exist_ok=True)
        makers = [
            self._buyer_po,
            self._buyer_po,
            self._quotation,
            self._invoice,
            self._bom,
            self._packing_list,
            self._inspection,
            self._policy,
            self._schedule,
            self._material_spec,
            self._invoice,
        ]
        for i in range(self.ds.config.documents):
            makers[i % len(makers)](i)
        return self.truth

    def _emit(
        self, i: int, doc_type: str, ext: str, title: str, info, table, notes, fields: Row, **extra
    ) -> None:
        name = f"{i + 1:04d}_{doc_type.lower()}.{ext}"
        WRITERS[ext](self.out / name, title, info, table, notes)
        self.truth.append(
            {"filename": name, "doc_type": doc_type, "synthetic": True, "fields": fields, **extra}
        )

    def _buyer_po(self, i: int) -> None:
        r, c = self.r, self.ds.config
        layout, ext = PO_LAYOUTS[i % 3], r.choice(["pdf", "pdf", "pdf", "xlsx", "csv", "txt", "png"])
        buyer, product = r.choice(self.t["buyer"]), r.choice(self.t["product"])
        skus = [s for s in self.t["sku"] if s["product_id"] == product["id"]]
        ordered = c.as_of - timedelta(days=r.randint(0, 6))
        delivery = ordered + timedelta(days=r.randint(60, 110))
        rate = next(x["usd_per_unit"] for x in self.t["fx_rate"] if x["currency"] == buyer["currency"])
        price = q(product["list_price_usd"] / rate, "0.01")
        lines = [
            {
                "sku_code": s["code"],
                "color": s["color"],
                "size": s["size"],
                "quantity": r.randrange(200, 3000, 50),
                "unit_price": price,
            }
            for s in r.sample(skus, r.randint(1, min(4, len(skus))))
        ]
        ref, total = (
            f"NEW-{buyer['code'][4:]}-{i + 1:04d}",
            sum((x["quantity"] * x["unit_price"] for x in lines), Decimal(0)),
        )
        # A few orders carry a genuine problem that a reviewer has to resolve.
        issue = r.choices(["none", "unknown_sku", "missing_delivery", "total_mismatch"], [82, 6, 6, 6])[0]
        if issue == "unknown_sku":
            lines[0]["sku_code"] = f"ST-9{r.randint(100, 999)}-BLK-M"
        shown_total = total + (Decimal("150.00") if issue == "total_mismatch" else 0)
        info = [
            (layout["ref"], ref),
            (layout["buyer"], buyer["name"]),
            (layout["date"], f"{ordered:{layout['fmt']}}"),
        ]
        if issue != "missing_delivery":
            info.append((layout["delivery"], f"{delivery:{layout['fmt']}}"))
        info.append((layout["currency"], buyer["currency"]))
        table = [layout["cols"]] + [
            [
                str(n + 1),
                x["sku_code"],
                x["color"],
                x["size"],
                f"{x['quantity']:,}",
                f"{x['unit_price']:.2f}",
                f"{x['quantity'] * x['unit_price']:,.2f}",
            ]
            for n, x in enumerate(lines)
        ]
        fields = {
            "buyer_po_ref": ref,
            "buyer_name": buyer["name"],
            "order_date": ordered.isoformat(),
            "delivery_date": None if issue == "missing_delivery" else delivery.isoformat(),
            "currency": buyer["currency"],
            "total": f"{shown_total:.2f}",
        }
        for n, x in enumerate(lines):
            fields |= {
                f"lines.{n + 1}.{k}": f"{v:.2f}" if k == "unit_price" else str(v) for k, v in x.items()
            }
        self._emit(
            i,
            "PURCHASE_ORDER",
            ext,
            layout["title"],
            info,
            table,
            [f"Order Total: {shown_total:,.2f}"],
            fields,
            injected_issue=issue,
        )

    def _ext(self) -> str:
        return self.r.choice(["pdf", "pdf", "xlsx", "csv", "txt"])

    def _supply(self) -> tuple[Row, Row, Row, Row, Row]:
        grn = self.r.choice(self.t["goods_receipt"])
        line = self.t["supplier_po_line"][grn["supplier_po_line_id"] - 1]
        po = self.t["supplier_po"][line["supplier_po_id"] - 1]
        return (
            grn,
            line,
            po,
            self.t["supplier"][po["supplier_id"] - 1],
            self.t["material"][line["material_id"] - 1],
        )

    def _quotation(self, i: int) -> None:
        quote = self.r.choice(self.t["supplier_quotation"])
        supplier, m = (
            self.t["supplier"][quote["supplier_id"] - 1],
            self.t["material"][quote["material_id"] - 1],
        )
        fields = {
            "supplier_name": supplier["name"],
            "material_code": m["code"],
            "unit_price": f"{quote['unit_price']:.4f}",
            "currency": quote["currency"],
            "lead_time_days": str(quote["lead_time_days"]),
            "min_order_qty": str(quote["min_order_qty"]),
            "valid_until": quote["valid_until"].isoformat(),
        }
        self._emit(
            i,
            "SUPPLIER_QUOTATION",
            self._ext(),
            "Supplier Quotation",
            [
                ("Supplier", supplier["name"]),
                ("Valid Until", fields["valid_until"]),
                ("Currency", quote["currency"]),
            ],
            [
                ["Material", "Description", "Unit", "Unit Price", "MOQ", "Lead Time (days)"],
                [
                    m["code"],
                    m["name"],
                    m["uom"],
                    fields["unit_price"],
                    fields["min_order_qty"],
                    fields["lead_time_days"],
                ],
            ],
            ["Prices exclude local taxes."],
            fields,
        )

    def _invoice(self, i: int) -> None:
        inv = self.r.choice([x for x in self.t["invoice"] if x["kind"] == "SUPPLIER"])
        po = self.t["supplier_po"][inv["supplier_po_id"] - 1]
        supplier = self.t["supplier"][po["supplier_id"] - 1]
        rows = [x for x in self.t["invoice_line"] if x["invoice_id"] == inv["id"]]
        fields = {
            "invoice_no": inv["invoice_no"],
            "supplier_name": supplier["name"],
            "po_no": po["po_no"],
            "issue_date": inv["issue_date"].isoformat(),
            "currency": inv["currency"],
            "total": f"{inv['total']:.2f}",
        }
        self._emit(
            i,
            "COMMERCIAL_INVOICE",
            self._ext(),
            "Commercial Invoice",
            [
                ("Invoice Number", inv["invoice_no"]),
                ("Supplier", supplier["name"]),
                ("Your PO", po["po_no"]),
                ("Invoice Date", fields["issue_date"]),
                ("Currency", inv["currency"]),
            ],
            [["Description", "Quantity", "Unit Price", "Amount"]]
            + [
                [x["description"], f"{x['quantity']}", f"{x['unit_price']:.4f}", f"{x['amount']:.2f}"]
                for x in rows
            ],
            [f"Invoice Total: {inv['total']:.2f}"],
            fields,
        )

    def _bom(self, i: int) -> None:
        p = self.r.choice(self.t["product"])
        rows = [x for x in self.t["bom_item"] if x["product_id"] == p["id"]]
        self._emit(
            i,
            "BILL_OF_MATERIALS",
            self._ext(),
            "Bill of Materials",
            [("Style", p["code"]), ("Description", p["name"])],
            [["Material", "Description", "Unit", "Consumption", "Wastage"]]
            + [
                [
                    (m := self.t["material"][x["material_id"] - 1])["code"],
                    m["name"],
                    m["uom"],
                    f"{x['qty_per_unit']:.4f}",
                    f"{x['wastage_rate']:.2%}",
                ]
                for x in rows
            ],
            ["Consumption is per finished piece."],
            {"style": p["code"], "material_count": str(len(rows))},
        )

    def _packing_list(self, i: int) -> None:
        grn, line, po, supplier, m = self._supply()
        self._emit(
            i,
            "PACKING_LIST",
            self._ext(),
            "Packing List",
            [("Supplier", supplier["name"]), ("PO Reference", po["po_no"]), ("Batch", grn["batch_no"])],
            [
                ["Material", "Description", "Unit", "Quantity"],
                [m["code"], m["name"], m["uom"], str(grn["qty_received"])],
            ],
            ["Goods packed for sea or road transport."],
            {"po_no": po["po_no"], "batch_no": grn["batch_no"], "quantity": str(grn["qty_received"])},
        )

    def _inspection(self, i: int) -> None:
        grn, _, _, supplier, m = self._supply()
        self._emit(
            i,
            "QUALITY_INSPECTION",
            self._ext(),
            "Quality Inspection Report",
            [
                ("Batch", grn["batch_no"]),
                ("Supplier", supplier["name"]),
                ("Inspection Date", grn["received_date"].isoformat()),
            ],
            [
                ["Material", "Received", "Accepted", "Rejected"],
                [m["code"], str(grn["qty_received"]), str(grn["qty_accepted"]), str(grn["qty_rejected"])],
            ],
            ["Result refers to the inspected batch only."],
            {
                "batch_no": grn["batch_no"],
                "qty_accepted": str(grn["qty_accepted"]),
                "qty_rejected": str(grn["qty_rejected"]),
            },
        )

    def _policy(self, i: int) -> None:
        options = [(kind, *item) for kind, items in POLICIES.items() for item in items]
        kind, title, text = options[(i // 11) % len(options)]
        version = i // 11 // len(options) + 1
        self._emit(
            i,
            kind,
            self.r.choice(["pdf", "txt"]),
            title,
            [("Document", kind.replace("_", " ").title()), ("Version", f"{version}.0")],
            None,
            [text],
            {"title": title, "version": f"{version}.0"},
        )

    def _schedule(self, i: int) -> None:
        line = self.r.choice(self.t["production_line"])
        rows = [x for x in self.t["production_record"] if x["line_id"] == line["id"]]
        orders = list(dict.fromkeys(x["order_id"] for x in rows))
        start = self.r.randrange(max(1, len(orders) - 5))
        table = [["Order", "Start", "Finish"]]
        for oid in orders[start : start + 5]:
            days = [x["work_date"] for x in rows if x["order_id"] == oid]
            table.append([f"PO-{1000 + oid}", min(days).isoformat(), max(days).isoformat()])
        self._emit(
            i,
            "PRODUCTION_SCHEDULE",
            self._ext(),
            "Production Schedule",
            [("Line", line["code"])],
            table,
            ["Dates are working days."],
            {"line": line["code"], "order_count": str(len(table) - 1)},
        )

    def _material_spec(self, i: int) -> None:
        m = self.r.choice(self.t["material"])
        self._emit(
            i,
            "MATERIAL_SPECIFICATION",
            self._ext(),
            "Material Specification",
            [
                ("Material", m["code"]),
                ("Description", m["name"]),
                ("Unit", m["uom"]),
                ("Category", m["category"]),
            ],
            None,
            ["Colour fastness to washing must be grade 4 or better.", "Shrinkage must not exceed 5 percent."],
            {"material_code": m["code"], "uom": m["uom"]},
        )


def write_documents(ds: Dataset, out: Path) -> list[Row]:
    truth = DocumentWriter(ds, out).write()
    return truth


def dump_truth(truth: list[Row], path: Path) -> None:
    path.write_text("\n".join(json.dumps(t, sort_keys=True) for t in truth) + "\n", encoding="utf-8")
