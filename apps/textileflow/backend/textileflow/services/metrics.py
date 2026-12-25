"""Dashboard metrics. Each one carries its own definition, so a number is never shown without its meaning."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from ..context import Context
from ..models import ApprovalStatus, DocStatus
from ..security import Perm, allowed

OPEN = "status NOT IN ('SHIPPED','COMPLETED','CANCELLED')"


@dataclass
class Metric:
    key: str
    label: str
    value: Decimal | int | None
    unit: str  # count, percent or usd
    definition: str
    calculation: str
    source: str
    time_range: str
    drilldown: str
    detail: str | None = None


@dataclass
class Dashboard:
    as_of: str
    demo_clock: bool
    metrics: list[Metric] = field(default_factory=list)
    status_counts: list[dict] = field(default_factory=list)
    delivery_by_month: list[dict] = field(default_factory=list)
    attention: list[dict] = field(default_factory=list)


MARGIN_SQL = """
WITH o AS (SELECT id, currency FROM sales_order WHERE factory_id=:f AND shipped_date > :from90 AND shipped_date <= :today),
rev AS (SELECT sum(l.quantity*l.unit_price*fx.usd_per_unit) v FROM o JOIN sales_order_line l ON l.order_id=o.id JOIN fx_rate fx ON fx.currency=o.currency),
mat AS (SELECT sum(-m.quantity*m.unit_cost_usd) v FROM inventory_movement m JOIN o ON o.id=m.ref_id
        WHERE m.ref_type='sales_order' AND m.movement_type='CONSUME'),
lab AS (SELECT sum(p.labour_minutes)*(SELECT labour_cost_per_minute_usd FROM factory WHERE id=:f) v FROM production_record p JOIN o ON o.id=p.order_id)
SELECT CASE WHEN rev.v > 0 THEN 100*(rev.v-(coalesce(mat.v,0)+coalesce(lab.v,0))*(1+(SELECT overhead_rate FROM factory WHERE id=:f)))/rev.v END FROM rev, mat, lab
"""
SHORTAGE_SQL = """
SELECT m.id, m.code, m.name, m.uom, m.safety_stock,
  coalesce(s.on_hand,0) on_hand, coalesce(r.reserved,0) reserved, coalesce(p.incoming,0) incoming, coalesce(d.demand,0) demand,
  greatest(0, coalesce(d.demand,0)+m.safety_stock-(coalesce(s.on_hand,0)-coalesce(r.reserved,0))-coalesce(p.incoming,0)) shortage
FROM material m
LEFT JOIN (SELECT material_id, sum(quantity) on_hand FROM inventory_movement WHERE factory_id=:f AND location='RAW' GROUP BY 1) s ON s.material_id=m.id
LEFT JOIN (SELECT material_id, sum(quantity) reserved FROM material_reservation WHERE factory_id=:f GROUP BY 1) r ON r.material_id=m.id
LEFT JOIN (SELECT l.material_id, sum(greatest(0, l.quantity - coalesce(g.received, 0))) incoming
           FROM supplier_po_line l JOIN supplier_po p ON p.id=l.supplier_po_id
           LEFT JOIN (SELECT supplier_po_line_id, sum(qty_received) received FROM goods_receipt GROUP BY 1) g
             ON g.supplier_po_line_id=l.id
           WHERE p.factory_id=:f AND p.status='OPEN' GROUP BY 1) p ON p.material_id=m.id
LEFT JOIN (SELECT b.material_id, sum(l.quantity*b.qty_per_unit*(1+b.wastage_rate)) demand
           FROM sales_order o JOIN sales_order_line l ON l.order_id=o.id JOIN sku k ON k.id=l.sku_id JOIN bom_item b ON b.product_id=k.product_id
           WHERE o.factory_id=:f AND o.status IN ('APPROVED','MATERIAL_PENDING','PRODUCTION_READY')
             AND NOT EXISTS (SELECT 1 FROM material_reservation x WHERE x.order_id=o.id) GROUP BY 1) d ON d.material_id=m.id
WHERE m.factory_id=:f ORDER BY shortage DESC, m.code
"""


def shortages(ctx: Context) -> list[dict]:
    return [dict(row) for row in ctx.db.execute(text(SHORTAGE_SQL), {"f": ctx.factory_id}).mappings()]


def dashboard(ctx: Context) -> Dashboard:
    today = ctx.today
    p = {
        "f": ctx.factory_id,
        "today": today,
        "from90": today - timedelta(days=90),
        "from30": today - timedelta(days=30),
        "in30": today + timedelta(days=30),
    }

    def one(sql: str) -> Any:
        return ctx.db.execute(text(sql), p).scalar()

    out = Dashboard(as_of=today.isoformat(), demo_clock=ctx.factory.business_date is not None)
    add = out.metrics.append
    add(
        Metric(
            "active_orders",
            "Active orders",
            one(f"SELECT count(*) FROM sales_order WHERE factory_id=:f AND {OPEN}"),
            "count",
            "Orders that are not shipped, completed or cancelled.",
            "count of orders",
            "sales_order",
            "Now",
            "/orders?view=open",
        )
    )
    add(
        Metric(
            "overdue",
            "Overdue orders",
            one(
                f"SELECT count(*) FROM sales_order WHERE factory_id=:f AND {OPEN} AND delivery_date < :today"
            ),
            "count",
            "Active orders whose delivery date has passed.",
            "count where delivery date is before today",
            "sales_order",
            "Now",
            "/orders?view=overdue",
        )
    )
    add(
        Metric(
            "on_time",
            "On-time shipment",
            one(
                "SELECT 100.0*avg((shipped_date<=delivery_date)::int) FROM sales_order WHERE factory_id=:f AND shipped_date>:from90 AND shipped_date<=:today"
            ),
            "percent",
            "Share of shipped orders that left on or before the delivery date.",
            "on-time orders / shipped orders",
            "sales_order",
            "Last 90 days",
            "/orders?view=shipped",
        )
    )
    if allowed(ctx.user.role, Perm.FINANCE_READ):
        add(
            Metric(
                "margin",
                "Gross margin",
                ctx.db.execute(text(MARGIN_SQL), p).scalar(),
                "percent",
                "Margin on shipped orders after material, labour and overhead.",
                "(revenue - (material + labour) x (1 + overhead rate)) / revenue, in USD at the configured rates",
                "sales_order, inventory_movement, production_record",
                "Shipped in the last 90 days",
                "/orders?view=shipped",
            )
        )
    add(
        Metric(
            "utilisation",
            "Line utilisation",
            one("""
        WITH days AS (SELECT count(*) n FROM generate_series(cast(:from30 AS date)+1, cast(:today AS date), '1 day') d WHERE extract(isodow FROM d)<>5)
        SELECT 100.0*(SELECT sum(1-r.downtime_minutes/60.0) FROM production_record r WHERE r.factory_id=:f AND r.work_date>:from30 AND r.work_date<=:today)
        /nullif((SELECT sum(hours_per_day) FROM production_line WHERE factory_id=:f)*(SELECT n FROM days),0)"""),
            "percent",
            "Share of available line hours spent producing.",
            "(hours recorded - downtime) / (lines x hours per day x working days, Friday off)",
            "production_record, production_line",
            "Last 30 days",
            "/orders?view=in_production",
        )
    )
    short = [r for r in shortages(ctx) if r["shortage"] > 0]
    add(
        Metric(
            "shortages",
            "Materials short",
            len(short),
            "count",
            "Materials that cannot cover orders waiting for stock plus safety stock.",
            "open demand + safety stock - (on hand - reserved) - still to arrive on open supplier orders, counted when above zero",
            "inventory_movement, material_reservation, supplier_po, bom_item",
            "Now",
            "/inventory?view=short",
        )
    )
    add(
        Metric(
            "rejection",
            "Receipt rejection",
            one(
                "SELECT 100.0*sum(qty_rejected/qty_received)/count(*) FROM goods_receipt WHERE factory_id=:f AND received_date>:from90 AND received_date<=:today"
            ),
            "percent",
            "Average share of each delivery rejected on arrival.",
            "mean of rejected / received per receipt",
            "goods_receipt",
            "Last 90 days",
            "/inventory?view=quarantine",
        )
    )
    pending = ctx.db.execute(
        text("SELECT count(*) FROM approval_request WHERE factory_id=:f AND status=:s"),
        {"f": ctx.factory_id, "s": ApprovalStatus.PENDING},
    ).scalar()
    review = ctx.db.execute(
        text("SELECT count(*) FROM document WHERE factory_id=:f AND status=:s"),
        {"f": ctx.factory_id, "s": DocStatus.NEEDS_REVIEW},
    ).scalar()
    add(
        Metric(
            "approvals",
            "Waiting for a decision",
            pending,
            "count",
            "Approval requests nobody has decided.",
            "count of pending requests",
            "approval_request",
            "Now",
            "/approvals",
            f"{review} document{'s' if review != 1 else ''} to review as well",
        )
    )
    out.status_counts = [
        dict(r)
        for r in ctx.db.execute(
            text(
                f"SELECT status, count(*) AS orders FROM sales_order WHERE factory_id=:f AND {OPEN} GROUP BY status"
            ),
            p,
        ).mappings()
    ]
    out.delivery_by_month = [
        dict(r)
        for r in ctx.db.execute(
            text("""
        SELECT to_char(date_trunc('month', shipped_date),'YYYY-MM') AS month, count(*) FILTER (WHERE shipped_date<=delivery_date) AS on_time,
        count(*) FILTER (WHERE shipped_date>delivery_date) AS late FROM sales_order
        WHERE factory_id=:f AND shipped_date > cast(:today AS date) - interval '12 months' AND shipped_date<=:today GROUP BY 1 ORDER BY 1"""),
            p,
        ).mappings()
    ]
    out.attention = [
        dict(r)
        for r in ctx.db.execute(
            text(
                f"""SELECT o.id, o.order_no, b.name AS buyer, o.status, o.delivery_date, o.delivery_date - cast(:today AS date) AS days_left
        FROM sales_order o JOIN buyer b ON b.id=o.buyer_id WHERE o.factory_id=:f AND o.{OPEN} AND o.delivery_date <= :in30
        ORDER BY o.delivery_date, o.id LIMIT 8"""
            ),
            p,
        ).mappings()
    ]
    return out
