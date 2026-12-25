"""Purchase orders in four layouts that the extraction rules were not written for, with their ground truth.

Held out for evaluation only: nothing in the application reads this module. The layouts were written after
the rules, by the same author, deliberately with other labels, label placement, date formats and number
styles; they are a stress test of the rules, not a sample of real buyers' documents.

U1 PDF   labels in a row above their values; "Our ref.", "Raised", "Ex-works", "Prices in"; dates 05 Mar 2027
U2 TXT   a letter: reference, sender and dates in sentences; one item per bullet line; dates 14/02/2027
U3 XLSX  label and value pairs side by side; European numbers (2.650 and 7,27); dates 14.02.2027
U4 PNG   a scan (OCR) with columns in another order; "Order #", "Bill to", "Need by"; US dates 02/14/2027
"""

from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

from garmentos_demo_data import NOTICE
from garmentos_demo_data.config import preset
from garmentos_demo_data.generate import generate, q
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

LAYOUTS = ("U1", "U2", "U3", "U4")
EXT = {"U1": "pdf", "U2": "txt", "U3": "xlsx", "U4": "png"}


def eu(value: Decimal | int, places: int = 2) -> str:
    """2650 -> 2.650; 19265.5 -> 19.265,50"""
    text = f"{value:,.{places}f}" if places else f"{value:,}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def _orders(seed: int, n: int) -> list[dict[str, Any]]:
    ds = generate(preset("small", seed=seed))
    t = ds.textileflow
    r = random.Random(f"unseen:{seed}")
    out = []
    for i in range(n):
        buyer, product = r.choice(t["buyer"]), r.choice(t["product"])
        skus = [s for s in t["sku"] if s["product_id"] == product["id"]]
        ordered = ds.config.as_of - timedelta(days=r.randint(0, 6))
        delivery = ordered + timedelta(days=r.randint(60, 110))
        rate = next(x["usd_per_unit"] for x in t["fx_rate"] if x["currency"] == buyer["currency"])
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
        out.append(
            {
                "layout": LAYOUTS[i % 4],
                "ref": f"{r.choice(['ORD', 'BPO', 'PO'])}/{buyer['code'][4:]}/{seed % 100:02d}{i + 1:03d}",
                "buyer": buyer["name"],
                "currency": buyer["currency"],
                "ordered": ordered,
                "delivery": delivery,
                "lines": lines,
                "total": sum((x["quantity"] * x["unit_price"] for x in lines), Decimal(0)),
            }
        )
    return out


def _u1(o: dict[str, Any], path: Path) -> None:
    styles = getSampleStyleSheet()
    head = [
        ["Our ref.", "Customer", "Raised", "Ex-works", "Prices in"],
        [o["ref"], o["buyer"], f"{o['ordered']:%d %b %Y}", f"{o['delivery']:%d %b %Y}", o["currency"]],
    ]
    rows = [["#", "Style code", "Shade", "Size", "Pieces", "Rate", "Value"]] + [
        [
            str(k + 1),
            x["sku_code"],
            x["color"],
            x["size"],
            f"{x['quantity']:,}",
            f"{x['unit_price']:.2f}",
            f"{x['quantity'] * x['unit_price']:,.2f}",
        ]
        for k, x in enumerate(o["lines"])
    ]
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8)])
    first, second = Table(head, hAlign="LEFT"), Table(rows, hAlign="LEFT")
    first.setStyle(grid)
    second.setStyle(grid)
    body = [
        Paragraph(NOTICE, styles["Italic"]),
        Paragraph("Purchase Order (garments)", styles["Title"]),
        first,
        Spacer(1, 12),
        second,
        Spacer(1, 8),
        Paragraph(f"Total value: {o['currency']} {o['total']:,.2f}", styles["BodyText"]),
    ]
    SimpleDocTemplate(str(path), pagesize=A4, invariant=1).build(body)


def _u2(o: dict[str, Any], path: Path) -> None:
    items = [
        f"- {x['quantity']} pcs of {x['sku_code']} ({x['color']}, size {x['size']}) at {x['unit_price']:.2f} each"
        for x in o["lines"]
    ]
    text = [
        NOTICE,
        "",
        "ORDER TO SUPPLIER",
        "",
        f"Our reference {o['ref']}, sent by {o['buyer']} on {o['ordered']:%d/%m/%Y}.",
        f"Please confirm this purchase order. The goods are needed in our warehouse by {o['delivery']:%d/%m/%Y}.",
        f"All prices are in {o['currency']}.",
        "",
        "Items:",
        *items,
        "",
        f"Order value {o['total']:,.2f} {o['currency']}",
    ]
    path.write_text("\n".join(text) + "\n", encoding="utf-8")


def _u3(o: dict[str, Any], path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Order"
    for row in [
        [NOTICE],
        ["Buyer purchase order"],
        ["Reference", o["ref"], "", "Client", o["buyer"]],
        ["Dated", f"{o['ordered']:%d.%m.%Y}", "", "Wanted by", f"{o['delivery']:%d.%m.%Y}"],
        ["Ccy", o["currency"]],
        [],
        ["Article no.", "Description", "Qty (pcs)", "Price/pc", "Line value"],
        *[
            [
                x["sku_code"],
                f"{x['color']} / {x['size']}",
                eu(x["quantity"], 0),
                eu(x["unit_price"]),
                eu(x["quantity"] * x["unit_price"]),
            ]
            for x in o["lines"]
        ],
        [],
        ["Sum", "", "", "", eu(o["total"])],
    ]:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    path.write_bytes(buffer.getvalue())


def _u4(o: dict[str, Any], path: Path) -> None:
    rows = [["Qty", "Size", "Colour", "Code", "Unit cost"]] + [
        [str(x["quantity"]), x["size"], x["color"], x["sku_code"], f"{x['unit_price']:.2f}"]
        for x in o["lines"]
    ]
    info = [
        f"Order #  {o['ref']}",
        f"Bill to  {o['buyer']}",
        f"PO date  {o['ordered']:%m/%d/%Y}",
        f"Need by  {o['delivery']:%m/%d/%Y}",
        f"Curr.  {o['currency']}",
    ]
    font, small = ImageFont.load_default(30), ImageFont.load_default(24)
    image = Image.new("L", (1500, 460 + 46 * (len(info) + len(rows))), 255)
    draw = ImageDraw.Draw(image)
    draw.text((60, 40), NOTICE, font=small, fill=90)
    draw.text((60, 100), "PURCHASE ORDER", font=font, fill=0)
    y = 170
    for line in info:
        draw.text((60, y), line, font=small, fill=20)
        y += 46
    y += 30
    for row in rows:
        for k, cell in enumerate(row):
            draw.text((60 + k * 276, y), cell, font=small, fill=20)
        y += 46
    draw.text((60, y + 20), f"Amount due {o['total']:,.2f}", font=small, fill=20)
    image.save(path)


WRITE = {"U1": _u1, "U2": _u2, "U3": _u3, "U4": _u4}


def write_unseen(out: Path, seed: int, n: int) -> list[dict[str, Any]]:
    """Write n purchase orders, the layouts in turn, and return their ground truth in the field names of the
    original generator's truth file."""
    truth = []
    for i, o in enumerate(_orders(seed, n)):
        name = f"{seed}_{i + 1:03d}_{o['layout']}.{EXT[o['layout']]}"
        WRITE[o["layout"]](o, out / name)
        fields = {
            "buyer_po_ref": o["ref"],
            "buyer_name": o["buyer"],
            "order_date": o["ordered"].isoformat(),
            "delivery_date": o["delivery"].isoformat(),
            "currency": o["currency"],
            "total": f"{o['total']:.2f}",
        }
        for k, x in enumerate(o["lines"]):
            fields |= {
                f"lines.{k + 1}.{f}": f"{v:.2f}" if f == "unit_price" else str(v) for f, v in x.items()
            }
        truth.append(
            {"filename": name, "layout": o["layout"], "doc_type": "PURCHASE_ORDER", "fields": fields}
        )
    return truth
