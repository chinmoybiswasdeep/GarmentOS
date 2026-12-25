"""The Control Tower's cross-application views: one timeline per order or batch, and the alert inbox.

The Control Tower owns no operational record. It reads each application's API as the signed-in person (so it
shows only what that person may see), says when an application could not be read, and never fills a gap with
zero. The only thing it stores is what people say about alerts (`alert_state`), append-only.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from garmentos_integration import delivery
from sqlalchemy import func, select, text

from ..context import Context
from ..errors import DomainError, NotFound
from ..models import (
    AlertState,
    ApprovalEvent,
    ApprovalRequest,
    AuditLog,
    FloorObservation,
    OrderStatusHistory,
    OutboxEvent,
    SalesOrder,
    User,
)
from ..security import Perm, allowed
from .reconciliation import fetch

SOURCES = ("textileflow", "factorytrack", "visionqc")


def _when(v: Any) -> datetime:
    t = datetime.fromisoformat(v) if isinstance(v, str) else v
    return t if t.tzinfo else t.replace(tzinfo=UTC)


# --- timeline ------------------------------------------------------------------------------------------------


def timeline(ctx: Context, cookie: str, order_no: str | None, batch: str | None) -> dict[str, Any]:
    """What happened to an order or a batch in each application, oldest first, with each source's state."""
    if not order_no and not batch:
        raise DomainError("subject_required", "Name an order number or a batch code")
    events: list[dict[str, Any]] = []
    order = None
    if order_no:
        order = ctx.db.scalar(
            select(SalesOrder).where(SalesOrder.factory_id == ctx.factory_id, SalesOrder.order_no == order_no)
        )
        if order is None:
            raise NotFound(f"Order {order_no}")
        events += _order_events(ctx, order)
    floor_path = (
        f"/api/v1/timeline?{'order=' + quote(order_no) if order_no else 'batch=' + quote(batch or '')}"
    )
    ft = fetch("factorytrack", floor_path, cookie)
    codes = [b["code"] for b in ft["data"]["batches"]] if ft["ok"] else ([batch] if batch else [])
    events += _observations(ctx, order_no, codes)
    vq = fetch(
        "visionqc",
        f"/api/v1/timeline?order={quote(order_no or '')}&batches={quote(','.join(codes))}",
        cookie,
    )
    for app, got in (("factorytrack", ft), ("visionqc", vq)):
        if got["ok"]:
            events += [e | {"source": app} for e in got["data"]["events"]]
    events.sort(key=lambda e: _when(e["at"]))
    return {
        "subject": {"order": order_no, "batch": batch, "order_id": order.id if order else None},
        "batches": ft["data"]["batches"] if ft["ok"] else None,
        "sources": {
            "textileflow": {"ok": True, "error": None},
            "factorytrack": {"ok": ft["ok"], "error": ft.get("error")},
            "visionqc": {"ok": vq["ok"], "error": vq.get("error")},
        },
        "events": events,
    }


def _order_events(ctx: Context, order: SalesOrder) -> list[dict[str, Any]]:
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.factory_id == ctx.factory_id))}
    out = []
    link = f"/orders/{order.id}"
    for h in ctx.db.scalars(
        select(OrderStatusHistory)
        .where(OrderStatusHistory.order_id == order.id)
        .order_by(OrderStatusHistory.id)
    ):
        moved = f"{h.from_status.lower().replace('_', ' ')} to " if h.from_status else ""
        out.append(
            {
                "at": h.at,
                "source": "textileflow",
                "kind": "status",
                "entity": order.order_no,
                "text": f"{order.order_no} {moved}{h.to_status.lower().replace('_', ' ')} by {users.get(h.user_id or 0, 'the system')}"
                + (f": {h.reason}" if h.reason and h.reason != h.to_status else ""),
                "link": link,
            }
        )
    approvals = ctx.db.execute(
        select(ApprovalEvent, ApprovalRequest)
        .join(ApprovalRequest, ApprovalRequest.id == ApprovalEvent.approval_id)
        .where(ApprovalRequest.factory_id == ctx.factory_id)
        .where(
            ((ApprovalRequest.entity_type == "sales_order") & (ApprovalRequest.entity_id == order.id))
            | (
                (ApprovalRequest.entity_type == "document")
                & (ApprovalRequest.entity_id == (order.source_document_id or -1))
            )
        )
        .order_by(ApprovalEvent.id)
    ).all()
    for e, a in approvals:
        out.append(
            {
                "at": e.at,
                "source": "textileflow",
                "kind": "approval",
                "entity": order.order_no,
                "text": f"{a.title}: {e.action.lower()} by {users.get(e.user_id, '?')}"
                + (f": {e.comment}" if e.comment else ""),
                "link": "/approvals",
            }
        )
    for log in ctx.db.scalars(
        select(AuditLog)
        .where(AuditLog.factory_id == ctx.factory_id, AuditLog.entity_type == "sales_order")
        .where(AuditLog.entity_id == str(order.id), AuditLog.action == "order.amended")
        .order_by(AuditLog.id)
    ):
        out.append(
            {
                "at": log.at,
                "source": "textileflow",
                "kind": log.action.split(".", 1)[1],
                "entity": order.order_no,
                "text": f"{order.order_no}: {log.action.split('.', 1)[1].replace('_', ' ')}",
                "link": link,
            }
        )
    return out


def _observations(ctx: Context, order_no: str | None, codes: list[str]) -> list[dict[str, Any]]:
    wanted: Any = FloorObservation.batch_code.in_(codes) if codes else None
    if order_no:
        wanted = (
            FloorObservation.order_ref == order_no
            if wanted is None
            else wanted | (FloorObservation.order_ref == order_no)
        )
    if wanted is None:
        return []
    rows = ctx.db.scalars(
        select(FloorObservation)
        .where(FloorObservation.factory_id == ctx.factory_id, wanted)
        .order_by(FloorObservation.id)
        .limit(500)
    )
    return [
        {
            "at": o.decided_at,
            "source": "textileflow",
            "kind": "ledger",
            "entity": o.batch_code,
            "text": f"Stock ledger answered {o.event_type} for {o.batch_code}: {o.decision.lower().replace('_', ' ')}"
            + (f" ({o.reason})" if o.reason else ""),
            "link": f"/inventory?view=floor&q={quote(o.batch_code)}",
        }
        for o in rows
    ]


# --- alerts --------------------------------------------------------------------------------------------------

SEVERITY = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
FLOOR_SEVERITY = {
    "DEVICE_OFFLINE": "warning",
    "QUARANTINED": "serious",
    "ORDER_CANCELLED": "warning",
    "UNKNOWN_LABEL": "warning",
    "LATE": "info",
    "HELD": "serious",
    "GONE": "info",
}


def alerts(ctx: Context, cookie: str) -> dict[str, Any]:
    """Current alerts from each application, with the latest acknowledgement or resolution of each."""
    found: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {"textileflow": {"ok": True, "error": None}}
    found += _own_alerts(ctx)
    floor = fetch("factorytrack", "/api/v1/floor", cookie)
    sources["factorytrack"] = {"ok": floor["ok"], "error": floor.get("error")}
    if floor["ok"]:
        for a in floor["data"]["alerts"]:
            found.append(
                {
                    "key": f"factorytrack:{a['kind']}:{a['subject']}"
                    + (f":{a['occurrence']}" if a.get("occurrence") else ""),
                    "severity": FLOOR_SEVERITY.get(a["kind"], "warning"),
                    "source": "factorytrack",
                    "at": a["at"],
                    # A device offline again, or a batch held again, starts later: an older mark is not for it.
                    "onset": a["at"],
                    "entity": a["subject"],
                    "text": a["message"],
                    "link": f"/floor/batches/{quote(a['subject'])}"
                    if a["kind"] != "DEVICE_OFFLINE"
                    else "/floor",
                }
            )
    quality = fetch("visionqc", "/api/v1/kpis", cookie)
    sources["visionqc"] = {"ok": quality["ok"], "error": quality.get("error")}
    if quality["ok"]:
        figures = {m["key"]: m for m in quality["data"]["metrics"]}
        if figures["qc_waiting"]["value"]:
            found.append(
                {
                    "key": f"visionqc:waiting:{figures['qc_waiting']['value']}",
                    "severity": "info",
                    "source": "visionqc",
                    "at": quality["data"]["as_of"],
                    "entity": "Inspections",
                    "text": f"{figures['qc_waiting']['value']} {'inspection waits' if figures['qc_waiting']['value'] == 1 else 'inspections wait'} for a person's decision",
                    "link": "/quality",
                }
            )
        if figures["qc_stations_down"]["value"]:
            found.append(
                {
                    "key": f"visionqc:stations_down:{figures['qc_stations_down']['value']}",
                    "severity": "warning",
                    "source": "visionqc",
                    "at": quality["data"]["as_of"],
                    "entity": "Stations",
                    "text": f"{figures['qc_stations_down']['value']} {'inspection station is' if figures['qc_stations_down']['value'] == 1 else 'inspection stations are'} not reporting",
                    "link": "/quality",
                }
            )
    for app in ("factorytrack", "visionqc"):
        got = (
            fetch(app, "/api/v1/integration/delivery", cookie)
            if allowed(ctx.user.role, Perm.INTEGRATION_READ)
            else None
        )
        if got and got["ok"] and got["data"]["metrics"]["dead"]:
            found.append(_dead_alert(app, got["data"]["metrics"]["dead"]))
    states = _states(ctx, [a["key"] for a in found])
    for a in found:
        onset = a.pop("onset", None)
        if isinstance(onset, str):
            onset = datetime.fromisoformat(onset)
            onset = onset if onset.tzinfo else onset.replace(tzinfo=UTC)
        state = states.get(a["key"])
        if state is None or (onset is not None and state["state_at"] < onset):
            state = {"state": "OPEN", "by": None, "note": None, "state_at": None}
        a |= state
    found.sort(key=lambda a: (a["state"] == "RESOLVED", SEVERITY[a["severity"]], a["key"]))
    return {
        "as_of": datetime.now(UTC),
        "sources": sources,
        "can_acknowledge": allowed(ctx.user.role, Perm.ALERT_ACK),
        "alerts": found,
    }


def _dead_alert(app: str, dead: int) -> dict[str, Any]:
    # The count is part of the key: a mark covers the events set aside when it was made, and one more opens it.
    return {
        "key": f"{app}:dead_events:{dead}",
        "severity": "critical",
        "source": app,
        "at": datetime.now(UTC),
        "entity": "Event delivery",
        "text": f"{dead} {'event was' if dead == 1 else 'events were'} set aside after repeated delivery failures; an administrator can replay "
        + ("it" if dead == 1 else "them"),
        "link": "/delivery",
    }


def _own_alerts(ctx: Context) -> list[dict[str, Any]]:
    out = []
    if allowed(ctx.user.role, Perm.INTEGRATION_READ):
        dead = delivery.metrics(ctx.db, OutboxEvent, ctx.factory_id, datetime.now(UTC))["dead"]
        if dead:
            out.append(_dead_alert("textileflow", dead))
    for o in ctx.db.scalars(
        select(FloorObservation)
        .where(FloorObservation.factory_id == ctx.factory_id, FloorObservation.decision == "REJECTED")
        .order_by(FloorObservation.id.desc())
        .limit(50)
    ):
        out.append(
            {
                "key": f"textileflow:floor_rejected:{o.id}",
                "severity": "warning",
                "source": "textileflow",
                "at": o.decided_at,
                "entity": o.batch_code,
                "text": f"The stock ledger rejected {o.event_type} for {o.batch_code}: {o.reason}",
                "link": f"/inventory?view=floor&q={quote(o.batch_code)}",
            }
        )
    overdue = ctx.db.scalar(
        select(func.count()).where(
            SalesOrder.factory_id == ctx.factory_id,
            SalesOrder.delivery_date < ctx.today,
            SalesOrder.status.not_in(["SHIPPED", "COMPLETED", "CANCELLED"]),
        )
    )
    if overdue:
        out.append(
            {
                "key": f"textileflow:overdue:{ctx.today.isoformat()}",
                "severity": "serious",
                "source": "textileflow",
                "at": datetime.now(UTC),
                "entity": "Orders",
                "text": f"{overdue} active {'order is' if overdue == 1 else 'orders are'} past the delivery date",
                "link": "/orders?view=overdue",
            }
        )
    return out


def _states(ctx: Context, keys: list[str]) -> dict[str, dict[str, Any]]:
    if not keys:
        return {}
    users = {u.id: u.full_name for u in ctx.db.scalars(select(User).where(User.factory_id == ctx.factory_id))}
    latest: dict[str, dict[str, Any]] = {}
    for s in ctx.db.scalars(
        select(AlertState)
        .where(AlertState.factory_id == ctx.factory_id, AlertState.alert_key.in_(keys))
        .order_by(AlertState.id)
    ):
        latest[s.alert_key] = {"state": s.state, "by": users.get(s.user_id), "note": s.note, "state_at": s.at}
    return latest


def mark(ctx: Context, key: str, state: str, note: str, cookie: str) -> dict[str, Any]:
    ctx.require(Perm.ALERT_ACK)
    if state not in ("ACKNOWLEDGED", "RESOLVED"):
        raise DomainError("bad_state", "Choose ACKNOWLEDGED or RESOLVED")
    if state == "RESOLVED" and len(note.strip()) < 5:
        raise DomainError("note_required", "Say in a few words how it was resolved")
    if key.split(":", 1)[0] not in SOURCES:
        raise DomainError("bad_key", "Not an alert of this factory's applications")
    # Only an alert the caller can see now, built with their own rights in each application (audit F3).
    if key not in {a["key"] for a in alerts(ctx, cookie)["alerts"]}:
        raise DomainError(
            "not_visible", "This alert is not in your inbox now: it has cleared, or your role cannot see it"
        )
    row = AlertState(
        factory_id=ctx.factory_id, alert_key=key, state=state, note=note.strip(), user_id=ctx.user.id
    )
    ctx.db.add(row)
    ctx.audit(f"alert.{state.lower()}", "alert", key, note=note.strip())
    ctx.db.flush()
    return {"key": key, "state": state, "at": row.at}


# --- health --------------------------------------------------------------------------------------------------


def health(ctx: Context, cookie: str) -> dict[str, Any]:
    """Whether each application answers and can read its database, measured now. Unreachable is not ready."""
    ctx.require(Perm.READ)
    out = []
    started = time.monotonic()
    try:
        ctx.db.execute(text("SELECT 1 FROM factory LIMIT 1"))
        own = {"status": "READY", "detail": "Database answered"}
    except Exception as e:  # noqa: BLE001 - any failure here means not ready, and is reported as such
        own = {"status": "NOT_READY", "detail": f"Database did not answer ({type(e).__name__})"}
    out.append({"application": "textileflow", **own, "ms": round(1000 * (time.monotonic() - started))})
    for app in ("factorytrack", "visionqc"):
        started = time.monotonic()
        got = fetch(app, "/ready", cookie, timeout=3.0)
        ms = round(1000 * (time.monotonic() - started))
        if got["ok"]:
            out.append({"application": app, "status": "READY", "detail": "Database answered", "ms": ms})
        else:
            unreachable = "could not be reached" in got["error"]
            out.append(
                {
                    "application": app,
                    "status": "UNREACHABLE" if unreachable else "NOT_READY",
                    "detail": got["error"],
                    "ms": None if unreachable else ms,
                }
            )
    return {"checked_at": datetime.now(UTC), "services": out}
