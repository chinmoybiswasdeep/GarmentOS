"""FactoryTrack tells the stock owner what it observed and shows the stock owner's answer on each movement.

The observations go out through the real outbox; TextileFlow's answer arrives as a signed event, as its relay
sends it. TextileFlow's own rules for the answer are tested in apps/textileflow/tests/test_floor_posting.py.
"""

from __future__ import annotations

import pytest
from garmentos_contracts.events import InventoryObservationDecided

MATERIAL_ROLL = {
    "code": "ROLL-77001",
    "description": "Single jersey, black",
    "quantity": "20",
    "uom": "KG",
    "station": "WH-RAW",
    "material_ref": "MAT-005",
    "order_ref": "SO-9001",
}


def observations(sql, kind):
    return [r[0] for r in sql("SELECT envelope FROM outbox_event WHERE event_type = :k ORDER BY id", k=kind)]


def postings(sql):
    """Decisions kept on ROLL-77001's movements (the demo data has its own, marked NOT_SENT)."""
    return sql(
        "SELECT p.decision FROM movement_posting p JOIN movement m ON m.id = p.movement_id "
        "JOIN batch b ON b.id = m.batch_id WHERE b.code = 'ROLL-77001' ORDER BY p.movement_id"
    )


def answer(
    observation, decision="NO_EFFECT", reason="Booked by goods receipt GRN-0001.", ref="GRN-0001", **change
):
    payload = observation["payload"]
    fields = {
        "source_event_id": observation["event_id"],
        "source_event_type": observation["event_type"],
        "batch_code": payload["batch_code"],
        "movement_id": payload["movement_id"],
        "decision": decision,
        "reason": reason,
        "ledger_ref": ref,
    }
    return InventoryObservationDecided(**{**fields, **change})


@pytest.fixture
def roll(as_user):
    logistics = as_user("logistics")
    assert logistics.post("/api/v1/batches", json=MATERIAL_ROLL).status_code == 201
    r = logistics.post(
        "/api/v1/batches/ROLL-77001/move", json={"station": "CUT", "note": "Issued for cutting"}
    )
    assert r.status_code == 200, r.text
    return logistics


def test_each_observation_carries_its_movement_and_the_station_kinds(roll, sql):
    [registered] = observations(sql, "material.received")
    [moved] = observations(sql, "material.moved")
    movements = sql(
        "SELECT m.id, m.source FROM movement m JOIN batch b ON b.id = m.batch_id WHERE b.code = 'ROLL-77001' ORDER BY m.id"
    )
    assert registered["payload"]["movement_id"] == movements[0][0] and movements[0][1] == "REGISTERED"
    assert registered["payload"]["station_kind"] == "WAREHOUSE"
    assert moved["payload"]["movement_id"] == movements[1][0]
    assert moved["payload"]["material_ref"] == "MAT-005"
    assert (moved["payload"]["from_kind"], moved["payload"]["to_kind"]) == ("WAREHOUSE", "CUTTING")


def test_a_movement_is_pending_until_the_stock_owner_answers_then_shows_the_answer(roll, deliver, sql):
    shown = roll.get("/api/v1/batches/ROLL-77001").json()["movements"]
    assert [m["posting"]["status"] for m in shown] == ["PENDING", "PENDING"]

    [registered] = observations(sql, "material.received")
    [moved] = observations(sql, "material.moved")
    assert (
        deliver("textileflow", "inventory.observation.decided", answer(registered)).json()["outcome"]
        == "APPLIED"
    )
    rejected = answer(
        moved,
        "REJECTED",
        "Order SO-9001 is MATERIAL_PENDING: material reached CUT before production started.",
        None,
    )
    assert deliver("textileflow", "inventory.observation.decided", rejected).status_code == 202

    shown = roll.get("/api/v1/batches/ROLL-77001").json()["movements"]
    assert [(m["posting"]["status"], m["posting"]["ledger_ref"]) for m in shown] == [
        ("NO_EFFECT", "GRN-0001"),
        ("REJECTED", None),
    ]
    assert "before production started" in shown[1]["posting"]["reason"]
    recent = roll.get("/api/v1/floor").json()["recent"]
    assert {m["posting"]["status"] for m in recent if m["batch"] == "ROLL-77001"} == {"NO_EFFECT", "REJECTED"}


def test_a_decision_is_kept_once_and_a_second_answer_is_stale(roll, deliver, sql):
    [registered] = observations(sql, "material.received")
    first = deliver("textileflow", "inventory.observation.decided", answer(registered))
    again = deliver("textileflow", "inventory.observation.decided", None, envelope=first.envelope)
    assert again.json()["duplicate"] is True
    other = deliver(
        "textileflow", "inventory.observation.decided", answer(registered, "REJECTED", "changed", None)
    )
    assert other.json()["outcome"] == "STALE"
    assert postings(sql) == [("NO_EFFECT",)]


@pytest.mark.parametrize(
    "change", [{"movement_id": 999999}, {"batch_code": "ROLL-OTHER"}, {"movement_id": None}]
)
def test_an_answer_about_a_movement_we_do_not_have_changes_nothing(roll, deliver, sql, change):
    [registered] = observations(sql, "material.received")
    r = deliver("textileflow", "inventory.observation.decided", answer(registered, **change))
    assert r.json()["outcome"] == "NO_MATCH"
    assert postings(sql) == []


def test_an_answer_for_another_factory_does_not_touch_ours(roll, deliver, sql):
    [registered] = observations(sql, "material.received")
    r = deliver("textileflow", "inventory.observation.decided", answer(registered), factory_id=2)
    assert r.json()["outcome"] == "NO_MATCH"
    assert postings(sql) == []


def test_only_the_stock_owner_may_answer(roll, deliver, sql):
    [registered] = observations(sql, "material.received")
    r = deliver("visionqc", "inventory.observation.decided", answer(registered))
    assert r.status_code == 422 and r.json()["code"] == "wrong_producer"
    assert postings(sql) == []


def test_a_decision_is_never_rewritten(roll, deliver, sql):
    [registered] = observations(sql, "material.received")
    deliver("textileflow", "inventory.observation.decided", answer(registered))
    with pytest.raises(Exception, match="append-only"):
        sql("UPDATE movement_posting SET reason = 'changed'")


def test_movements_loaded_with_the_demo_data_say_they_were_never_sent(as_user, sql):
    shown = as_user("logistics").get("/api/v1/batches/ROLL-24001").json()["movements"]
    assert [m["posting"]["status"] for m in shown] == ["NOT_SENT"]
    unanswered = sql(
        "SELECT count(*) FROM movement m LEFT JOIN movement_posting p ON p.movement_id = m.id WHERE p.movement_id IS NULL"
    )
    assert unanswered[0][0] == 0


def test_a_hold_tells_the_stock_owner_what_is_held_and_where(as_user, deliver, sql):
    from garmentos_contracts.events import QualityReviewCompleted

    assert as_user("logistics").post("/api/v1/batches", json=MATERIAL_ROLL).status_code == 201
    review = QualityReviewCompleted(
        inspection_id=51,
        batch_ref="ROLL-77001",
        order_ref=None,
        model_decision="MANUAL_REVIEW",
        disposition="REJECT",
        reviewer_id=7,
        model_version="patchcore-test",
    )
    assert deliver("visionqc", "quality.review.completed", review).json()["outcome"] == "APPLIED"
    [held] = observations(sql, "quality.batch.quarantined")
    assert {k: held["payload"][k] for k in ("material_ref", "quantity", "uom", "station_kind")} == {
        "material_ref": "MAT-005",
        "quantity": "20.000",
        "uom": "KG",
        "station_kind": "WAREHOUSE",
    }


def test_the_answer_to_a_hold_is_ignored_not_unmatched(roll, deliver, sql):
    """TextileFlow answers holds and releases too; they are not movements, so FactoryTrack records the answer
    as ignored (since 24 Dec 2026; it was NO_MATCH, which read as a lost reference in a trace)."""
    [registered] = observations(sql, "material.received")
    hold = answer(registered, movement_id=None, source_event_type="quality.batch.quarantined")
    assert deliver("textileflow", "inventory.observation.decided", hold).json()["outcome"] == "IGNORED"
    assert postings(sql) == []
