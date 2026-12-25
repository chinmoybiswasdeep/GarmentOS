"""Simulate the factory's history and return plain rows keyed by table name.

Causes come before effects. Orders create material demand, suppliers deliver (sometimes late or
defective), a line can only start once material has arrived, and lateness follows from that chain.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .config import SynthConfig

Row = dict[str, object]
FACTORY = 1
D = Decimal

GARMENTS = {
    # category: (standard minutes, list price USD, knit fabric KG per piece, extra trims as (kind, qty per piece))
    "T-Shirt": (7, 2.9, 0.19, ()),
    "Polo Shirt": (13, 4.9, 0.26, (("BUTTON", 3),)),
    "Sweatpants": (17, 5.8, 0.48, (("ELASTIC", "0.80"), ("DRAWCORD", 1))),
    "Hoodie": (24, 7.0, 0.55, (("DRAWCORD", 1),)),
}
SEASON = {
    1: 1.15,
    2: 1.2,
    3: 1.1,
    4: 0.95,
    5: 0.9,
    6: 0.95,
    7: 1.15,
    8: 1.2,
    9: 1.05,
    10: 0.9,
    11: 0.8,
    12: 0.75,
}
COLORS = ["Black", "White", "Navy", "Grey", "Olive", "Red", "Sky", "Sand"]
SIZES = ["S", "M", "L", "XL"]
COUNTRIES = [
    ("Germany", "EUR"),
    ("United Kingdom", "GBP"),
    ("United States", "USD"),
    ("Spain", "EUR"),
    ("Canada", "USD"),
    ("Sweden", "EUR"),
    ("Netherlands", "EUR"),
]
FX = {"USD": D("1"), "EUR": D("1.08"), "GBP": D("1.26"), "BDT": D("0.0083")}
NAME_A = [
    "Norvane",
    "Halden",
    "Brixel",
    "Ostrava",
    "Calder",
    "Mirefield",
    "Tarnlow",
    "Velmora",
    "Quillon",
    "Ashbury",
    "Lindqvist",
    "Peregrin",
    "Soltane",
    "Drayton",
    "Winmere",
    "Kestrel",
]
NAME_B = {
    "buyer": ["Apparel", "Retail", "Outfitters", "Clothing", "Fashion House"],
    "supplier": ["Textiles", "Mills", "Trims", "Fabrics", "Packaging"],
}


def q(value: float | Decimal, places: str = "0.0001") -> Decimal:
    return D(str(value)).quantize(D(places), ROUND_HALF_UP)


def is_workday(day: date) -> bool:
    return day.weekday() != 4  # Friday is the weekly holiday


def next_workday(day: date) -> date:
    while not is_workday(day):
        day += timedelta(days=1)
    return day


def at(day: date, hour: int) -> datetime:
    return datetime.combine(day, time(hour), UTC)


@dataclass
class Dataset:
    config: SynthConfig
    history_start: date
    textileflow: dict[str, list[Row]] = field(default_factory=lambda: defaultdict(list))
    factorytrack: dict[str, list[Row]] = field(default_factory=lambda: defaultdict(list))
    labels: list[Row] = field(default_factory=list)

    def add(self, table: str, **row: object) -> Row:
        rows = self.textileflow[table]
        row = {"id": len(rows) + 1, **row}
        rows.append(row)
        return row

    def label(self, kind: str, entity_type: str, entity_id: object, detail: str) -> None:
        self.labels.append(
            {
                "id": len(self.labels) + 1,
                "anomaly": kind,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "detail": detail,
            }
        )


class Generator:
    def __init__(self, config: SynthConfig) -> None:
        self.c = config
        slots_per_day = config.lines * config.hours_per_day * config.line_load
        self.history_days = math.ceil(config.production_records / slots_per_day * 7 / 6) + 35
        self.start = config.as_of - timedelta(days=self.history_days)
        self.ds = Dataset(config, self.start)

    def rng(self, name: str) -> random.Random:
        """An independent stream per topic, so changing one part does not reshuffle the others."""
        return random.Random(f"{self.c.seed}:{name}")

    def run(self) -> Dataset:
        self._masters()
        self._orders()
        self._procurement()
        self._production()
        self._shipping()
        self._supplier_invoices()
        self._post_ledger()
        self._stock_counts()
        self._expenses()
        self._factorytrack()
        return self.ds

    # --- master data -----------------------------------------------------------------------------
    def _company(self, r: random.Random, kind: str, i: int) -> str:
        return f"{NAME_A[i % len(NAME_A)]} {r.choice(NAME_B[kind])} {i + 1:02d}"

    def _masters(self) -> None:
        ds, c, r = self.ds, self.c, self.rng("masters")
        ds.add(
            "factory",
            code="GOS-DEMO",
            name="GarmentOS Demo Factory (synthetic)",
            business_date=c.as_of,
            labour_cost_per_minute_usd=D("0.0550"),
            overhead_rate=D("0.1200"),
            timezone="Asia/Dhaka",
        )
        for currency, rate in FX.items():
            ds.textileflow["fx_rate"].append(
                {"currency": currency, "usd_per_unit": rate, "source": "synthetic fixed demo rate"}
            )
        for i in range(c.buyers):
            country, currency = r.choice(COUNTRIES)
            ds.add(
                "buyer",
                factory_id=FACTORY,
                code=f"BUY-{i + 1:03d}",
                name=self._company(r, "buyer", i),
                country=country,
                currency=currency,
                payment_terms_days=r.choice([30, 45, 60, 90]),
                contact_email=f"orders@buyer{i + 1:03d}.example",
            )

        kinds = ["FABRIC"] * (c.materials // 2)
        trims = ["THREAD", "BUTTON", "ELASTIC", "DRAWCORD", "LABEL", "POLYBAG", "CARTON"]
        kinds += [trims[i % len(trims)] for i in range(c.materials - len(kinds))]
        # (price range USD per unit, unit, name). Units are explicit and never converted implicitly.
        trim_info = {
            "THREAD": (0.0009, 0.0015, "M", "Sewing thread"),
            "BUTTON": (0.01, 0.03, "PCS", "Button"),
            "ELASTIC": (0.05, 0.09, "M", "Waistband elastic"),
            "DRAWCORD": (0.03, 0.07, "PCS", "Drawcord"),
            "LABEL": (0.015, 0.04, "PCS", "Woven label"),
            "POLYBAG": (0.02, 0.05, "PCS", "Polybag"),
            "CARTON": (0.6, 1.1, "CTN", "Export carton"),
        }
        knits = [
            "Cotton single jersey",
            "Cotton pique",
            "Cotton-poly fleece",
            "Cotton French terry",
            "CVC jersey",
        ]
        self.by_kind: dict[str, list[Row]] = defaultdict(list)
        for i, kind in enumerate(kinds):
            if kind == "FABRIC":
                uom, cost, key = "KG", r.uniform(3.4, 5.6), "FABRIC"
                name = r.choice(knits)
            else:
                low, high, uom, name = trim_info[kind]
                cost, key = r.uniform(low, high), kind
            m = ds.add(
                "material",
                factory_id=FACTORY,
                code=f"MAT-{i + 1:03d}",
                name=f"{name} {i + 1:03d}",
                category="FABRIC"
                if kind == "FABRIC"
                else "PACKAGING"
                if kind in ("POLYBAG", "CARTON")
                else "TRIM",
                uom=uom,
                standard_cost_usd=q(cost),
                safety_stock=D(0),
            )
            self.by_kind[key].append(m)

        self.supplier_traits: dict[int, tuple[float, float]] = {}  # latent; never exported
        categories = ["FABRIC", "FABRIC", "TRIM", "PACKAGING"]
        for i in range(c.suppliers):
            country = r.choice(["Bangladesh", "Bangladesh", "China", "India", "Vietnam"])
            s = ds.add(
                "supplier",
                factory_id=FACTORY,
                code=f"SUP-{i + 1:03d}",
                name=self._company(r, "supplier", i),
                country=country,
                category=categories[i % 4],
            )
            self.supplier_traits[s["id"]] = (r.uniform(0.4, 1.8), r.uniform(0.3, 1.9))
        self.quotes: dict[int, list[Row]] = {}
        for m in ds.textileflow["material"]:
            eligible = [s for s in ds.textileflow["supplier"] if s["category"] == m["category"]]
            chosen = r.sample(eligible, min(len(eligible), r.randint(2, 4)))
            self.quotes[m["id"]] = [
                ds.add(
                    "supplier_quotation",
                    factory_id=FACTORY,
                    supplier_id=s["id"],
                    material_id=m["id"],
                    unit_price=q(float(m["standard_cost_usd"]) * r.uniform(0.94, 1.1)),
                    currency="USD",
                    lead_time_days=r.randint(7, 14) if s["country"] == "Bangladesh" else r.randint(14, 24),
                    min_order_qty=D(r.choice([100, 200, 500])),
                    valid_until=c.as_of + timedelta(days=r.randint(-20, 120)),
                )
                for s in chosen
            ]

        self.bom: dict[int, list[tuple[int, Decimal]]] = {}
        self.skus: dict[int, list[Row]] = {}
        variants = [(color, size) for color in COLORS for size in SIZES]
        for i in range(c.products):
            category = list(GARMENTS)[i % len(GARMENTS)]  # every garment type is represented
            smv, price, usage, extras = GARMENTS[category]
            fabric = r.choice(self.by_kind["FABRIC"])
            p = ds.add(
                "product",
                factory_id=FACTORY,
                code=f"ST-{i + 1:04d}",
                name=f"{category} {i + 1:04d}",
                category=category,
                standard_minutes=q(smv * r.uniform(0.88, 1.12), "0.01"),
                list_price_usd=q(price * r.uniform(0.9, 1.15), "0.01"),
                specification={
                    "fabric": fabric["name"],
                    "gsm": r.randrange(140, 340, 10),
                    "seam_allowance_mm": 10,
                    "stitches_per_inch": r.choice([10, 11, 12]),
                },
            )
            parts = [
                (fabric, q(usage * r.uniform(0.93, 1.07), "0.000001"), D("0.0500")),
                (r.choice(self.by_kind["THREAD"]), D(r.randrange(90, 260, 10)), D("0.0300")),
                (r.choice(self.by_kind["LABEL"]), D(1), D("0.0200")),
                (r.choice(self.by_kind["POLYBAG"]), D(1), D("0.0100")),
                (r.choice(self.by_kind["CARTON"]), D("0.025"), D("0.0100")),
            ]
            for kind, per_piece in extras:
                parts.append((r.choice(self.by_kind[kind]), D(per_piece), D("0.0200")))
            for m, qty, waste in parts:
                ds.add(
                    "bom_item", product_id=p["id"], material_id=m["id"], qty_per_unit=qty, wastage_rate=waste
                )
            self.bom[p["id"]] = [(m["id"], qty * (1 + waste)) for m, qty, waste in parts]
            self.skus[p["id"]] = [
                ds.add(
                    "sku",
                    factory_id=FACTORY,
                    product_id=p["id"],
                    color=color,
                    size=size,
                    code=f"{p['code']}-{color[:3].upper()}-{size}",
                )
                for color, size in sorted(r.sample(variants, min(len(variants), c.skus_per_product)))
            ]
        for i in range(c.lines):
            ds.add(
                "production_line",
                factory_id=FACTORY,
                code=f"LINE-{i + 1:02d}",
                name=f"Sewing line {i + 1}",
                operators=r.randrange(52, 72, 2),
                hours_per_day=c.hours_per_day,
            )

    # --- demand ----------------------------------------------------------------------------------
    def _orders(self) -> None:
        ds, c, r = self.ds, self.c, self.rng("orders")
        days = [self.start + timedelta(days=i) for i in range(self.history_days)]
        dates = sorted(r.choices(days, [SEASON[d.month] for d in days], k=c.orders))
        # Orders placed in the last 40 days have mostly not reached a line, so spread the hours over the rest.
        reaching = c.orders * (1 - 40 / self.history_days)
        mean_hours = c.production_records / reaching
        raw = [r.lognormvariate(0, 0.5) for _ in dates]
        scale = mean_hours / (sum(raw) / len(raw))
        weights = [r.uniform(0.4, 2.0) for _ in ds.textileflow["buyer"]]
        favourites = {
            b["id"]: r.sample(ds.textileflow["product"], min(c.products, 12)) for b in ds.textileflow["buyer"]
        }
        self.order_product: dict[int, Row] = {}
        self.order_lines: dict[int, list[Row]] = {}
        for i, order_date in enumerate(dates):
            buyer = r.choices(ds.textileflow["buyer"], weights)[0]
            product = r.choice(favourites[buyer["id"]])
            total = max(60, int(raw[i] * scale * 62 * 60 * 0.56 / float(product["standard_minutes"])))
            delivery = order_date + timedelta(days=r.randint(48, 90))
            order = ds.add(
                "sales_order",
                factory_id=FACTORY,
                order_no=f"PO-{1001 + i}",
                buyer_id=buyer["id"],
                buyer_po_ref=f"{buyer['code'][4:]}/{order_date:%y%m}/{i + 1:05d}",
                status="APPROVED",
                currency=buyer["currency"],
                order_date=order_date,
                delivery_date=delivery,
                shipped_date=None,
                version=1,
                source_document_id=None,
            )
            skus = sorted(
                r.sample(self.skus[product["id"]], r.randint(1, min(4, c.skus_per_product))),
                key=lambda s: s["id"],
            )
            shares = [r.uniform(0.5, 1.5) for _ in skus]
            price = q(
                product["list_price_usd"] * D(str(r.uniform(0.94, 1.06))) / FX[buyer["currency"]], "0.01"
            )
            self.order_product[order["id"]] = product
            self.order_lines[order["id"]] = [
                ds.add(
                    "sales_order_line",
                    order_id=order["id"],
                    line_no=n + 1,
                    sku_id=sku["id"],
                    quantity=max(10, round(total * share / sum(shares))),
                    unit_price=price,
                    delivery_date=delivery,
                )
                for n, (sku, share) in enumerate(zip(skus, shares, strict=True))
            ]

    def order_qty(self, order_id: int) -> int:
        return sum(line["quantity"] for line in self.order_lines[order_id])

    # --- supply ----------------------------------------------------------------------------------
    def _receive(
        self, r, material_id: int, needed: Decimal, order_date: date, reason: str
    ) -> tuple[Decimal, date]:
        """Buy one material once. Returns the accepted quantity and the day it arrived."""
        ds, rates = self.ds, self.c.anomalies
        quote = r.choices(
            self.quotes[material_id], [1 / float(x["unit_price"]) for x in self.quotes[material_id]]
        )[0]
        delay_trait, defect_trait = self.supplier_traits[quote["supplier_id"]]
        quantity = q(max(needed, quote["min_order_qty"]), "1") + 1
        expected = order_date + timedelta(days=quote["lead_time_days"])
        po = ds.add(
            "supplier_po",
            factory_id=FACTORY,
            po_no=f"SPO-{len(ds.textileflow['supplier_po']) + 10001}",
            supplier_id=quote["supplier_id"],
            status="OPEN",
            currency="USD",
            order_date=order_date,
            expected_date=expected,
        )
        line = ds.add(
            "supplier_po_line",
            supplier_po_id=po["id"],
            material_id=material_id,
            quantity=quantity,
            unit_price=quote["unit_price"],
        )
        slip = r.choice([-1, 0, 0, 0, 1, 2])
        if r.random() < rates.supplier_delay * delay_trait:
            slip = r.randint(7, 24)
            ds.label("supplier_delay", "supplier_po", po["id"], f"{slip} days late ({reason})")
        reject = r.uniform(0, 0.012) * defect_trait
        fabric = ds.textileflow["material"][material_id - 1]["category"] == "FABRIC"
        defect = (
            fabric and r.random() < rates.fabric_defect * 2 * defect_trait
        )  # half of purchases are fabric
        if defect:
            reject = r.uniform(0.08, 0.3)
        received = next_workday(expected + timedelta(days=slip))
        rejected = q(quantity * D(str(reject)), "1")
        if received <= self.c.as_of:
            po["status"] = "RECEIVED"
            grn_id = len(ds.textileflow["goods_receipt"]) + 1
            ds.add(
                "goods_receipt",
                factory_id=FACTORY,
                grn_no=f"GRN-{grn_id + 20000}",
                supplier_po_line_id=line["id"],
                batch_no=f"B{received:%y%m%d}-{grn_id:05d}",
                received_date=received,
                qty_received=quantity,
                qty_accepted=quantity - rejected,
                qty_rejected=rejected,
            )
            if defect:
                ds.label("fabric_defect", "goods_receipt", grn_id, f"{reject:.1%} rejected on receipt")
        return quantity - rejected, received

    def _procurement(self) -> None:
        """Buy per material every two weeks for the orders placed in that window.

        ``ready`` never moves backwards for a material. So when a window's orders may start, every
        receipt that they or earlier orders draw on has arrived, and stock cannot go negative.
        """
        r, c = self.rng("procurement"), self.c
        self.required: dict[int, dict[int, Decimal]] = {}
        demand: dict[tuple[int, int], Decimal] = defaultdict(D)
        window: dict[int, int] = {}
        for order in self.ds.textileflow["sales_order"]:
            bucket = (order["order_date"] - self.start).days // c.replenishment_days
            window[order["id"]] = bucket
            qty = self.order_qty(order["id"])
            need = {
                m: q(qty * per * D("1.03"), "0.01")
                for m, per in self.bom[self.order_product[order["id"]]["id"]]
            }
            self.required[order["id"]] = need
            for m, amount in need.items():
                demand[bucket, m] += amount
        totals: dict[int, Decimal] = defaultdict(D)
        for (_, m), amount in demand.items():
            totals[m] += amount
        # The first purchase of each material also builds a buffer that no order is promised. Some buffers are
        # generous and some thin, so some materials are short today and others are not.
        buffer: dict[int, Decimal] = {}
        for m in self.ds.textileflow["material"]:
            m["safety_stock"] = q(totals[m["id"]] / self.history_days * 5, "1")
            buffer[m["id"]] = q(m["safety_stock"] * D(str(r.uniform(0.1, 2.0))), "1")
        spare: dict[int, Decimal] = defaultdict(D)
        ready: dict[int, date] = defaultdict(lambda: self.start)
        ready_at: dict[tuple[int, int], date] = {}
        for (bucket, m), needed in sorted(demand.items()):
            buy_on = next_workday(self.start + timedelta(days=(bucket + 1) * c.replenishment_days))
            needed += buffer.pop(m, D(0))
            short = needed - spare[m]
            reason = "planned"
            while short > 0 and buy_on <= c.as_of:
                accepted, received = self._receive(r, m, short * D("1.04"), buy_on, reason)
                spare[m] += accepted
                ready[m] = max(ready[m], received)
                short, buy_on, reason = (
                    needed - spare[m],
                    next_workday(received + timedelta(days=1)),
                    "replacement",
                )
            if short > 0:
                ready[m] = date.max
            spare[m] -= needed
            ready_at[bucket, m] = ready[m]
        self.material_ready = {
            o["id"]: max(ready_at[window[o["id"]], m] for m in self.required[o["id"]])
            for o in self.ds.textileflow["sales_order"]
        }

    # --- production ------------------------------------------------------------------------------
    def _production(self) -> None:
        ds, c, r = self.ds, self.c, self.rng("production")
        lines = ds.textileflow["production_line"]
        skill = {line["id"]: r.uniform(0.58, 0.7) for line in lines}
        free = {line["id"]: (next_workday(self.start), 0) for line in lines}
        self.started: dict[int, date] = {}
        self.finished: dict[int, date] = {}
        self.output: dict[int, dict[date, tuple[int, int]]] = {}  # order -> day -> (good, defect)
        queue = sorted(ds.textileflow["sales_order"], key=lambda o: (self.material_ready[o["id"]], o["id"]))
        for order in queue:
            oid, ready = order["id"], self.material_ready[order["id"]]
            if ready >= c.as_of:
                continue
            line = min(lines, key=lambda x: (max(free[x["id"]], (ready + timedelta(days=1), 0)), x["id"]))
            day, hour = max(free[line["id"]], (next_workday(ready + timedelta(days=1)), 0))
            rate = (
                line["operators"]
                * 60
                * skill[line["id"]]
                / float(self.order_product[oid]["standard_minutes"])
            )
            left, days = self.order_qty(oid), {}
            while left > 0 and day <= c.as_of:
                down = 0
                record_id = len(ds.textileflow["production_record"]) + 1
                if r.random() < c.anomalies.machine_downtime:
                    down = r.randint(15, 55)
                    ds.label("machine_downtime", "production_record", record_id, f"{down} minutes lost")
                made = max(1, int(rate * (60 - down) / 60 * r.uniform(0.9, 1.08)))
                defect_rate = r.uniform(0.004, 0.026)
                if r.random() < c.anomalies.production_loss:
                    defect_rate = r.uniform(0.12, 0.3)
                    ds.label(
                        "production_loss", "production_record", record_id, f"{defect_rate:.1%} defective"
                    )
                good = min(left, max(1, round(made * (1 - defect_rate))))
                defect = round(good * defect_rate / (1 - defect_rate))
                ds.add(
                    "production_record",
                    factory_id=FACTORY,
                    line_id=line["id"],
                    order_id=oid,
                    work_date=day,
                    hour_slot=hour,
                    qty_good=good,
                    qty_defect=defect,
                    labour_minutes=line["operators"] * 60,
                    downtime_minutes=down,
                )
                so_far = days.get(day, (0, 0))
                days[day] = (so_far[0] + good, so_far[1] + defect)
                left -= good
                hour += 1
                if hour == c.hours_per_day:
                    day, hour = next_workday(day + timedelta(days=1)), 0
            free[line["id"]] = (day, hour)
            if days:
                self.started[oid], self.output[oid] = min(days), days
                if left <= 0:
                    self.finished[oid] = max(days)

    # --- completion, sales invoices and status ---------------------------------------------------
    def _shipping(self) -> None:
        ds, c, r = self.ds, self.c, self.rng("shipping")
        for order in ds.textileflow["sales_order"]:
            oid = order["id"]
            approved = order["order_date"] + timedelta(days=r.randint(1, 3))
            steps: list[tuple[str, date, str]] = [
                ("DRAFT", order["order_date"], "Order entered"),
                ("VALIDATION_REQUIRED", order["order_date"], "Submitted for validation"),
                ("APPROVAL_PENDING", order["order_date"], "Validated against catalogue"),
                ("APPROVED", approved, "Approved"),
                ("MATERIAL_PENDING", approved, "Material requirement created"),
            ]
            if (ready := self.material_ready[oid]) < date.max:
                steps.append(("PRODUCTION_READY", max(approved, ready), "All materials received"))
            if oid in self.started:
                steps.append(("IN_PRODUCTION", max(approved, self.started[oid]), "Released to line"))
            if oid in self.finished:
                qc = next_workday(self.finished[oid] + timedelta(days=1))
                pack = next_workday(qc + timedelta(days=1))
                done = next_workday(pack + timedelta(days=1))
                shipped = next_workday(done + timedelta(days=r.randint(1, 4)))
                paid = shipped + timedelta(days=r.randint(20, 50))
                steps += [
                    ("QUALITY_CONTROL", qc, "Production finished"),
                    ("PACKAGING", pack, "Final inspection passed"),
                    ("READY_TO_SHIP", done, "Packed"),
                    ("SHIPPED", shipped, "Dispatched"),
                    ("COMPLETED", paid, "Order closed"),
                ]
            previous = None
            for status, day, reason in steps:
                if day > c.as_of:
                    break
                ds.add(
                    "order_status_history",
                    order_id=oid,
                    from_status=previous,
                    to_status=status,
                    user_id=None,
                    reason=f"{reason} (synthetic history)",
                    at=at(day, 9),
                )
                order["status"] = previous = status
                if status == "SHIPPED":
                    order["shipped_date"] = day
                    self._sales_invoice(order, day)
            if order["shipped_date"] and order["shipped_date"] > order["delivery_date"]:
                late = (order["shipped_date"] - order["delivery_date"]).days
                ds.label("delayed_order", "sales_order", oid, f"shipped {late} days late")

    def _sales_invoice(self, order: Row, day: date) -> None:
        lines = self.order_lines[order["id"]]
        terms = self.ds.textileflow["buyer"][order["buyer_id"] - 1]["payment_terms_days"]
        invoice = self.ds.add(
            "invoice",
            factory_id=FACTORY,
            invoice_no=f"INV-{order['order_no'][3:]}",
            kind="SALES",
            order_id=order["id"],
            supplier_po_id=None,
            currency=order["currency"],
            issue_date=day,
            due_date=day + timedelta(days=terms),
            total=sum((x["quantity"] * x["unit_price"] for x in lines), D(0)),
        )
        for x in lines:
            self.ds.add(
                "invoice_line",
                invoice_id=invoice["id"],
                description="Garments",
                material_id=None,
                sku_id=x["sku_id"],
                quantity=D(x["quantity"]),
                unit_price=x["unit_price"],
                amount=x["quantity"] * x["unit_price"],
            )

    def _supplier_invoices(self) -> None:
        """Suppliers bill what was accepted, unless an anomaly is injected."""
        ds, c, r = self.ds, self.c, self.rng("supplier_invoices")
        rates = c.anomalies
        po_lines, pos = ds.textileflow["supplier_po_line"], ds.textileflow["supplier_po"]
        for grn in list(ds.textileflow["goods_receipt"]):
            line = po_lines[grn["supplier_po_line_id"] - 1]
            po = pos[line["supplier_po_id"] - 1]
            issued = grn["received_date"] + timedelta(days=r.randint(0, 6))
            if issued > c.as_of:
                continue
            quantity, price, extra, kind, note = grn["qty_accepted"], line["unit_price"], None, None, ""
            roll = r.random()
            if roll < rates.invoice_quantity:
                quantity, kind = q(quantity * D(str(r.uniform(1.03, 1.2))), "1") + 1, "invoice_quantity"
                note = f"billed {quantity}, accepted {grn['qty_accepted']}"
            elif (roll := roll - rates.invoice_quantity) < rates.invoice_price:
                price, kind = q(price * D(str(r.uniform(1.04, 1.15)))) + D("0.0001"), "invoice_price"
                note = f"billed at {price}, ordered at {line['unit_price']}"
            elif roll - rates.invoice_price < rates.unsupported_charge:
                extra, kind = q(r.uniform(40, 400), "0.01"), "unsupported_charge"
                note = f"charge of {extra} not on the order"
            copies = 2 if r.random() < rates.duplicate_invoice else 1
            for copy in range(copies):
                day = min(c.as_of, issued + timedelta(days=copy * r.randint(5, 20)))
                goods = q(quantity * price, "0.01")
                invoice = ds.add(
                    "invoice",
                    factory_id=FACTORY,
                    invoice_no=f"SI-{po['po_no'][4:]}",
                    kind="SUPPLIER",
                    order_id=None,
                    supplier_po_id=po["id"],
                    currency="USD",
                    issue_date=day,
                    due_date=day + timedelta(days=30),
                    total=goods + (extra or 0),
                )
                ds.add(
                    "invoice_line",
                    invoice_id=invoice["id"],
                    description="Material supply",
                    material_id=line["material_id"],
                    sku_id=None,
                    quantity=quantity,
                    unit_price=price,
                    amount=goods,
                )
                if extra:
                    ds.add(
                        "invoice_line",
                        invoice_id=invoice["id"],
                        description="Handling surcharge",
                        material_id=None,
                        sku_id=None,
                        quantity=D(1),
                        unit_price=extra,
                        amount=extra,
                    )
                if kind:
                    ds.label(kind, "invoice", invoice["id"], note)
                if copy:
                    ds.label(
                        "duplicate_invoice", "invoice", invoice["id"], f"repeats {invoice['invoice_no']}"
                    )

    # --- inventory ledger ------------------------------------------------------------------------
    def _post_ledger(self) -> None:
        """Collect every stock movement, then number them in time order."""
        ds, moves = self.ds, []
        materials, po_lines = ds.textileflow["material"], ds.textileflow["supplier_po_line"]

        def move(when, item, location, kind, quantity, uom, cost, ref, ref_id, batch=None, reason=None):
            if quantity:
                moves.append(
                    (when, len(moves), item, location, kind, quantity, uom, cost, ref, ref_id, batch, reason)
                )

        for g in ds.textileflow["goods_receipt"]:
            line = po_lines[g["supplier_po_line_id"] - 1]
            item, uom = ("material_id", line["material_id"]), materials[line["material_id"] - 1]["uom"]
            common = (uom, line["unit_price"], "goods_receipt", g["id"], g["batch_no"])
            move(at(g["received_date"], 6), item, "RAW", "RECEIPT", g["qty_accepted"], *common)
            move(at(g["received_date"], 6), item, "QUARANTINE", "RECEIPT", g["qty_rejected"], *common)

        surplus: dict[tuple[date, int], Decimal] = defaultdict(D)
        for oid, days in self.output.items():
            product = self.order_product[oid]
            used: dict[int, Decimal] = defaultdict(D)
            open_lines = [[x["sku_id"], x["quantity"]] for x in self.order_lines[oid]]
            unit_cost = q(
                sum((per * materials[m - 1]["standard_cost_usd"] for m, per in self.bom[product["id"]]), D(0))
            )
            for day, (good, defect) in sorted(days.items()):
                for m, per in self.bom[product["id"]]:
                    # Capped at what was bought for this order, so the ledger can never go negative.
                    amount = min(q((good + defect) * per, "0.01"), self.required[oid][m] - used[m])
                    used[m] += amount
                    row = (materials[m - 1]["uom"], materials[m - 1]["standard_cost_usd"], "sales_order", oid)
                    move(at(day, 17), ("material_id", m), "WIP", "CONSUME", -amount, *row)
                while good > 0:
                    sku_id, left = open_lines[0]
                    take = min(good, left)
                    move(
                        at(day, 18),
                        ("sku_id", sku_id),
                        "FINISHED",
                        "PRODUCE",
                        D(take),
                        "PCS",
                        unit_cost,
                        "sales_order",
                        oid,
                    )
                    good -= take
                    open_lines[0][1] -= take
                    if open_lines[0][1] == 0:
                        open_lines.pop(0)
            for m, _ in self.bom[product["id"]]:
                # One issue at the start: exact usage once finished, the full allowance while still running.
                issued = used[m] if oid in self.finished else self.required[oid][m]
                row = (materials[m - 1]["uom"], materials[m - 1]["standard_cost_usd"], "sales_order", oid)
                move(at(self.started[oid], 7), ("material_id", m), "RAW", "ISSUE", -issued, *row)
                move(at(self.started[oid], 7), ("material_id", m), "WIP", "ISSUE", issued, *row)
                if oid in self.finished:
                    month_end = (self.finished[oid].replace(day=1) + timedelta(days=32)).replace(day=1)
                    surplus[month_end, m] += self.required[oid][m] - used[m]
            shipped = ds.textileflow["sales_order"][oid - 1]["shipped_date"]
            if shipped:
                for x in self.order_lines[oid]:
                    move(
                        at(shipped, 12),
                        ("sku_id", x["sku_id"]),
                        "FINISHED",
                        "SHIP",
                        -D(x["quantity"]),
                        "PCS",
                        unit_cost,
                        "sales_order",
                        oid,
                    )

        # Allowance bought for finished orders but never issued. Nothing else draws on it, so selling it is safe.
        for (day, m), quantity in surplus.items():
            if day <= self.c.as_of:
                move(
                    at(day, 1),
                    ("material_id", m),
                    "RAW",
                    "ADJUST",
                    -quantity,
                    materials[m - 1]["uom"],
                    materials[m - 1]["standard_cost_usd"],
                    "stock_lot_sale",
                    None,
                    None,
                    "Surplus from finished orders sold as stock lot",
                )

        for when, _, (
            column,
            item_id,
        ), location, kind, quantity, uom, cost, ref, ref_id, batch, reason in sorted(moves):
            n = len(ds.textileflow["inventory_movement"]) + 1
            ds.add(
                "inventory_movement",
                factory_id=FACTORY,
                material_id=item_id if column == "material_id" else None,
                sku_id=item_id if column == "sku_id" else None,
                location=location,
                movement_type=kind,
                quantity=quantity,
                uom=uom,
                unit_cost_usd=cost,
                batch_no=batch,
                ref_type=ref,
                ref_id=ref_id,
                reason=reason,
                source_system="synthetic",
                idempotency_key=f"synthetic:{n}",
                created_by=None,
                occurred_at=when,
            )

    def _stock_counts(self) -> None:
        """Month-end physical counts. An injected discrepancy makes the count disagree with the ledger."""
        ds, r = self.ds, self.rng("stock_counts")
        moves = [
            m for m in ds.textileflow["inventory_movement"] if m["material_id"] and m["location"] == "RAW"
        ]
        balance: dict[int, Decimal] = defaultdict(D)
        i, month = 0, (self.start.replace(day=1) + timedelta(days=62)).replace(day=1)
        while month <= self.c.as_of:
            when = at(month, 0)
            while i < len(moves) and moves[i]["occurred_at"] < when:
                balance[moves[i]["material_id"]] += moves[i]["quantity"]
                i += 1
            for m in ds.textileflow["material"]:
                book = balance[m["id"]]
                counted = book
                if book > 0 and r.random() < self.c.anomalies.inventory_discrepancy:
                    counted = max(
                        D(0), q(book * D(str(1 + r.choice([-1, -1, 1]) * r.uniform(0.03, 0.18))), "0.01")
                    )
                row = ds.add(
                    "stock_count",
                    factory_id=FACTORY,
                    material_id=m["id"],
                    location="RAW",
                    counted_qty=counted,
                    counted_at=when,
                    counted_by=None,
                )
                if counted != book:
                    ds.label(
                        "inventory_discrepancy", "stock_count", row["id"], f"counted {counted}, ledger {book}"
                    )
            month = (month + timedelta(days=32)).replace(day=1)

    def _expenses(self) -> None:
        r = self.rng("expenses")
        month = self.start.replace(day=1)
        base = {
            "Electricity": 95_000,
            "Gas and boiler": 60_000,
            "Inland transport": 42_000,
            "Rent": 120_000,
            "Administration": 150_000,
            "Maintenance": 35_000,
        }
        while month <= self.c.as_of:
            for category, per_line in base.items():
                self.ds.add(
                    "operational_expense",
                    factory_id=FACTORY,
                    month=month,
                    category=category,
                    currency="BDT",
                    amount=q(per_line * self.c.lines * r.uniform(0.9, 1.12), "1"),
                )
            month = (month + timedelta(days=32)).replace(day=1)

    # --- physical operations: FactoryTrack will own these ------------------------------------------
    def _factorytrack(self) -> None:
        ds, c, r = self.ds, self.c, self.rng("factorytrack")
        ft = ds.factorytrack
        zones = [
            "Raw material warehouse",
            "Fabric inspection",
            "Cutting",
            "Sewing",
            "Finishing",
            "Quality control",
            "Packaging",
            "Finished goods warehouse",
            "Dispatch",
            "Charging",
        ]
        for i in range(c.stations):
            ft["station"].append(
                {
                    "id": i + 1,
                    "code": f"STN-{i + 1:02d}",
                    "zone": zones[i % len(zones)],
                    "x_m": (i % len(zones)) * 18,
                    "y_m": 12 + 20 * (i // len(zones)),
                    "queue_limit": r.choice([4, 6, 8, 10]),
                }
            )
        kinds = ["RFID_READER", "QR_SCANNER", "MACHINE_SENSOR", "PRODUCTION_COUNTER", "GATE_READER"]
        for i in range(c.devices):
            ft["device"].append(
                {
                    "id": i + 1,
                    "code": f"DEV-{i + 1:02d}",
                    "kind": kinds[i % 5],
                    "station_id": i % c.stations + 1,
                    "simulated": True,
                }
            )
        for i in range(c.agvs):
            ft["agv"].append(
                {
                    "id": i + 1,
                    "code": f"AGV-{i + 1:02d}",
                    "capacity_kg": r.choice([300, 500]),
                    "battery_pct": r.randint(45, 100),
                    "station_id": c.stations,
                    "simulated": True,
                }
            )
        for m in ds.textileflow["inventory_movement"]:
            if m["location"] != "RAW":
                continue
            if r.random() < c.anomalies.missing_material_scan:
                ds.label(
                    "missing_material_scan", "inventory_movement", m["id"], "movement has no matching scan"
                )
                continue
            ft["material_scan"].append(
                {
                    "id": len(ft["material_scan"]) + 1,
                    "movement_id": m["id"],
                    "device_id": 1 if m["movement_type"] == "RECEIPT" else min(2, c.devices),
                    "scanned_at": m["occurred_at"] + timedelta(minutes=r.randint(0, 25)),
                }
            )
        for back in range(min(120, self.history_days)):
            day = c.as_of - timedelta(days=back)
            if not is_workday(day):
                continue
            congested = r.random() < c.anomalies.transport_congestion
            minutes = r.uniform(6, 9) * (r.uniform(2, 3.5) if congested else 1)
            ft["transport_day"].append(
                {
                    "id": len(ft["transport_day"]) + 1,
                    "day": day,
                    "tasks": r.randint(60, 110),
                    "mean_transport_minutes": round(minutes, 2),
                }
            )
            if congested:
                ds.label(
                    "transport_congestion",
                    "transport_day",
                    len(ft["transport_day"]),
                    f"mean {minutes:.1f} minutes",
                )
            for device in ft["device"]:
                offline = r.randint(20, 300) if r.random() < c.anomalies.device_failure else 0
                ft["device_day"].append(
                    {
                        "id": len(ft["device_day"]) + 1,
                        "device_id": device["id"],
                        "day": day,
                        "offline_minutes": offline,
                    }
                )
                if offline:
                    ds.label(
                        "device_failure", "device_day", len(ft["device_day"]), f"offline {offline} minutes"
                    )


def generate(config: SynthConfig) -> Dataset:
    return Generator(config).run()
