"""Reconciliation across the three applications: do their records still agree?

Compares FactoryTrack's observed movements, lineage, holds, batches and order copies, VisionQC's review
decisions, and TextileFlow's ledger decisions, copies, stock and reservations. It reads only: each source
is fetched through its own read API with the caller's session, so the report shows what that person may
see. A source that cannot be reached is reported as unavailable, never as empty.

Nothing is repaired here. Each discrepancy names who owns the record and what a person can do: replay an
event the relay set aside (Event delivery), or record a correction in the application that owns the record.
Answers still within the waiting time are counted as waiting, not as discrepancies.

| Check | Compares |
|---|---|
| movements | each FactoryTrack movement with TextileFlow's decision on it |
| lineage | each split, merge or use with TextileFlow's decision on it |
| holds | each rejection in VisionQC with a hold on the floor, and each hold with a ledger decision |
| batch_copies | FactoryTrack's batches with TextileFlow's copies (place, quantity, state) |
| inspection_copies | VisionQC's decisions with TextileFlow's copies |
| order_copies | TextileFlow's orders with FactoryTrack's copies |
| floor_vs_ledger | material labelled on the floor in the raw stores with the ledger's raw and quarantine stock |
| reservations | reserved material with free raw stock |
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx
from garmentos_integration.routes import consumer_url
from sqlalchemy import func, select

from ..context import Context
from ..models import (
    FloorBatch,
    FloorObservation,
    InventoryMovement,
    Location,
    Material,
    MaterialReservation,
    QualityResult,
    SalesOrder,
)
from ..security import Perm

WAIT = timedelta(minutes=10)  # an answer later than this is a discrepancy; before it, waiting
RAW_KINDS = {"WAREHOUSE", "INSPECTION"}
ANNOUNCED_REVIEWS = {"ACCEPT", "REJECT", "REPAIR_RECOMMENDED"}  # REINSPECT and RECAPTURE send no event
GONE = {"SPLIT", "MERGED", "CONSUMED", "SHIPPED"}


@dataclass
class Check:
    key: str
    title: str
    owner: str
    compared: int = 0
    waiting: int = 0
    problems: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unavailable: str | None = None

    def add(self, subject: str, found: str, action: str, link: str | None = None) -> None:
        self.problems.append({"subject": subject, "found": found, "action": action, "link": link})

    def view(self) -> dict:
        status = "UNAVAILABLE" if self.unavailable else ("DISCREPANCIES" if self.problems else "AGREE")
        return {
            "key": self.key,
            "title": self.title,
            "owner": self.owner,
            "status": status,
            "compared": self.compared,
            "waiting": self.waiting,
            "problems": self.problems[:200],
            "problem_count": len(self.problems),
            "notes": self.notes,
            "unavailable": self.unavailable,
        }


def _when(v: Any) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v))


def fetch(app: str, path: str, cookie: str, timeout: float = 5.0) -> dict:
    """One read API of another application, as the caller. {"ok": False, "error": ...} when it cannot answer."""
    try:
        r = httpx.get(
            f"{consumer_url(app)}{path}",
            cookies={"textileflow_session": cookie},
            timeout=httpx.Timeout(timeout, connect=2.0),
        )
    except httpx.HTTPError as e:
        return {"ok": False, "error": f"{app} could not be reached ({type(e).__name__})"}
    if r.status_code != 200:
        try:
            message = r.json().get("message", "")
        except ValueError:
            message = ""
        return {"ok": False, "error": f"{app} answered {r.status_code}{': ' + message if message else ''}"}
    return {"ok": True, "data": r.json()}


def local(ctx: Context) -> dict:
    """TextileFlow's own side of every comparison."""
    db, f = ctx.db, ctx.factory_id
    materials = {m.code: m for m in db.scalars(select(Material).where(Material.factory_id == f))}
    by_id = {m.id: m.code for m in materials.values()}
    balances: dict[tuple[str, str], Decimal] = {}
    for mid, loc, total in db.execute(
        select(
            InventoryMovement.material_id, InventoryMovement.location, func.sum(InventoryMovement.quantity)
        )
        .where(InventoryMovement.factory_id == f, InventoryMovement.material_id.is_not(None))
        .group_by(InventoryMovement.material_id, InventoryMovement.location)
    ):
        if mid is not None:
            balances[(by_id[mid], loc)] = total
    reserved: dict[str, list[tuple[str, Decimal]]] = {}
    for code, order_no, qty in db.execute(
        select(Material.code, SalesOrder.order_no, MaterialReservation.quantity)
        .join(Material, Material.id == MaterialReservation.material_id)
        .join(SalesOrder, SalesOrder.id == MaterialReservation.order_id)
        .where(MaterialReservation.factory_id == f)
        .order_by(SalesOrder.delivery_date, SalesOrder.order_no)
    ):
        reserved.setdefault(code, []).append((order_no, qty))
    return {
        "observations": [
            {
                "event_type": o.event_type,
                "movement_id": o.movement_id,
                "lineage_id": o.lineage_id,
                "batch": o.batch_code,
                "decision": o.decision,
            }
            for o in db.scalars(select(FloorObservation).where(FloorObservation.factory_id == f))
        ],
        "copies": {
            b.batch_code: {
                "station": b.station,
                "quantity": b.quantity,
                "status": b.status,
                "updated_at": b.updated_at,
            }
            for b in db.scalars(select(FloorBatch).where(FloorBatch.factory_id == f))
        },
        "inspections": {
            q.inspection_id: q.disposition
            for q in db.scalars(select(QualityResult).where(QualityResult.factory_id == f))
        },
        "orders": dict(
            db.execute(select(SalesOrder.order_no, SalesOrder.status).where(SalesOrder.factory_id == f)).all()
        ),
        "materials": {c: m.uom for c, m in materials.items()},
        "balances": balances,
        "reserved": reserved,
    }


def compare(tf: dict, ft: dict, vq: dict, at: datetime, wait: timedelta = WAIT) -> list[Check]:
    """The checks, from the three sides. `ft` and `vq` are fetch() results; tf is local()."""
    late = at - wait
    checks = {
        c.key: c
        for c in (
            Check(
                "movements", "Floor movements answered by the stock ledger", "FactoryTrack and TextileFlow"
            ),
            Check(
                "lineage",
                "Splits, merges and use answered by the stock ledger",
                "FactoryTrack and TextileFlow",
            ),
            Check(
                "holds",
                "Rejections held on the floor and in the ledger",
                "VisionQC, FactoryTrack and TextileFlow",
            ),
            Check("batch_copies", "TextileFlow's copies of the floor's batches", "FactoryTrack"),
            Check("inspection_copies", "TextileFlow's copies of inspection decisions", "VisionQC"),
            Check("order_copies", "FactoryTrack's copies of orders", "TextileFlow"),
            Check("floor_vs_ledger", "Material labelled on the floor against the ledger", "TextileFlow"),
            Check("reservations", "Reserved material against free raw stock", "TextileFlow"),
        )
    }
    if not ft["ok"]:
        for k in ("movements", "lineage", "holds", "batch_copies", "order_copies", "floor_vs_ledger"):
            checks[k].unavailable = ft["error"]
    if not vq["ok"]:
        for k in ("holds", "inspection_copies"):
            checks[k].unavailable = checks[k].unavailable or vq["error"]

    obs = tf["observations"]
    if ft["ok"]:
        f = ft["data"]
        for k, rows in (("movements", f["movements"]), ("lineage", f["lineage"])):
            if len(rows) >= f["limit"]:
                checks[k].notes.append(f"Only the latest {f['limit']} were compared.")
        _answered(
            checks["movements"],
            [m for m in f["movements"] if m["posting"] != "NOT_SENT"],
            {o["movement_id"]: o for o in obs if o["movement_id"] is not None},
            "movement",
            late,
            truncated=len(f["movements"]) >= f["limit"],
        )
        _answered(
            checks["lineage"],
            f["lineage"],
            {o["lineage_id"]: o for o in obs if o["lineage_id"] is not None},
            "lineage",
            late,
            truncated=len(f["lineage"]) >= f["limit"],
        )
        never_sent = {
            m["batch"] for m in f["movements"] if m["source"] == "REGISTERED" and m["posting"] == "NOT_SENT"
        }
        _batch_copies(checks["batch_copies"], f["batches"], tf["copies"], never_sent)
        _orders(checks["order_copies"], f["orders"], tf["orders"])
        _floor_vs_ledger(checks["floor_vs_ledger"], f["batches"], tf)
    if ft["ok"] and vq["ok"]:
        _holds(checks["holds"], vq["data"]["reviews"], ft["data"], obs, late)
    if vq["ok"]:
        _inspection_copies(checks["inspection_copies"], vq["data"]["reviews"], tf["inspections"], late)
    _reservations(checks["reservations"], tf)
    return list(checks.values())


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _answered(c: Check, rows: list[dict], decided: dict, what: str, late: datetime, truncated: bool) -> None:
    ids = set()
    for r in rows:
        c.compared += 1
        ids.add(r["id"])
        here = decided.get(r["id"])
        subject = f"{what} {r['id']}" + (
            f" of {r['batch']}" if r.get("batch") else f" ({r.get('op', '').lower()})"
        )
        if r["posting"] == "PENDING":
            if _when(r["at"]) > late:
                c.waiting += 1
            elif here is None:
                c.add(
                    subject,
                    "TextileFlow has no record of it.",
                    "In FactoryTrack's Event delivery, find the event for this batch; if the relay set it aside, "
                    "an administrator replays it.",
                )
            else:
                c.add(
                    subject,
                    f"TextileFlow decided {here['decision']}, but FactoryTrack has no answer.",
                    "In TextileFlow's Event delivery, replay the inventory.observation.decided event if it was set aside.",
                )
        elif here is not None and here["decision"] != r["posting"]:
            c.add(
                subject,
                f"FactoryTrack shows {r['posting']}; TextileFlow decided {here['decision']}.",
                "Report it: decisions are final and are never rewritten; the newer record needs a correction.",
            )
        elif here is None:
            c.add(
                subject,
                f"FactoryTrack shows {r['posting']}, but TextileFlow has no decision on it.",
                "Report it: an answer without a decision should not exist.",
            )
    if not truncated:
        for key, o in decided.items():
            if key not in ids:
                c.add(
                    f"{what} {key} of {o['batch']}",
                    "TextileFlow decided on it, but FactoryTrack does not list it.",
                    "Check that both applications point at the same factory and database.",
                )


def _holds(c: Check, reviews: list[dict], f: dict, obs: list[dict], late: datetime) -> None:
    batches = {b["code"]: b for b in f["batches"]}
    released = {i for r in f["releases"] for i in r["inspections"]}
    rejected = {r["inspection_id"] for r in reviews if r["disposition"] == "REJECT"}
    untracked = 0
    for r in reviews:
        if r["disposition"] != "REJECT" or not r["batch_ref"]:
            continue
        b = batches.get(r["batch_ref"])
        if b is None:
            untracked += 1
            continue
        c.compared += 1
        if r["inspection_id"] in b["held_inspections"] or r["inspection_id"] in released:
            continue
        if _when(r["reviewed_at"]) > late:
            c.waiting += 1
        else:
            c.add(
                f"Inspection {r['inspection_id']} of {b['code']}",
                "Rejected in VisionQC, but the batch was never held on the floor.",
                "If VisionQC's Event delivery set quality.review.completed aside, replay it; if FactoryTrack received "
                "it, a person with quality rights holds the batch from its floor page, naming this inspection.",
                f"/floor/batches/{quote(b['code'])}?inspection={r['inspection_id']}",
            )
    if untracked:
        c.notes.append(
            _count(untracked, "rejection names", "rejections name")
            + " a batch FactoryTrack does not track; nothing is held for them."
        )
    holds = {o["batch"] for o in obs if o["event_type"] == "quality.batch.quarantined"}
    for b in batches.values():
        for i in b["held_inspections"]:
            if i not in rejected:
                c.add(
                    f"{b['code']}",
                    f"Held for inspection {i}, which VisionQC does not list as rejected.",
                    "Check the inspection in VisionQC; a person with quality rights releases the batch if the hold is wrong.",
                )
        if b["status"] == "QUARANTINED" and b["material_ref"]:
            c.compared += 1
            if b["code"] not in holds:
                c.add(
                    b["code"],
                    "On hold on the floor, but TextileFlow has no decision on the hold.",
                    "In FactoryTrack's Event delivery, replay quality.batch.quarantined if it was set aside.",
                )


def _batch_copies(c: Check, batches: list[dict], copies: dict, never_sent: set[str]) -> None:
    shipped = unannounced = 0
    for b in batches:
        if b["status"] == "SHIPPED":
            shipped += 1
            continue
        copy = copies.get(b["code"])
        if copy is None and b["code"] in never_sent:
            unannounced += 1  # loaded with the demo data: no event was ever written for it
            continue
        c.compared += 1
        if copy is None:
            c.add(
                b["code"],
                "TextileFlow has no copy of this batch.",
                "In FactoryTrack's Event delivery, replay material.received for it if it was set aside.",
            )
            continue
        found = []
        if copy["station"] != b["station"]:
            found.append(f"station {copy['station']} here, {b['station']} on the floor")
        if copy["quantity"] is not None and Decimal(str(copy["quantity"])) != Decimal(b["quantity"]):
            found.append(f"quantity {copy['quantity']:f} here, {b['quantity']} on the floor")
        if copy["status"] != b["status"]:
            found.append(f"state {copy['status']} here, {b['status']} on the floor")
        if found:
            c.add(
                b["code"],
                "; ".join(found) + ".",
                "Replay the batch's latest FactoryTrack event if it was set aside; the copy follows the floor.",
            )
    if shipped:
        c.notes.append(
            _count(shipped, "shipped batch was", "shipped batches were")
            + " not compared: shipping is not announced to TextileFlow."
        )
    if unannounced:
        c.notes.append(
            _count(
                unannounced, "batch loaded with the demo data was", "batches loaded with the demo data were"
            )
            + " never announced, so TextileFlow has no copy of them."
        )


def _inspection_copies(c: Check, reviews: list[dict], copies: dict, late: datetime) -> None:
    for r in reviews:
        if r["disposition"] not in ANNOUNCED_REVIEWS:
            continue
        c.compared += 1
        here = copies.get(r["inspection_id"])
        if here == r["disposition"]:
            continue
        if _when(r["reviewed_at"]) > late:
            c.waiting += 1
            continue
        c.add(
            f"Inspection {r['inspection_id']}",
            f"VisionQC decided {r['disposition']}; TextileFlow's copy shows {here or 'nothing'}.",
            "In VisionQC's Event delivery, replay quality.review.completed if it was set aside.",
        )


# FactoryTrack's copy records order.created as CREATED; TextileFlow creates every order as DRAFT and announces
# each later status with order.updated.
COPY_STATUS = {"CREATED": "DRAFT"}


def _orders(c: Check, copies: list[dict], orders: dict) -> None:
    for o in copies:
        c.compared += 1
        status = orders.get(o["order_no"])
        if status is None:
            c.add(
                o["order_no"],
                "FactoryTrack knows an order TextileFlow does not have.",
                "Check that both applications belong to the same factory.",
            )
        elif str(status) != COPY_STATUS.get(o["status"], o["status"]):
            c.add(
                o["order_no"],
                f"TextileFlow: {status}; FactoryTrack's copy: {o['status']}.",
                "In TextileFlow's Event delivery, replay the order's latest event if it was set aside.",
            )


def _floor_vs_ledger(c: Check, batches: list[dict], tf: dict) -> None:
    on_floor: dict[str, Decimal] = {}
    for b in batches:
        if (
            b["material_ref"]
            and b["station_kind"] in RAW_KINDS
            and b["status"] in ("AVAILABLE", "QUARANTINED")
        ):
            on_floor[b["material_ref"]] = on_floor.get(b["material_ref"], Decimal(0)) + Decimal(b["quantity"])
    units = {b["material_ref"]: b["uom"] for b in batches if b["material_ref"]}
    for code, qty in sorted(on_floor.items()):
        c.compared += 1
        if code not in tf["materials"]:
            c.add(
                code,
                "Labelled on the floor, but not in TextileFlow's catalogue.",
                "Correct the batch's material in FactoryTrack.",
            )
            continue
        if units[code] != tf["materials"][code]:
            c.add(
                code,
                f"Labelled in {units[code]} on the floor; the ledger keeps {tf['materials'][code]}.",
                "Units are never converted: correct the label in FactoryTrack.",
            )
            continue
        ledger = tf["balances"].get((code, Location.RAW.value), Decimal(0)) + tf["balances"].get(
            (code, Location.QUARANTINE.value), Decimal(0)
        )
        if qty > ledger:
            c.add(
                code,
                f"{qty:f} {units[code]} labelled in the raw stores; the ledger has {ledger:f} in raw and quarantine.",
                "Count the material; post the difference as a stock adjustment in TextileFlow, which a second person approves.",
            )
    c.notes.append(
        "Only material batches in the raw stores are compared; the floor need not label everything the ledger holds."
    )


def _reservations(c: Check, tf: dict) -> None:
    for code, rows in sorted(tf["reserved"].items()):
        c.compared += 1
        total = sum((q for _, q in rows), Decimal(0))
        free = tf["balances"].get((code, Location.RAW.value), Decimal(0))
        if total > free:
            orders = ", ".join(o for o, _ in rows[:6]) + (" …" if len(rows) > 6 else "")
            c.add(
                code,
                f"{total:f} reserved for {orders}; {free:f} in the raw store.",
                "Receive or buy material, or move a reservation; quarantined stock does not count until a release is approved.",
            )


def run(ctx: Context, cookie: str, at: datetime) -> dict:
    ctx.require(Perm.INTEGRATION_READ)
    ft = fetch("factorytrack", "/api/v1/reconciliation/source", cookie)
    vq = fetch("visionqc", "/api/v1/reconciliation/source", cookie)
    checks = compare(local(ctx), ft, vq, at)
    return {
        "checked_at": at,
        "waiting_minutes": int(WAIT.total_seconds() // 60),
        "sources": {
            "textileflow": {"ok": True, "as_of": at},
            "factorytrack": {
                "ok": ft["ok"],
                "as_of": ft["data"]["as_of"] if ft["ok"] else None,
                "error": ft.get("error"),
            },
            "visionqc": {
                "ok": vq["ok"],
                "as_of": vq["data"]["as_of"] if vq["ok"] else None,
                "error": vq.get("error"),
            },
        },
        "checks": [c.view() for c in checks],
    }
