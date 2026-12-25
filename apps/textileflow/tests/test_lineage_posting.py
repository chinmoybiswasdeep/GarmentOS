"""TextileFlow's decision on FactoryTrack's splits, merges and consumption, and what they do to its copies.

The ledger keeps material by location, not by label, so a split or merge in the stores or in production
changes no stock. Consumption is covered when the order's production has started (its material was issued
then). A part split from a received roll remembers the roll, so a later hold on the part finds its goods
receipt and moves the part's quantity to quarantine.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from garmentos_contracts.events import (
    ConsumedInput,
    LotPart,
    MaterialConsumed,
    MaterialMerged,
    MaterialSplit,
    QualityBatchQuarantined,
)
from sqlalchemy import text

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)

IN_STOCK_RECEIPT = text(
    "SELECT g.batch_no, m.code, m.uom FROM goods_receipt g "
    "JOIN supplier_po_line l ON l.id = g.supplier_po_line_id JOIN material m ON m.id = l.material_id "
    "WHERE (SELECT coalesce(sum(v.quantity), 0) FROM inventory_movement v "
    "       WHERE v.material_id = m.id AND v.location = 'RAW') >= 50 "
    "ORDER BY g.id LIMIT 1"
)
BALANCE = text(
    "SELECT coalesce(sum(v.quantity), 0) FROM inventory_movement v JOIN material m ON m.id = v.material_id "
    "WHERE m.code = :code AND v.location = :loc"
)
DECISIONS = text(
    "SELECT event_type, decision, reason, batch_code, movement_id FROM floor_observation ORDER BY id"
)
REPLIES = text(
    "SELECT envelope FROM outbox_event WHERE event_type = 'inventory.observation.decided' ORDER BY id"
)
COPIES = text("SELECT batch_code, quantity, status, received_as FROM floor_batch ORDER BY batch_code")
LEDGER = text("SELECT count(*) FROM inventory_movement")
ORDER_IN = text("SELECT order_no FROM sales_order WHERE status = :s ORDER BY id LIMIT 1")


@pytest.fixture
def roll(engine):
    with engine.connect() as c:
        row = c.execute(IN_STOCK_RECEIPT).one()
    return {"batch": row[0], "material": row[1], "uom": row[2]}


def q(engine, statement, **params):
    with engine.connect() as c:
        return [tuple(x) for x in c.execute(statement, params)]


def split(r, parts, remaining, kind="WAREHOUSE", lineage_id=5, parent=None, uom=None):
    return MaterialSplit(
        lineage_id=lineage_id,
        batch_code=parent or r["batch"],
        material_ref=r["material"],
        uom=uom or r["uom"],
        parts=[LotPart(batch_code=c, quantity=Decimal(v)) for c, v in parts],
        remaining=Decimal(remaining),
        station_code="WH-RAW" if kind == "WAREHOUSE" else "X",
        station_kind=kind,
        at=T0,
    )


def used(r, order_no, kind="CUTTING", output="BND-1", material=True):
    return MaterialConsumed(
        lineage_id=9,
        inputs=[
            ConsumedInput(
                batch_code=r["batch"],
                material_ref=r["material"] if material else None,
                quantity=Decimal(4),
                uom=r["uom"],
            )
        ],
        output_batch=output,
        order_ref=order_no,
        station_code="CUT",
        station_kind=kind,
        at=T0,
    )


def test_a_split_in_the_stores_changes_no_stock_and_the_answer_names_the_event(deliver, engine, roll):
    before = q(engine, LEDGER)
    assert (
        deliver(
            "factorytrack", "material.split", split(roll, [("PART-A", "10"), ("PART-B", "5")], "7")
        ).status_code
        == 202
    )
    [(kind, decision, reason, batch, movement)] = q(engine, DECISIONS)
    assert (kind, decision, batch, movement) == ("material.split", "NO_EFFECT", roll["batch"], None)
    assert f"keeps {roll['material']} by location (RAW)" in reason
    [(reply,)] = q(engine, REPLIES)
    assert reply["payload"]["lineage_id"] == 5 and reply["payload"]["source_event_type"] == "material.split"
    assert q(engine, LEDGER) == before
    copies = {c: (qty, status, origin) for c, qty, status, origin in q(engine, COPIES)}
    assert copies["PART-A"] == (Decimal("10.000"), "AVAILABLE", roll["batch"])
    assert copies["PART-B"] == (Decimal("5.000"), "AVAILABLE", roll["batch"])


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"kind": "DISPATCH"}, "outside the raw stores and production"),
        ({"uom": "PCS"}, "never converted"),
    ],
)
def test_a_split_the_ledger_cannot_follow_is_rejected(deliver, engine, roll, change, says):
    deliver("factorytrack", "material.split", split(roll, [("PART-A", "1")], "0", **change))
    [(_, decision, reason, _, _)] = q(engine, DECISIONS)
    assert decision == "REJECTED" and says in reason


def test_a_hold_on_a_split_part_finds_the_rolls_receipt_and_holds_only_the_part(deliver, engine, roll):
    deliver("factorytrack", "material.split", split(roll, [("PART-A", "10")], "40"))
    # A part of a part still leads back to the received roll.
    deliver(
        "factorytrack", "material.split", split(roll, [("PART-A1", "4")], "6", parent="PART-A", lineage_id=6)
    )
    raw = q(engine, BALANCE, code=roll["material"], loc="RAW")[0][0]
    hold = QualityBatchQuarantined(
        batch_code="PART-A1",
        inspection_id=77,
        disposition="REJECT",
        station_code="WH-RAW",
        material_ref=roll["material"],
        quantity=Decimal(4),
        uom=roll["uom"],
        station_kind="WAREHOUSE",
    )
    assert deliver("factorytrack", "quality.batch.quarantined", hold).status_code == 202
    *_, (kind, decision, reason, batch, _) = q(engine, DECISIONS)
    assert (kind, decision, batch) == ("quality.batch.quarantined", "POSTED", "PART-A1")
    assert q(engine, BALANCE, code=roll["material"], loc="RAW")[0][0] == raw - 4
    assert dict((c, o) for c, _, _, o in q(engine, COPIES))["PART-A1"] == roll["batch"]


def test_a_merge_of_parts_of_two_receipts_has_no_single_receipt(deliver, engine, roll):
    deliver("factorytrack", "material.split", split(roll, [("PART-A", "3")], "10"))
    merged = MaterialMerged(
        lineage_id=7,
        batch_code="MERGED-1",
        material_ref=roll["material"],
        uom=roll["uom"],
        quantity=Decimal(5),
        inputs=[
            LotPart(batch_code="PART-A", quantity=Decimal(3)),
            LotPart(batch_code="OTHER-ROLL", quantity=Decimal(2)),
        ],
        station_code="WH-RAW",
        station_kind="WAREHOUSE",
        at=T0,
    )
    deliver("factorytrack", "material.merged", merged)
    *_, (kind, decision, reason, batch, _) = q(engine, DECISIONS)
    assert (kind, decision, batch) == ("material.merged", "NO_EFFECT", "MERGED-1")
    copies = {c: (qty, status, origin) for c, qty, status, origin in q(engine, COPIES)}
    assert copies["PART-A"] == (Decimal("0.000"), "MERGED", roll["batch"])
    assert copies["MERGED-1"] == (Decimal("5.000"), "AVAILABLE", None)


def test_consumption_is_covered_only_for_an_order_in_production(deliver, engine, roll):
    started, waiting = (q(engine, ORDER_IN, s=s)[0][0] for s in ("IN_PRODUCTION", "MATERIAL_PENDING"))
    before = q(engine, LEDGER)
    deliver("factorytrack", "material.consumed", used(roll, started))
    deliver("factorytrack", "material.consumed", used(roll, waiting))
    deliver("factorytrack", "material.consumed", used(roll, None))
    deliver("factorytrack", "material.consumed", used(roll, started, kind="WAREHOUSE"))
    deliver("factorytrack", "material.consumed", used(roll, None, material=False))
    got = [(d, r) for _, d, r, _, _ in q(engine, DECISIONS)]
    assert got[0] == ("NO_EFFECT", f"Issued to production when order {started} started.")
    assert got[1][0] == "REJECTED" and "before production started" in got[1][1]
    assert got[2][0] == "REJECTED" and "without an order" in got[2][1]
    assert got[3][0] == "REJECTED" and "not in production" in got[3][1]
    assert got[4][0] == "NO_EFFECT" and "Not material batches" in got[4][1]
    assert q(engine, LEDGER) == before
    assert [r[0]["payload"]["lineage_id"] for r in q(engine, REPLIES)] == [9] * 5


def hold_of(roll, code, qty, inspection_id=81):
    return QualityBatchQuarantined(
        batch_code=code,
        inspection_id=inspection_id,
        disposition="REJECT",
        station_code="WH-RAW",
        material_ref=roll["material"],
        quantity=Decimal(qty),
        uom=roll["uom"],
        station_kind="WAREHOUSE",
    )


def test_a_part_split_from_a_roll_already_in_quarantine_is_not_quarantined_twice(deliver, engine, roll):
    """Audit F1: roll held (posted), released on the floor (stock stays in quarantine), split, part held."""
    raw = q(engine, BALANCE, code=roll["material"], loc="RAW")[0][0]
    quarantine = q(engine, BALANCE, code=roll["material"], loc="QUARANTINE")[0][0]
    deliver("factorytrack", "quality.batch.quarantined", hold_of(roll, roll["batch"], "10"))
    assert q(engine, BALANCE, code=roll["material"], loc="RAW")[0][0] == raw - 10
    deliver("factorytrack", "material.split", split(roll, [("PART-Q", "4")], "6", lineage_id=11))
    deliver("factorytrack", "quality.batch.quarantined", hold_of(roll, "PART-Q", "4", inspection_id=82))
    *_, (kind, decision, reason, batch, _) = q(engine, DECISIONS)
    assert (kind, decision, batch) == ("quality.batch.quarantined", "NO_EFFECT", "PART-Q")
    assert "already in quarantine" in reason
    assert q(engine, BALANCE, code=roll["material"], loc="RAW")[0][0] == raw - 10
    assert q(engine, BALANCE, code=roll["material"], loc="QUARANTINE")[0][0] == quarantine + 10


def test_the_floor_hold_ledger_key_names_the_factory(deliver, engine, roll):
    """Audit F5: batch codes are unique per factory, the ledger's keys across all factories."""
    deliver("factorytrack", "quality.batch.quarantined", hold_of(roll, roll["batch"], "2"))
    keys = q(
        engine,
        text("SELECT idempotency_key FROM inventory_movement WHERE idempotency_key LIKE 'floor-hold:%'"),
    )
    assert sorted(k for (k,) in keys) == [
        f"floor-hold:1:{roll['batch']}:in",
        f"floor-hold:1:{roll['batch']}:out",
    ]


def test_a_merge_inherits_the_hold_only_when_every_input_was_held(deliver, engine, roll):
    deliver("factorytrack", "quality.batch.quarantined", hold_of(roll, roll["batch"], "10"))
    deliver("factorytrack", "material.split", split(roll, [("P1", "2"), ("P2", "2")], "6", lineage_id=12))

    def merge(code, inputs, lineage_id):
        return MaterialMerged(
            lineage_id=lineage_id,
            batch_code=code,
            material_ref=roll["material"],
            uom=roll["uom"],
            quantity=sum((Decimal(v) for _, v in inputs), Decimal(0)),
            inputs=[LotPart(batch_code=c, quantity=Decimal(v)) for c, v in inputs],
            station_code="WH-RAW",
            station_kind="WAREHOUSE",
            at=T0,
        )

    deliver("factorytrack", "material.merged", merge("M-HELD", [("P1", "2"), ("P2", "2")], 13))
    deliver("factorytrack", "material.merged", merge("M-MIXED", [(roll["batch"], "1"), ("FRESH", "1")], 14))
    held = dict(q(engine, text("SELECT batch_code, quarantined_by FROM floor_batch")))
    assert held["P1"] and held["P2"] and held["M-HELD"] == held["P1"]
    assert held["M-MIXED"] is None
