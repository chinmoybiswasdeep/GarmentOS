"""TextileFlow decides once on every movement FactoryTrack observes, and tells FactoryTrack what it decided.

Each test sends signed events exactly as the relay does and reads the stored decision, the reply in the outbox
and the stock ledger, which no floor observation may change except a physical quarantine (WP7).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from garmentos_contracts.events import (
    MaterialMoved,
    MaterialReceived,
    QualityBatchQuarantined,
    QualityBatchReleased,
)
from sqlalchemy import text

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)

RECEIPT = text(
    "SELECT g.batch_no, g.grn_no, g.qty_received, m.code, m.uom FROM goods_receipt g "
    "JOIN supplier_po_line l ON l.id = g.supplier_po_line_id JOIN material m ON m.id = l.material_id "
    "ORDER BY g.id LIMIT 1"
)
ORDER_IN = text("SELECT order_no FROM sales_order WHERE status = :s ORDER BY id LIMIT 1")
DECISIONS = text("SELECT decision, reason, ledger_ref, movement_id FROM floor_observation ORDER BY id")
REPLIES = text(
    "SELECT envelope FROM outbox_event WHERE event_type = 'inventory.observation.decided' ORDER BY id"
)
LEDGER = text("SELECT count(*) FROM inventory_movement")


@pytest.fixture
def receipt(engine):
    with engine.connect() as c:
        row = c.execute(RECEIPT).one()
    return {"batch": row[0], "grn": row[1], "qty": Decimal(row[2]), "material": row[3], "uom": row[4]}


def order_in(engine, status):
    with engine.connect() as c:
        no = c.execute(ORDER_IN, {"s": status}).scalar()
    assert no, f"the test data has an order in {status}"
    return no


def registered(r, *, qty=None, uom=None, kind="WAREHOUSE", batch=None, material=None, movement_id=11):
    return MaterialReceived(
        batch_code=batch or r["batch"],
        description="Roll",
        material_ref=material or r["material"],
        quantity=qty or r["qty"],
        uom=uom or r["uom"],
        station_code="WH-RAW" if kind == "WAREHOUSE" else "CUT",
        received_at=T0,
        movement_id=movement_id,
        station_kind=kind,
    )


def moved(r, from_kind, to_kind, order_no=None, movement_id=12):
    return MaterialMoved(
        batch_code=r["batch"],
        order_ref=order_no,
        from_station="X",
        to_station="Y",
        moved_at=T0 + timedelta(hours=1),
        source="SCAN",
        movement_id=movement_id,
        material_ref=r["material"],
        from_kind=from_kind,
        to_kind=to_kind,
    )


def decisions(engine):
    with engine.connect() as c:
        return [tuple(x) for x in c.execute(DECISIONS)]


def ledger_rows(engine):
    with engine.connect() as c:
        return c.execute(LEDGER).scalar()


def test_a_registration_matching_a_receipt_is_already_booked(deliver, engine, receipt):
    before = ledger_rows(engine)
    assert deliver("factorytrack", "material.received", registered(receipt)).status_code == 202
    [(decision, reason, ref, movement)] = decisions(engine)
    assert (decision, ref, movement) == ("NO_EFFECT", receipt["grn"], 11)
    assert receipt["grn"] in reason
    assert ledger_rows(engine) == before


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"batch": "ROLL-NOT-RECEIVED"}, "No goods receipt"),
        ({"qty": Decimal("1.000")}, "receipt"),
        ({"uom": "M"}, "never converted"),
        ({"material": "NO-SUCH-MATERIAL"}, "not in TextileFlow's catalogue"),
        ({"kind": "CUTTING"}, "outside the raw stores"),
    ],
)
def test_a_registration_that_does_not_match_is_rejected_with_the_reason(
    deliver, engine, receipt, change, says
):
    before = ledger_rows(engine)
    assert deliver("factorytrack", "material.received", registered(receipt, **change)).status_code == 202
    [(decision, reason, _, _)] = decisions(engine)
    assert decision == "REJECTED" and says in reason
    assert ledger_rows(engine) == before


def test_moves_are_judged_against_the_ledger_location_and_the_order(deliver, engine, receipt):
    started, waiting = order_in(engine, "IN_PRODUCTION"), order_in(engine, "MATERIAL_PENDING")
    before = ledger_rows(engine)
    cases = [
        (moved(receipt, "WAREHOUSE", "INSPECTION", movement_id=1), "NO_EFFECT", "raw stores"),
        (moved(receipt, "CUTTING", "SEWING", started, movement_id=2), "NO_EFFECT", "production"),
        (moved(receipt, "WAREHOUSE", "CUTTING", started, movement_id=3), "NO_EFFECT", "Issued to production"),
        (
            moved(receipt, "WAREHOUSE", "CUTTING", waiting, movement_id=4),
            "REJECTED",
            "before production started",
        ),
        (moved(receipt, "WAREHOUSE", "CUTTING", None, movement_id=5), "REJECTED", "without an order"),
        (
            moved(receipt, "SEWING", "WAREHOUSE", started, movement_id=6),
            "REJECTED",
            "came back from production",
        ),
        (moved(receipt, "PACKAGING", "DISPATCH", started, movement_id=7), "REJECTED", "not expected"),
    ]
    for payload, _, _ in cases:
        assert deliver("factorytrack", "material.moved", payload).status_code == 202
    got = decisions(engine)
    assert [(d, m) for d, _, _, m in got] == [(want, p.movement_id) for p, want, _ in cases]
    for (_, reason, _, _), (_, _, says) in zip(got, cases, strict=True):
        assert says in reason
    assert ledger_rows(engine) == before


def test_a_batch_that_is_not_material_changes_nothing(deliver, engine, receipt):
    payload = registered(receipt).model_copy(update={"material_ref": None})
    deliver("factorytrack", "material.received", payload)
    [(decision, reason, _, _)] = decisions(engine)
    assert decision == "NO_EFFECT" and "Not a material batch" in reason


def test_a_repeated_observation_is_decided_once_and_answered_once(deliver, engine, receipt):
    first = deliver("factorytrack", "material.received", registered(receipt))
    again = deliver("factorytrack", "material.received", None, envelope=first.envelope)
    assert again.json()["duplicate"] is True
    assert len(decisions(engine)) == 1
    with engine.connect() as c:
        [reply] = [r[0] for r in c.execute(REPLIES)]
    assert reply["producer"] == "textileflow"
    assert reply["causation_id"] == str(first.envelope.event_id)
    assert reply["payload"]["source_event_id"] == str(first.envelope.event_id)
    assert reply["payload"]["movement_id"] == 11
    assert reply["payload"]["decision"] == "NO_EFFECT"


def test_a_decision_is_never_rewritten(engine, deliver, receipt):
    deliver("factorytrack", "material.received", registered(receipt))
    with engine.begin() as c, pytest.raises(Exception, match="append-only|refuse"):
        c.execute(text("UPDATE floor_observation SET decision = 'REJECTED'"))


def test_an_observation_from_before_the_new_fields_is_still_decided(deliver, engine):
    """A v1 FactoryTrack sends no material reference: the copy is kept and the decision says why it changes nothing."""
    old = MaterialReceived(
        batch_code="ROLL-OLD",
        description="Roll",
        quantity=Decimal("5"),
        uom="KG",
        station_code="WH-RAW",
        received_at=T0,
    )
    assert deliver("factorytrack", "material.received", old).status_code == 202
    [(decision, _, _, movement)] = decisions(engine)
    assert decision == "NO_EFFECT" and movement is None


def test_people_see_the_rejected_observations_first(deliver, as_role, receipt):
    deliver("factorytrack", "material.received", registered(receipt))
    deliver(
        "factorytrack", "material.received", registered(receipt, batch="ROLL-NOT-RECEIVED", movement_id=13)
    )
    viewer = as_role("read.only.auditor")
    rejected = viewer.get("/api/v1/inventory/floor-observations?decision=REJECTED").json()
    assert rejected["total"] == 1 and rejected["items"][0]["batch_code"] == "ROLL-NOT-RECEIVED"
    assert "No goods receipt" in rejected["items"][0]["reason"]
    every = viewer.get("/api/v1/inventory/floor-observations").json()
    assert [x["decision"] for x in every["items"]] == ["REJECTED", "NO_EFFECT"]
    found = viewer.get("/api/v1/inventory/floor-observations?q=not-rec").json()
    assert found["total"] == 1
    assert viewer.get("/api/v1/inventory/floor-observations?decision=MAYBE").status_code == 422


# --- physical quarantine (WP7) --------------------------------------------------------------------------

BALANCE = text(
    "SELECT coalesce(sum(v.quantity), 0) FROM inventory_movement v JOIN material m ON m.id = v.material_id "
    "WHERE m.code = :code AND v.location = :loc"
)
IN_STOCK_RECEIPT = text(
    "SELECT g.batch_no, m.code, m.uom FROM goods_receipt g "
    "JOIN supplier_po_line l ON l.id = g.supplier_po_line_id JOIN material m ON m.id = l.material_id "
    "WHERE (SELECT coalesce(sum(v.quantity), 0) FROM inventory_movement v "
    "       WHERE v.material_id = m.id AND v.location = :loc) >= 50 "
    "ORDER BY g.id LIMIT 1"
)
RESERVED_RECEIPT = text(
    "SELECT g.batch_no, m.code, m.uom, "
    "  (SELECT sum(v.quantity) FROM inventory_movement v WHERE v.material_id = m.id AND v.location = 'RAW') "
    "  - (SELECT sum(r.quantity) FROM material_reservation r WHERE r.material_id = m.id) AS free "
    "FROM goods_receipt g JOIN supplier_po_line l ON l.id = g.supplier_po_line_id "
    "JOIN material m ON m.id = l.material_id "
    "WHERE EXISTS (SELECT 1 FROM material_reservation r WHERE r.material_id = m.id AND r.order_id = :order) "
    "ORDER BY g.id LIMIT 1"
)
LEDGER_LINES = text(
    "SELECT location, quantity, source_system, created_by, batch_no FROM inventory_movement "
    "WHERE idempotency_key LIKE 'floor-hold:%' ORDER BY id"
)


def roll(engine, loc="RAW"):
    with engine.connect() as c:
        row = c.execute(IN_STOCK_RECEIPT, {"loc": loc}).one_or_none()
    assert row, f"the test data has a received material with stock in {loc}"
    return {"batch": row[0], "material": row[1], "uom": row[2]}


def balance(engine, code, loc):
    with engine.connect() as c:
        return Decimal(c.execute(BALANCE, {"code": code, "loc": loc}).scalar())


def hold(r, qty="10", kind="WAREHOUSE", inspection=41, **change):
    fields = {
        "batch_code": r["batch"],
        "order_ref": None,
        "inspection_id": inspection,
        "disposition": "REJECT",
        "station_code": "WH-RAW",
        "material_ref": r["material"],
        "quantity": Decimal(qty),
        "uom": r["uom"],
        "station_kind": kind,
    }
    return QualityBatchQuarantined(**{**fields, **change})


def test_a_physical_hold_moves_the_batch_to_quarantine_once(deliver, engine):
    r = roll(engine)
    raw, quarantine = balance(engine, r["material"], "RAW"), balance(engine, r["material"], "QUARANTINE")
    first = deliver("factorytrack", "quality.batch.quarantined", hold(r))
    assert first.status_code == 202
    again = deliver("factorytrack", "quality.batch.quarantined", None, envelope=first.envelope)
    assert again.json()["duplicate"] is True
    assert balance(engine, r["material"], "RAW") == raw - 10
    assert balance(engine, r["material"], "QUARANTINE") == quarantine + 10
    with engine.connect() as c:
        lines = [tuple(x) for x in c.execute(LEDGER_LINES)]
        [reply] = [x[0] for x in c.execute(REPLIES)]
    # Attributed to FactoryTrack, not to a person, and traceable to the batch.
    assert lines == [
        ("RAW", Decimal("-10"), "factorytrack", None, r["batch"]),
        ("QUARANTINE", Decimal("10"), "factorytrack", None, r["batch"]),
    ]
    [(decision, reason, ref, movement)] = decisions(engine)
    assert decision == "POSTED" and movement is None and ref.startswith("ledger movement ")
    assert reply["payload"]["decision"] == "POSTED"
    assert reply["payload"]["source_event_type"] == "quality.batch.quarantined"
    assert "from RAW to quarantine" in reason


def test_a_second_hold_of_the_same_batch_does_not_quarantine_it_twice(deliver, engine):
    r = roll(engine)
    deliver("factorytrack", "quality.batch.quarantined", hold(r))
    raw = balance(engine, r["material"], "RAW")
    deliver("factorytrack", "quality.batch.quarantined", hold(r, inspection=42))
    assert balance(engine, r["material"], "RAW") == raw
    first, second = decisions(engine)
    assert (first[0], second[0]) == ("POSTED", "NO_EFFECT")
    assert second[2] == first[2] and "held once" in second[1]


ORDER_WIP = text(
    "SELECT o.id, o.order_no, g.batch_no, m.code, m.uom FROM inventory_movement v "
    "JOIN sales_order o ON v.ref_type = 'sales_order' AND v.ref_id = o.id "
    "JOIN material m ON m.id = v.material_id "
    "JOIN supplier_po_line l ON l.material_id = m.id JOIN goods_receipt g ON g.supplier_po_line_id = l.id "
    "WHERE v.location = 'WIP' AND o.status = 'IN_PRODUCTION' "
    "GROUP BY o.id, o.order_no, g.batch_no, m.code, m.uom HAVING sum(v.quantity) >= 20 "
    "ORDER BY o.id, g.batch_no LIMIT 1"
)
ORDER_WIP_OF = text(
    "SELECT coalesce(sum(v.quantity), 0) FROM inventory_movement v JOIN material m ON m.id = v.material_id "
    "WHERE v.ref_type = 'sales_order' AND v.ref_id = :order AND m.code = :code AND v.location = 'WIP'"
)


def order_in_production(engine):
    with engine.connect() as c:
        row = c.execute(ORDER_WIP).one_or_none()
    assert row, "the test data has an order in production with received material in WIP"
    return {"order_id": row[0], "order": row[1], "batch": row[2], "material": row[3], "uom": row[4]}


def test_a_hold_in_production_moves_the_batch_from_the_orders_work_in_progress(deliver, engine):
    """Requirement changed 25 Dec (audit F2): the WIP leg is booked to the order whose WIP it takes, so the
    order's own WIP, which finishing and cancelling use, no longer counts the held material."""
    r = order_in_production(engine)
    wip = balance(engine, r["material"], "WIP")
    with engine.connect() as c:
        own = c.execute(ORDER_WIP_OF, {"order": r["order_id"], "code": r["material"]}).scalar()
    deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold(r, kind="CUTTING", station_code="CUT", order_ref=r["order"]),
    )
    assert balance(engine, r["material"], "WIP") == wip - 10
    assert "from WIP to quarantine" in decisions(engine)[0][1]
    with engine.connect() as c:
        assert c.execute(ORDER_WIP_OF, {"order": r["order_id"], "code": r["material"]}).scalar() == own - 10


def test_a_hold_in_production_without_an_order_or_beyond_its_wip_is_refused(deliver, engine):
    r = order_in_production(engine)
    before = ledger_rows(engine)
    deliver("factorytrack", "quality.batch.quarantined", hold(r, kind="CUTTING", station_code="CUT"))
    deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold(r, qty="99999", kind="CUTTING", station_code="CUT", order_ref=r["order"], inspection=42),
    )
    reasons = [reason for decision, reason, _, _ in decisions(engine) if decision == "REJECTED"]
    assert len(reasons) == 2 and "which order" in reasons[0] and "issued to" in reasons[1]
    assert ledger_rows(engine) == before


def test_an_order_with_held_work_in_progress_can_still_finish_production(deliver, engine, act, as_role):
    r = order_in_production(engine)
    wip = balance(engine, r["material"], "WIP")
    with engine.connect() as c:
        own = c.execute(ORDER_WIP_OF, {"order": r["order_id"], "code": r["material"]}).scalar()
    deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold(r, kind="CUTTING", station_code="CUT", order_ref=r["order"]),
    )
    manager = as_role("production.manager")
    order = manager.get(f"/api/v1/orders/{r['order_id']}").json()
    assert act(manager, order, "finish_production")["status"] == "QUALITY_CONTROL"
    with engine.connect() as c:
        assert c.execute(ORDER_WIP_OF, {"order": r["order_id"], "code": r["material"]}).scalar() == 0
    # 10 went to quarantine and the order consumed the rest of its own WIP; other orders' WIP is untouched.
    assert balance(engine, r["material"], "WIP") == wip - own


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"batch_code": "ROLL-NOT-RECEIVED"}, "No goods receipt"),
        ({"quantity": Decimal("99999999")}, "never goes below zero"),
        ({"quantity": None}, "does not say how much"),
        ({"uom": "M"}, "never converted"),
        ({"station_kind": "DISPATCH", "station_code": "DISP"}, "outside the raw stores and production"),
    ],
)
def test_a_hold_the_ledger_cannot_match_is_refused_with_the_reason(deliver, engine, change, says):
    r = roll(engine)
    before = ledger_rows(engine)
    deliver("factorytrack", "quality.batch.quarantined", hold(r, **change))
    [(decision, reason, _, _)] = decisions(engine)
    assert decision == "REJECTED" and says in reason
    assert ledger_rows(engine) == before


def test_a_hold_that_leaves_reserved_material_short_names_the_orders(
    deliver, engine, new_order, act, approve, merch, owner
):
    """An order reserves its material through the order flow; holding more than is free leaves it short."""
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    approve(owner, order["approval_id"], order["version"])
    order = act(merch, merch.get(f"/api/v1/orders/{order['id']}").json(), "check_materials")
    with engine.connect() as c:
        row = c.execute(RESERVED_RECEIPT, {"order": order["id"]}).first()
    assert row, "the order reserved a material that a goods receipt carries"
    batch, code, uom, free = row
    qty = max(Decimal(free), Decimal(0)) + 1
    assert qty <= balance(engine, code, "RAW"), "the material has unreserved stock to hold"
    deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold({"batch": batch, "material": code, "uom": uom}, qty=qty),
    )
    [(decision, reason, _, _)] = decisions(engine)
    assert decision == "POSTED" and "Reserved material is now short for" in reason
    with engine.connect() as c:
        [reply] = [x[0] for x in c.execute(REPLIES)]
    assert order["order_no"] in reply["payload"]["affected_orders"]


def test_a_release_on_the_floor_leaves_the_stock_in_quarantine(deliver, engine):
    r = roll(engine)
    deliver("factorytrack", "quality.batch.quarantined", hold(r))
    quarantine = balance(engine, r["material"], "QUARANTINE")
    release = QualityBatchReleased(
        **hold(r).model_dump(exclude={"disposition", "reason", "released_by"}),
        disposition="ACCEPT",
        reason="Hole cut out; rest checked",
        released_by="Quality Inspector",
    )
    deliver("factorytrack", "quality.batch.released", release)
    assert balance(engine, r["material"], "QUARANTINE") == quarantine
    _, (decision, reason, ref, _) = decisions(engine)
    assert decision == "NO_EFFECT" and "until a release disposition is approved" in reason
    assert ref == decisions(engine)[0][2]


def test_a_hold_of_a_batch_that_is_not_material_changes_nothing(deliver, engine):
    r = roll(engine)
    before = ledger_rows(engine)
    deliver("factorytrack", "quality.batch.quarantined", hold(r, material_ref=None))
    assert decisions(engine)[0][0] == "NO_EFFECT" and ledger_rows(engine) == before


def test_an_event_context_cannot_use_a_persons_permissions(app):
    from garmentos_contracts.events import build_event
    from textileflow.context import Context
    from textileflow.errors import Forbidden
    from textileflow.security import Perm

    env = build_event(
        hold({"batch": "X", "material": "M", "uom": "KG"}),
        event_type="quality.batch.quarantined",
        producer="factorytrack",
        factory_id=1,
        correlation_id="c",
        entity_type="batch",
        entity_id="X",
    )
    ctx = Context.for_event(None, env)  # type: ignore[arg-type]
    assert ctx.source == "factorytrack" and ctx.user.id is None
    with pytest.raises(Forbidden):
        ctx.require(Perm.STOCK_WRITE)
