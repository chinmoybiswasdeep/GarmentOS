"""The reconciliation report: each check finds what it should, counts recent answers as waiting, and says
when a source cannot be reached instead of reporting it as empty."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from textileflow.services.reconciliation import compare

AT = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
OLD = (AT - timedelta(hours=1)).isoformat()
NEW = (AT - timedelta(minutes=2)).isoformat()


def ft(**change) -> dict:
    data = {
        "as_of": AT.isoformat(),
        "limit": 5000,
        "batches": [
            {
                "code": "ROLL-1",
                "material_ref": "MAT-1",
                "order_ref": None,
                "quantity": "10.000",
                "uom": "KG",
                "status": "AVAILABLE",
                "station": "WH-RAW",
                "station_kind": "WAREHOUSE",
                "held_inspections": [],
            },
        ],
        "movements": [
            {
                "id": 1,
                "batch": "ROLL-1",
                "source": "REGISTERED",
                "at": OLD,
                "posting": "NO_EFFECT",
                "decided_at": OLD,
            }
        ],
        "lineage": [],
        "releases": [],
        "orders": [{"order_no": "SO-1", "status": "IN_PRODUCTION", "as_of": OLD}],
    }
    data.update(change)
    return {"ok": True, "data": data}


def vq(reviews=()) -> dict:
    return {"ok": True, "data": {"as_of": AT.isoformat(), "limit": 5000, "reviews": list(reviews)}}


def tf(**change) -> dict:
    data = {
        "observations": [
            {
                "event_type": "material.received",
                "movement_id": 1,
                "lineage_id": None,
                "batch": "ROLL-1",
                "decision": "NO_EFFECT",
            }
        ],
        "copies": {
            "ROLL-1": {
                "station": "WH-RAW",
                "quantity": Decimal("10.000"),
                "status": "AVAILABLE",
                "updated_at": AT,
            }
        },
        "inspections": {},
        "orders": {"SO-1": "IN_PRODUCTION"},
        "materials": {"MAT-1": "KG"},
        "balances": {("MAT-1", "RAW"): Decimal("50"), ("MAT-1", "QUARANTINE"): Decimal("0")},
        "reserved": {"MAT-1": [("SO-1", Decimal("20"))]},
    }
    data.update(change)
    return data


def report(t=None, f=None, v=None) -> dict:
    return {c.key: c.view() for c in compare(t or tf(), f or ft(), v or vq(), AT)}


def test_records_that_agree_report_no_discrepancy():
    r = report()
    assert {k: c["status"] for k, c in r.items()} == {k: "AGREE" for k in r}
    assert r["movements"]["compared"] == 1 and r["batch_copies"]["compared"] == 1


def test_an_unanswered_movement_is_waiting_then_a_discrepancy_with_the_right_repair():
    fresh = ft(
        movements=[
            *ft()["data"]["movements"],
            {
                "id": 2,
                "batch": "ROLL-1",
                "source": "SCAN",
                "at": NEW,
                "posting": "PENDING",
                "decided_at": None,
            },
        ]
    )
    assert (report(f=fresh)["movements"]["waiting"], report(f=fresh)["movements"]["status"]) == (1, "AGREE")

    lost = ft(
        movements=[
            *ft()["data"]["movements"],
            {
                "id": 2,
                "batch": "ROLL-1",
                "source": "SCAN",
                "at": OLD,
                "posting": "PENDING",
                "decided_at": None,
            },
        ]
    )
    [p] = report(f=lost)["movements"]["problems"]
    assert p["found"] == "TextileFlow has no record of it." and "FactoryTrack's Event delivery" in p["action"]

    decided = tf(
        observations=[
            *tf()["observations"],
            {
                "event_type": "material.moved",
                "movement_id": 2,
                "lineage_id": None,
                "batch": "ROLL-1",
                "decision": "REJECTED",
            },
        ]
    )
    [p] = report(t=decided, f=lost)["movements"]["problems"]
    assert "TextileFlow decided REJECTED, but FactoryTrack has no answer" in p["found"]
    assert "TextileFlow's Event delivery" in p["action"]


def test_answers_that_differ_or_exist_on_one_side_only_are_reported():
    differ = ft(
        movements=[
            {
                "id": 1,
                "batch": "ROLL-1",
                "source": "REGISTERED",
                "at": OLD,
                "posting": "POSTED",
                "decided_at": OLD,
            }
        ]
    )
    [p] = report(f=differ)["movements"]["problems"]
    assert p["found"] == "FactoryTrack shows POSTED; TextileFlow decided NO_EFFECT."
    orphan = tf(
        observations=[
            *tf()["observations"],
            {
                "event_type": "material.split",
                "movement_id": None,
                "lineage_id": 9,
                "batch": "ROLL-1",
                "decision": "NO_EFFECT",
            },
        ]
    )
    [p] = report(t=orphan)["lineage"]["problems"]
    assert p["subject"] == "lineage 9 of ROLL-1" and "does not list it" in p["found"]
    # Seeded movements that were never sent are not expected to have an answer.
    unsent = ft(
        movements=[
            {
                "id": 1,
                "batch": "ROLL-1",
                "source": "REGISTERED",
                "at": OLD,
                "posting": "NOT_SENT",
                "decided_at": None,
            }
        ]
    )
    r = report(t=tf(observations=[]), f=unsent)["movements"]
    assert (r["compared"], r["status"]) == (0, "AGREE")


def test_a_rejection_must_be_held_on_the_floor_and_a_hold_answered_by_the_ledger():
    rejected = vq(
        [
            {
                "inspection_id": 41,
                "batch_ref": "ROLL-1",
                "order_ref": None,
                "disposition": "REJECT",
                "reviewed_at": OLD,
                "reinspection_of": None,
            }
        ]
    )
    [p] = report(v=rejected)["holds"]["problems"]
    assert p["subject"] == "Inspection 41 of ROLL-1" and "never held" in p["found"]

    held = ft(batches=[{**ft()["data"]["batches"][0], "status": "QUARANTINED", "held_inspections": [41]}])
    [p] = report(
        t=tf(copies={"ROLL-1": {**tf()["copies"]["ROLL-1"], "status": "QUARANTINED"}}), f=held, v=rejected
    )["holds"]["problems"]
    assert p["found"] == "On hold on the floor, but TextileFlow has no decision on the hold."

    released = ft(releases=[{"batch": "ROLL-1", "inspections": [41], "at": OLD}])
    assert report(v=rejected, f=released)["holds"]["status"] == "AGREE"
    elsewhere = vq(
        [
            {
                "inspection_id": 42,
                "batch_ref": "NOT-ON-FLOOR",
                "order_ref": None,
                "disposition": "REJECT",
                "reviewed_at": OLD,
                "reinspection_of": None,
            }
        ]
    )
    assert "does not track" in report(v=elsewhere)["holds"]["notes"][0]


def test_copies_that_drifted_are_named_with_what_differs():
    drifted = tf(
        copies={
            "ROLL-1": {"station": "CUT", "quantity": Decimal("9"), "status": "AVAILABLE", "updated_at": AT}
        }
    )
    [p] = report(t=drifted)["batch_copies"]["problems"]
    assert p["found"] == "station CUT here, WH-RAW on the floor; quantity 9 here, 10.000 on the floor."
    missing = report(t=tf(copies={}))["batch_copies"]["problems"]
    assert missing[0]["found"] == "TextileFlow has no copy of this batch."
    seeded = ft(movements=[{**ft()["data"]["movements"][0], "posting": "NOT_SENT"}])
    r = report(t=tf(copies={}, observations=[]), f=seeded)["batch_copies"]
    assert (r["status"], r["compared"]) == ("AGREE", 0) and "never announced" in r["notes"][0]
    shipped = ft(batches=[{**ft()["data"]["batches"][0], "status": "SHIPPED", "quantity": "0.000"}])
    r = report(f=shipped)["batch_copies"]
    assert r["compared"] == 0 and "shipping is not announced" in r["notes"][0]

    reviews = vq(
        [
            {
                "inspection_id": 5,
                "batch_ref": None,
                "order_ref": None,
                "disposition": "ACCEPT",
                "reviewed_at": OLD,
                "reinspection_of": None,
            },
            {
                "inspection_id": 6,
                "batch_ref": None,
                "order_ref": None,
                "disposition": "REINSPECT",
                "reviewed_at": OLD,
                "reinspection_of": None,
            },
        ]
    )
    r = report(v=reviews)["inspection_copies"]
    assert (
        r["compared"] == 1
        and r["problems"][0]["found"] == "VisionQC decided ACCEPT; TextileFlow's copy shows nothing."
    )
    stale = ft(orders=[{"order_no": "SO-1", "status": "APPROVED", "as_of": OLD}])
    assert (
        report(f=stale)["order_copies"]["problems"][0]["found"]
        == "TextileFlow: IN_PRODUCTION; FactoryTrack's copy: APPROVED."
    )
    # order.created arrives as CREATED in FactoryTrack's copy; TextileFlow creates every order as DRAFT.
    new = ft(orders=[{"order_no": "SO-1", "status": "CREATED", "as_of": OLD}])
    assert report(t=tf(orders={"SO-1": "DRAFT"}), f=new)["order_copies"]["status"] == "AGREE"
    assert report(f=new)["order_copies"]["problems"][0]["found"] == (
        "TextileFlow: IN_PRODUCTION; FactoryTrack's copy: CREATED."
    )


def test_more_on_the_floor_than_in_the_ledger_and_reservations_beyond_free_stock():
    short = tf(balances={("MAT-1", "RAW"): Decimal("6"), ("MAT-1", "QUARANTINE"): Decimal("2")})
    r = report(t=short)
    assert (
        r["floor_vs_ledger"]["problems"][0]["found"]
        == "10.000 KG labelled in the raw stores; the ledger has 8 in raw and quarantine."
    )
    assert r["reservations"]["problems"][0]["found"] == "20 reserved for SO-1; 6 in the raw store."
    other_unit = ft(batches=[{**ft()["data"]["batches"][0], "uom": "M"}])
    assert "never converted" in report(f=other_unit)["floor_vs_ledger"]["problems"][0]["action"]


def test_an_unreachable_source_is_unavailable_not_empty():
    down = {"ok": False, "error": "factorytrack could not be reached (ConnectError)"}
    r = report(f=down)
    for key in ("movements", "lineage", "holds", "batch_copies", "order_copies", "floor_vs_ledger"):
        assert (r[key]["status"], r[key]["compared"], r[key]["unavailable"]) == (
            "UNAVAILABLE",
            0,
            down["error"],
        )
    assert r["inspection_copies"]["status"] == "AGREE" and r["reservations"]["status"] == "AGREE"


@pytest.fixture
def nowhere(monkeypatch):
    # Ports nothing listens on, so the other applications are certainly unreachable from the test.
    monkeypatch.setenv("GARMENTOS_FACTORYTRACK_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GARMENTOS_VISIONQC_URL", "http://127.0.0.1:9")


def test_the_report_runs_on_real_records_and_only_for_those_who_may_read_integration(as_role, nowhere):
    owner = as_role("factory.owner")
    r = owner.get("/api/v1/integration/reconciliation")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["sources"]["factorytrack"]["ok"] is False
        and "could not be reached" in body["sources"]["factorytrack"]["error"]
    )
    checks = {c["key"]: c for c in body["checks"]}
    assert checks["movements"]["status"] == "UNAVAILABLE"
    # Without the other applications, only TextileFlow's own check runs (the demo data has no reservations).
    assert (
        checks["reservations"]["status"] == "AGREE" and checks["inspection_copies"]["status"] == "UNAVAILABLE"
    )
    for role in ("merchandiser", "finance.officer", "warehouse.operator"):
        assert as_role(role).get("/api/v1/integration/reconciliation").status_code == 403
