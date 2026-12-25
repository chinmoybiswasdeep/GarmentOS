"""CSV exports of what a person may already read, with a guard against spreadsheet formulas.

A cell that starts with =, +, -, @, a tab or a carriage return would be run as a formula by a spreadsheet;
such a cell gets a leading apostrophe. Numbers stay numbers. An export stops at LIMIT rows and says so in a
header, and every export is audited with its row count.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ..context import Context
from ..errors import NotFound
from ..models import AuditLog, Buyer, Invoice, InvoiceMatch, SalesOrder, SalesOrderLine, User
from ..security import Perm
from . import metrics

LIMIT = 5000
RISKY = ("=", "+", "-", "@", "\t", "\r")


def cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return value
    text = str(value)
    return "'" + text if text.startswith(RISKY) else text


@dataclass
class Export:
    permission: Perm
    header: list[str]
    rows: Callable[[Context], Iterable[list[Any]]]


def _orders(ctx: Context) -> Iterable[list[Any]]:
    q = (
        select(SalesOrder, Buyer.name, func.sum(SalesOrderLine.quantity))
        .join(Buyer, Buyer.id == SalesOrder.buyer_id)
        .join(SalesOrderLine, SalesOrderLine.order_id == SalesOrder.id)
        .where(SalesOrder.factory_id == ctx.factory_id)
        .group_by(SalesOrder.id, Buyer.name)
        .order_by(SalesOrder.id)
        .limit(LIMIT + 1)
    )
    for o, buyer, pieces in ctx.db.execute(q):
        yield [
            o.order_no,
            o.buyer_po_ref,
            buyer,
            o.status,
            o.currency,
            o.order_date,
            o.delivery_date,
            o.shipped_date,
            pieces,
        ]


def _materials(ctx: Context) -> Iterable[list[Any]]:
    for r in metrics.shortages(ctx)[: LIMIT + 1]:
        yield [
            r["code"],
            r["name"],
            r["uom"],
            r["on_hand"],
            r["reserved"],
            r["incoming"],
            r["demand"],
            r["shortage"],
        ]


def _matches(ctx: Context) -> Iterable[list[Any]]:
    q = (
        select(InvoiceMatch, Invoice)
        .join(Invoice, Invoice.id == InvoiceMatch.invoice_id)
        .where(InvoiceMatch.factory_id == ctx.factory_id)
        .order_by(Invoice.id)
        .limit(LIMIT + 1)
    )
    for m, inv in ctx.db.execute(q):
        codes = " ".join(i["code"] for i in m.issues["items"])
        yield [
            inv.invoice_no,
            inv.issue_date,
            inv.currency,
            inv.total,
            m.status,
            codes,
            m.amount_at_risk,
            m.review or "",
        ]


def _audit(ctx: Context) -> Iterable[list[Any]]:
    q = (
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(AuditLog.factory_id == ctx.factory_id)
        .order_by(AuditLog.id.desc())
        .limit(LIMIT + 1)
    )
    for a, who in ctx.db.execute(q):
        yield [a.at, who or "system", a.action, a.entity_type, a.entity_id, a.correlation_id]


EXPORTS = {
    "orders": Export(
        Perm.READ,
        [
            "order_no",
            "buyer_po_ref",
            "buyer",
            "status",
            "currency",
            "order_date",
            "delivery_date",
            "shipped_date",
            "pieces",
        ],
        _orders,
    ),
    "materials": Export(
        Perm.READ,
        ["code", "name", "uom", "raw_on_hand", "reserved", "incoming", "open_demand", "shortage"],
        _materials,
    ),
    "invoice-matches": Export(
        Perm.FINANCE_READ,
        ["invoice_no", "issue_date", "currency", "total", "status", "issues", "amount_at_risk", "review"],
        _matches,
    ),
    "audit": Export(
        Perm.AUDIT_READ, ["at_utc", "who", "action", "entity_type", "entity_id", "correlation_id"], _audit
    ),
}


def export(ctx: Context, kind: str) -> tuple[str, int, bool]:
    """The CSV text, the number of rows and whether it stopped at LIMIT."""
    spec = EXPORTS.get(kind)
    if spec is None:
        raise NotFound(f"Export {kind}")
    ctx.require(spec.permission)
    rows = list(spec.rows(ctx))
    truncated = len(rows) > LIMIT
    rows = rows[:LIMIT]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(spec.header)
    for r in rows:
        w.writerow([cell(v) for v in r])
    ctx.audit("export.downloaded", "export", kind, rows=len(rows), truncated=truncated)
    return out.getvalue(), len(rows), truncated
