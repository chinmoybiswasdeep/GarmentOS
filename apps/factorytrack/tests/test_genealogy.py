"""Material genealogy through the API: split, merge, produce, consume, rework and ship, with the conservation
and cycle check run after each, and the refusals that keep the quantities honest."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from garmentos_contracts.events import InventoryObservationDecided


@pytest.fixture
def ops(as_user):
    return as_user("logistics")


def ok(r, status=200):
    assert r.status_code == status, r.text
    return r.json()


def batch(c, code):
    return ok(c.get(f"/api/v1/batches/{code}"))


def checked(c):
    """The check passes, and returns its counts."""
    result = ok(c.get("/api/v1/genealogy/check"))
    assert result["ok"], result["problems"]
    return result


def events(sql, kind):
    return [
        row[0]["payload"]
        for row in sql("SELECT envelope FROM outbox_event WHERE event_type = :k ORDER BY id", k=kind)
    ]


def split(c, code, parts, note="Cut into smaller rolls"):
    return c.post(
        f"/api/v1/batches/{code}/split",
        json={"parts": [{"code": k, "quantity": v} for k, v in parts], "note": note},
    )


def test_the_demo_data_is_conserved_from_the_start(ops):
    result = checked(ops)
    assert result["batches"] == result["events"] == result["entries"] == 8
    assert result["edges"] == 0


def test_a_split_keeps_the_total_and_names_its_parts(ops, sql):
    view = ok(split(ops, "ROLL-24001", [("ROLL-24001-A", "10"), ("ROLL-24001-B", "6.4")]))
    assert view["batch"]["quantity"] == "5.000" and view["batch"]["status"] == "AVAILABLE"
    assert {(x["from"], x["to"]) for x in view["children"]} == {
        ("ROLL-24001", "ROLL-24001-A"),
        ("ROLL-24001", "ROLL-24001-B"),
    }
    assert [(h["op"], h["change"], h["balance"]) for h in view["history"]] == [
        ("RECEIVE", "21.400", "21.400"),
        ("SPLIT", "-16.400", "5.000"),
    ]
    assert view["balanced"] and view["history"][1]["posting"]["status"] == "PENDING"
    part = batch(ops, "ROLL-24001-A")
    assert (part["quantity"], part["uom"], part["station"], part["material_ref"]) == (
        "10.000",
        "KG",
        "WH-RAW",
        "MAT-011",  # the seed rolls name materials the TextileFlow demo ledger holds (since 24 Dec 2026)
    )
    # The part's first movement is not an observation of its own: TextileFlow decides the split.
    assert part["movements"][0]["source"] == "LINEAGE"
    assert part["movements"][0]["posting"]["status"] == "NOT_SENT"
    assert ok(ops.get("/api/v1/batches/ROLL-24001-A/lineage"))["parents"] == [
        {"from": "ROLL-24001", "to": "ROLL-24001-A", "event": view["history"][1]["id"]}
    ]
    [sent] = events(sql, "material.split")
    assert sent["batch_code"] == "ROLL-24001" and Decimal(sent["remaining"]) == Decimal("5")
    assert [(p["batch_code"], Decimal(p["quantity"])) for p in sent["parts"]] == [
        ("ROLL-24001-A", Decimal("10")),
        ("ROLL-24001-B", Decimal("6.4")),
    ]
    assert sent["station_kind"] == "WAREHOUSE" and sent["lineage_id"] == view["history"][1]["id"]
    checked(ops)

    # Splitting the rest closes the parent; nothing more can be done with it.
    gone = ok(split(ops, "ROLL-24001", [("ROLL-24001-C", "5")]))["batch"]
    assert (gone["quantity"], gone["status"]) == ("0.000", "SPLIT")
    assert split(ops, "ROLL-24001", [("ROLL-24001-D", "1")]).json()["code"] == "gone"
    assert checked(ops)["edges"] == 3


@pytest.mark.parametrize(
    ("parts", "status", "code"),
    [
        ([("ROLL-24002-A", "22.151")], 422, "more_than_there"),
        ([("ROLL-24002-A", "11"), ("ROLL-24002-B", "11.2")], 422, "more_than_there"),
        ([("ROLL-24003", "1")], 409, "duplicate_code"),
        ([("ROLL-24002-A", "1"), ("roll-24002-a", "1")], 409, "duplicate_code"),
        ([("x", "1")], 422, "bad_code"),
        ([("ROLL-24002-A", "0")], 422, "invalid"),
        ([("ROLL-24002-A", "1.0005")], 422, "invalid"),
    ],
)
def test_a_split_is_refused_when_it_would_not_add_up(ops, sql, parts, status, code):
    r = split(ops, "ROLL-24002", parts)
    assert r.status_code == status, r.text
    if code != "invalid":
        assert r.json()["code"] == code
    assert batch(ops, "ROLL-24002")["quantity"] == "22.150"
    assert events(sql, "material.split") == []
    checked(ops)


def test_a_held_batch_and_other_roles_cannot_change_lineage(ops, as_user, sql):
    sql("UPDATE batch SET status = 'QUARANTINED', held_inspections = '[41]' WHERE code = 'ROLL-24003'")
    assert split(ops, "ROLL-24003", [("ROLL-24003-A", "1")]).json()["code"] == "on_hold"
    for who in ("merchandiser", "quality", "auditor"):
        assert split(as_user(who), "ROLL-24002", [("ROLL-24002-A", "1")]).status_code == 403
    assert split(ops, "ROLL-24002", [("ROLL-24002-A", "1")], note="").json()["code"] == "note_required"


def test_a_merge_puts_like_batches_under_one_label(ops, sql):
    ok(split(ops, "ROLL-24002", [("ROLL-24002-A", "10"), ("ROLL-24002-B", "12.15")]))
    view = ok(
        ops.post(
            "/api/v1/genealogy/merge",
            json={
                "inputs": [
                    {"code": "ROLL-24002-A", "quantity": "10"},
                    {"code": "ROLL-24002-B", "quantity": "5"},
                ],
                "code": "ROLL-24002-M",
                "note": "Two short ends on one roll",
            },
        ),
        201,
    )
    assert (view["batch"]["quantity"], view["batch"]["material_ref"]) == (
        "15.000",
        "MAT-003",
    )  # seed material since 24 Dec 2026
    assert {x["from"] for x in view["parents"]} == {"ROLL-24002-A", "ROLL-24002-B", "ROLL-24002"}
    a, b = batch(ops, "ROLL-24002-A"), batch(ops, "ROLL-24002-B")
    assert (a["quantity"], a["status"]) == ("0.000", "MERGED")
    assert (b["quantity"], b["status"]) == ("7.150", "AVAILABLE")
    [sent] = events(sql, "material.merged")
    assert sent["batch_code"] == "ROLL-24002-M" and Decimal(sent["quantity"]) == 15
    assert [x["batch_code"] for x in sent["inputs"]] == ["ROLL-24002-A", "ROLL-24002-B"]
    checked(ops)


def test_a_merge_is_refused_across_materials_stations_or_more_than_there(ops):
    def merge(inputs, code="MRG-1"):
        return ops.post(
            "/api/v1/genealogy/merge",
            json={"inputs": [{"code": k, "quantity": v} for k, v in inputs], "code": code, "note": "Merge"},
        )

    assert merge([("ROLL-24001", "1"), ("ROLL-24002", "1")]).json()["code"] == "not_alike"  # two materials
    ok(split(ops, "ROLL-24002", [("ROLL-24002-A", "2")]))
    ok(ops.post("/api/v1/batches/ROLL-24002-A/move", json={"station": "FAB-IN", "note": "To inspection"}))
    assert merge([("ROLL-24002", "1"), ("ROLL-24002-A", "1")]).json()["code"] == "not_alike"  # two stations
    ok(ops.post("/api/v1/batches/ROLL-24002-A/move", json={"station": "WH-RAW", "note": "Back"}))
    assert merge([("ROLL-24002", "1"), ("ROLL-24002-A", "3")]).json()["code"] == "more_than_there"
    assert merge([("ROLL-24002", "1"), ("ROLL-24002", "1")]).json()["code"] == "repeated_input"
    assert merge([("ROLL-24002", "1")]).status_code == 422
    assert (
        merge([("ROLL-24002", "1"), ("ROLL-24002-A", "1")], code="ROLL-24001").json()["code"]
        == "duplicate_code"
    )
    checked(ops)


def test_production_uses_material_and_labels_what_it_made(ops, sql):
    view = ok(
        ops.post(
            "/api/v1/genealogy/produce",
            json={
                "station": "CUT",
                "inputs": [{"code": "ROLL-24004", "quantity": "12.5"}],
                "output": {
                    "code": "BND-40001",
                    "description": "Cut bundle, hoodie body, grey M",
                    "quantity": "60",
                    "uom": "PCS",
                },
                "note": "Cut 60 bodies",
            },
        ),
        201,
    )
    assert (view["batch"]["code"], view["batch"]["quantity"], view["batch"]["uom"]) == (
        "BND-40001",
        "60.000",
        "PCS",
    )
    assert view["batch"]["material_ref"] is None and view["batch"]["station"] == "CUT"
    assert view["parents"] == [{"from": "ROLL-24004", "to": "BND-40001", "event": view["history"][0]["id"]}]
    assert batch(ops, "ROLL-24004")["quantity"] == "12.100"
    [used] = events(sql, "material.consumed")
    assert used["output_batch"] == "BND-40001" and used["station_kind"] == "CUTTING"
    assert [
        (i["batch_code"], i["material_ref"], Decimal(i["quantity"]), i["uom"]) for i in used["inputs"]
    ] == [("ROLL-24004", "MAT-012", Decimal("12.5"), "KG")]
    made = [e for e in events(sql, "material.received") if e["batch_code"] == "BND-40001"]
    assert len(made) == 1 and made[0]["material_ref"] is None and made[0]["station_kind"] == "CUTTING"
    checked(ops)

    # Using the rest with nothing labelled closes the roll.
    ok(
        ops.post(
            "/api/v1/genealogy/produce",
            json={
                "station": "CUT",
                "inputs": [{"code": "ROLL-24004", "quantity": "12.1"}],
                "note": "Cutting waste",
            },
        ),
        201,
    )
    roll = batch(ops, "ROLL-24004")
    assert (roll["quantity"], roll["status"]) == ("0.000", "CONSUMED")
    assert events(sql, "material.consumed")[1]["output_batch"] is None
    assert checked(ops)["edges"] == 1


def test_production_is_refused_away_from_production_or_from_elsewhere(ops):
    def produce(station, code, qty="1"):
        return ops.post(
            "/api/v1/genealogy/produce",
            json={"station": station, "inputs": [{"code": code, "quantity": qty}], "note": "Use"},
        )

    assert produce("WH-RAW", "ROLL-24001").json()["code"] == "not_production"
    assert produce("CUT", "ROLL-24001").json()["code"] == "elsewhere"
    assert produce("CUT", "ROLL-24004", "24.601").json()["code"] == "more_than_there"
    assert batch(ops, "ROLL-24004")["quantity"] == "24.600"
    checked(ops)


def test_rework_records_scrap_and_shipping_closes_the_batch(ops):
    view = ok(
        ops.post("/api/v1/batches/BND-31003/rework", json={"passed": "28", "note": "Two pieces scrapped"})
    )
    assert view["batch"]["quantity"] == "28.000"
    assert [(h["op"], h["change"]) for h in view["history"]][-1] == ("REWORK", "-2.000")
    assert view["history"][-1]["posting"] is None  # recorded here only
    assert ops.post("/api/v1/batches/BND-31003/rework", json={"passed": "29", "note": "x"}).status_code == 422
    assert (
        ops.post("/api/v1/batches/ROLL-24001/rework", json={"passed": "1", "note": "Rework"}).json()["code"]
        == "not_production"
    )

    assert (
        ops.post("/api/v1/batches/CTN-50001/ship", json={"note": "Truck 4"}).json()["code"]
        == "not_at_dispatch"
    )
    ok(ops.post("/api/v1/batches/CTN-50001/move", json={"station": "DISP", "note": "Loaded for dispatch"}))
    shipped = ok(ops.post("/api/v1/batches/CTN-50001/ship", json={"note": "Truck 4"}))["batch"]
    assert (shipped["quantity"], shipped["status"]) == ("0.000", "SHIPPED")
    assert ops.post("/api/v1/batches/CTN-50001/ship", json={"note": "Again"}).json()["code"] == "gone"
    task = ops.post("/api/v1/transport/tasks", json={"origin": "DISP", "dest": "WH-FG", "batch": "CTN-50001"})
    assert task.json()["code"] == "batch_gone"
    moved = ops.post("/api/v1/batches/CTN-50001/move", json={"station": "WH-FG", "note": "Back"})
    assert moved.json()["code"] == "gone"
    checked(ops)


def test_the_label_of_a_batch_that_is_gone_moves_nothing(ops, device, sql):
    ok(split(ops, "ROLL-24001", [("ROLL-24001-A", "21.4")]))
    read = device("QR-CUT").post(
        "/api/v1/device/scans",
        json={
            "event_id": str(uuid.uuid4()),
            "label": "ROLL-24001",
            "scanned_at": datetime.now(UTC).isoformat(),
        },
    )
    assert read.status_code == 201 and read.json()["outcome"] == "GONE"
    assert batch(ops, "ROLL-24001")["station"] == "WH-RAW"
    assert events(sql, "material.moved") == []
    alerts = ok(ops.get("/api/v1/floor"))["alerts"]
    assert any(a["kind"] == "GONE" and a["subject"] == "ROLL-24001" for a in alerts)
    checked(ops)


def test_the_check_finds_a_cycle_or_quantities_that_do_not_add_up(ops, sql):
    ok(split(ops, "ROLL-24001", [("ROLL-24001-A", "10")]))
    # Lineage is append-only.
    with pytest.raises(Exception, match="append-only"):
        sql("UPDATE lineage_entry SET quantity = 1")
    with pytest.raises(Exception, match="append-only"):
        sql("DELETE FROM lineage_event")
    # Written around the API: a split that makes the parent from its own part.
    ids = dict(sql("SELECT code, id FROM batch WHERE code IN ('ROLL-24001', 'ROLL-24001-A')"))
    [(event,)] = sql(
        "INSERT INTO lineage_event (factory_id, op, station_id, user_name, at) "
        "SELECT 1, 'SPLIT', station_id, 'tamper', now() FROM batch WHERE code = 'ROLL-24001' RETURNING id"
    )
    sql(
        "INSERT INTO lineage_entry (event_id, factory_id, batch_id, direction, quantity, uom) VALUES "
        "(:e, 1, :a, 'OUT', 2, 'KG'), (:e, 1, :p, 'IN', 3, 'KG')",
        e=event,
        a=ids["ROLL-24001-A"],
        p=ids["ROLL-24001"],
    )
    result = ok(ops.get("/api/v1/genealogy/check"))
    assert not result["ok"]
    text = " | ".join(result["problems"])
    assert "comes back to itself" in text
    assert f"Event {event} (SPLIT): out and in differ" in text
    assert "ROLL-24001: holds 11.400 KG, its entries add up to 14.400" in text
    assert "ROLL-24001: brought into being 2 times" in text


def test_textileflow_answer_on_a_split_is_kept_once(ops, deliver):
    view = ok(split(ops, "ROLL-24001", [("ROLL-24001-A", "10")]))
    lineage_id = view["history"][1]["id"]
    answer = InventoryObservationDecided(
        source_event_id="00000000-0000-4000-8000-000000000001",
        source_event_type="material.split",
        batch_code="ROLL-24001",
        decision="NO_EFFECT",
        reason="Split at WH-RAW: the ledger keeps MAT-011 by location (RAW), not by label.",
        lineage_id=lineage_id,
    )
    first = deliver("textileflow", "inventory.observation.decided", answer)
    assert first.json()["outcome"] == "APPLIED"
    again = deliver("textileflow", "inventory.observation.decided", answer)
    assert again.json()["outcome"] == "STALE"
    posting = ok(ops.get("/api/v1/batches/ROLL-24001/lineage"))["history"][1]["posting"]
    assert (posting["status"], posting["reason"]) == ("NO_EFFECT", answer.reason)
    stray = answer.model_copy(update={"lineage_id": 999999})
    assert deliver("textileflow", "inventory.observation.decided", stray).json()["outcome"] == "NO_MATCH"
    recent = ok(ops.get("/api/v1/genealogy/events"))
    assert recent[0]["id"] == lineage_id and recent[0]["posting"]["status"] == "NO_EFFECT"
    assert ok(ops.get("/api/v1/genealogy/check"))["postings"] == {
        "announced": 1,
        "decided": {"NO_EFFECT": 1},
        "pending": 0,
    }


def test_the_reconciliation_source_lists_what_the_floor_observed_for_those_who_may_read_it(ops, as_user, sql):
    ok(split(ops, "ROLL-24001", [("ROLL-24001-A", "10")]))
    sql("UPDATE batch SET status = 'QUARANTINED', held_inspections = '[41]' WHERE code = 'ROLL-24003'")
    ok(
        as_user("quality").post(
            "/api/v1/batches/ROLL-24003/release", json={"reason": "Checked by hand, fine"}
        )
    )
    src = ok(as_user("auditor").get("/api/v1/reconciliation/source"))
    batches = {b["code"]: b for b in src["batches"]}
    assert (
        batches["ROLL-24001"]["quantity"] == "11.400" and batches["ROLL-24001"]["station_kind"] == "WAREHOUSE"
    )
    assert [(e["op"], e["posting"]) for e in src["lineage"]] == [("SPLIT", "PENDING")]
    assert {m["posting"] for m in src["movements"]} >= {"NOT_SENT"}
    assert [(r["batch"], r["inspections"]) for r in src["releases"]] == [("ROLL-24003", [41])]
    for who in ("logistics", "quality", "merchandiser"):
        assert as_user(who).get("/api/v1/reconciliation/source").status_code == 403
