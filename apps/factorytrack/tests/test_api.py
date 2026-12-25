"""FactoryTrack over HTTP on a real database: batches, device scans and their edge cases, manual moves,
permissions, and saved simulations that leave operational data alone."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import DBAPIError


def scan(device, code: str, label: str, at: datetime | None = None, event_id: str | None = None):
    return device(code).post(
        "/api/v1/device/scans",
        json={
            "event_id": event_id or str(uuid.uuid4()),
            "label": label,
            "scanned_at": (at or datetime.now(UTC)).isoformat(),
        },
    )


def events(sql, kind: str) -> list[dict]:
    return [r[0] for r in sql("SELECT envelope FROM outbox_event WHERE event_type = :k ORDER BY id", k=kind)]


def test_floor_shows_the_layout_devices_and_batches(as_user):
    r = as_user("merchandiser").get("/api/v1/floor")
    assert r.status_code == 200
    body = r.json()
    assert len(body["stations"]) == 11 and len(body["aisles"]) == 14
    assert len(body["devices"]) == 12 and {d["health"] for d in body["devices"]} == {"NEVER_SEEN"}
    assert sum(s["batches"] for s in body["stations"]) == 8
    assert all(d["simulated"] for d in body["devices"])


def test_roles_without_floor_rights_are_refused(as_user):
    assert as_user("finance").get("/api/v1/floor").status_code == 403
    r = as_user("merchandiser").post(
        "/api/v1/batches",
        json={"code": "ROLL-9", "description": "x", "quantity": "1", "uom": "KG", "station": "WH-RAW"},
    )
    assert r.status_code == 403


def test_registering_a_batch_records_a_movement_and_an_event(as_user, sql):
    r = as_user("logistics").post(
        "/api/v1/batches",
        json={
            "code": "roll-77001",
            "description": "Rib 1x1, black",
            "quantity": "12.500",
            "uom": "KG",
            "station": "WH-RAW",
            "order_ref": "PO-1001",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["code"] == "ROLL-77001" and body["quantity"] == "12.500" and body["station"] == "WH-RAW"
    assert [m["source"] for m in body["movements"]] == ["REGISTERED"]
    [event] = events(sql, "material.received")
    assert event["payload"]["batch_code"] == "ROLL-77001" and event["payload"]["quantity"] == "12.500"
    assert event["producer"] == "factorytrack"
    again = as_user("logistics").post(
        "/api/v1/batches",
        json={"code": "ROLL-77001", "description": "x", "quantity": "1", "uom": "KG", "station": "WH-RAW"},
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    ("change", "code"),
    [({"uom": "LB"}, "bad_unit"), ({"code": "a"}, "bad_code"), ({"station": "MOON"}, "not_found")],
)
def test_bad_batches_are_refused(as_user, change, code):
    body = {
        "code": "ROLL-88001",
        "description": "x",
        "quantity": "1",
        "uom": "KG",
        "station": "WH-RAW",
    } | change
    r = as_user("logistics").post("/api/v1/batches", json=body)
    assert r.json()["code"] == code


def test_a_scan_at_another_station_moves_the_batch_once(device, as_user, sql):
    event_id = str(uuid.uuid4())
    first = scan(device, "QR-FAB-IN", "roll-24001", event_id=event_id)
    assert first.status_code == 201 and first.json()["outcome"] == "MOVED"
    again = scan(device, "QR-FAB-IN", "ROLL-24001", event_id=event_id)  # the reply was lost; resent
    assert again.status_code == 200 and again.json()["duplicate"] is True
    batch = as_user("logistics").get("/api/v1/batches/ROLL-24001").json()
    assert batch["station"] == "FAB-IN"
    assert [(m["from"], m["to"], m["source"]) for m in batch["movements"]] == [
        (None, "WH-RAW", "REGISTERED"),
        ("WH-RAW", "FAB-IN", "SCAN"),
    ]
    [moved] = events(sql, "material.moved")
    # Since 24 Dec 2026 the observation also names its movement, material and station kinds, for the stock owner.
    movement_id = sql(
        "SELECT max(m.id) FROM movement m JOIN batch b ON b.id = m.batch_id WHERE b.code = 'ROLL-24001'"
    )[0][0]
    assert moved["payload"] | {"moved_at": None} == {
        "movement_id": movement_id,
        "material_ref": "MAT-011",  # the seed roll's material since 24 Dec 2026
        "from_kind": "WAREHOUSE",
        "to_kind": "INSPECTION",
        "batch_code": "ROLL-24001",
        "order_ref": None,
        "from_station": "WH-RAW",
        "to_station": "FAB-IN",
        "moved_at": None,
        "source": "SCAN",
    }


def test_late_unknown_and_same_place_reads_are_kept_but_move_nothing(device, as_user):
    assert scan(device, "QR-CUT", "ROLL-24002").json()["outcome"] == "MOVED"
    late = scan(device, "QR-FAB-IN", "ROLL-24002", at=datetime.now(UTC) - timedelta(hours=1))
    assert late.json()["outcome"] == "LATE"
    assert scan(device, "QR-CUT", "ROLL-24002").json()["outcome"] == "SAME_PLACE"
    assert scan(device, "QR-CUT", "NO-SUCH-ROLL").json()["outcome"] == "UNKNOWN_LABEL"
    batch = as_user("logistics").get("/api/v1/batches/ROLL-24002").json()
    assert batch["station"] == "CUT" and len(batch["movements"]) == 2
    assert sorted(s["outcome"] for s in batch["scans"]) == ["LATE", "MOVED", "SAME_PLACE"]
    alerts = as_user("logistics").get("/api/v1/floor").json()["alerts"]
    assert {a["kind"] for a in alerts} == {"LATE", "UNKNOWN_LABEL"}


def test_a_scan_dated_in_the_future_is_refused(device):
    r = scan(device, "QR-CUT", "ROLL-24002", at=datetime.now(UTC) + timedelta(hours=1))
    assert r.status_code == 422 and r.json()["code"] == "clock_ahead"


def test_devices_need_their_own_credential(device):
    assert scan(lambda c: device(c, token="0" * 64), "QR-CUT", "ROLL-24002").status_code == 401
    # A real token for one reader does not work for another.
    from factorytrack.services import device_token

    stolen = device("QR-CUT", token=device_token("test-device-secret", 1, "QR-FIN"))  # conftest's SECRET
    r = stolen.post("/api/v1/device/heartbeat")
    assert r.status_code == 401


def test_heartbeats_make_a_device_online(device, as_user):
    assert device("QR-QC").post("/api/v1/device/heartbeat").status_code == 200
    health = {d["code"]: d["health"] for d in as_user("owner").get("/api/v1/floor").json()["devices"]}
    assert health["QR-QC"] == "ONLINE" and health["QR-PACK"] == "NEVER_SEEN"


def test_a_stale_device_raises_an_alert(device, as_user, sql):
    device("QR-PACK").post("/api/v1/device/heartbeat")
    sql("UPDATE device SET last_seen_at = now() - interval '1 hour' WHERE code = 'QR-PACK'")
    floor = as_user("owner").get("/api/v1/floor").json()
    assert {d["code"]: d["health"] for d in floor["devices"]}["QR-PACK"] == "OFFLINE"
    assert [a["subject"] for a in floor["alerts"] if a["kind"] == "DEVICE_OFFLINE"] == ["QR-PACK"]


def test_a_move_by_hand_needs_a_reason_and_is_audited(as_user, sql):
    client = as_user("logistics")
    r = client.post("/api/v1/batches/BND-31001/move", json={"station": "FIN", "note": " "})
    assert r.json()["code"] == "note_required"
    r = client.post(
        "/api/v1/batches/BND-31001/move", json={"station": "FIN", "note": "Scanner at FIN was down"}
    )
    assert r.status_code == 200 and r.json()["station"] == "FIN"
    assert r.json()["movements"][-1]["source"] == "MANUAL"
    assert sql("SELECT count(*) FROM audit_log WHERE action = 'batch.moved_by_hand'")[0][0] == 1
    assert events(sql, "material.moved")[0]["payload"]["source"] == "MANUAL"


def test_movements_cannot_be_edited_or_deleted(sql):
    with pytest.raises(DBAPIError, match="append-only"):
        sql("UPDATE movement SET note = 'changed'")
    with pytest.raises(DBAPIError, match="append-only"):
        sql("DELETE FROM movement")


def test_a_simulation_is_saved_and_touches_no_operational_data(as_user, sql):
    before = sql(
        "SELECT (SELECT count(*) FROM movement), (SELECT count(*) FROM scan), (SELECT count(*) FROM batch), "
        "(SELECT count(*) FROM transport_task), (SELECT string_agg(code || state || battery_pct, ',' ORDER BY code) "
        "FROM fleet_vehicle)"
    )
    r = as_user("logistics").post(
        "/api/v1/simulations",
        json={"name": "Three vehicles", "scenario": {"vehicles": 3, "hours": 4}, "seeds": [1, 2, 3]},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["checks"] == {"conservation": True, "chronology": True}
    assert set(body["summary"]) == {"MANUAL", "FIFO", "NEAREST", "OPTIMISED"} and len(body["runs"]) == 12
    assert body["scenario"]["vehicles"] == 3 and body["engine"] == "transport-sim-2"
    assert (
        sql(
            "SELECT (SELECT count(*) FROM movement), (SELECT count(*) FROM scan), (SELECT count(*) FROM batch), "
            "(SELECT count(*) FROM transport_task), (SELECT string_agg(code || state || battery_pct, ',' ORDER BY code) "
            "FROM fleet_vehicle)"
        )
        == before
    )
    listed = as_user("merchandiser").get("/api/v1/simulations").json()
    assert [x["name"] for x in listed] == ["Three vehicles"]
    assert (
        as_user("merchandiser").get(f"/api/v1/simulations/{body['id']}").json()["summary"] == body["summary"]
    )


def test_simulation_rights_and_bad_scenarios(as_user):
    assert as_user("merchandiser").post("/api/v1/simulations", json={}).status_code == 403
    r = as_user("logistics").post(
        "/api/v1/simulations", json={"scenario": {"blocked": [["FIN", "QC"], ["QC", "PACK"]]}}
    )
    assert r.status_code == 422 and r.json()["code"] == "bad_scenario"
    r = as_user("logistics").post("/api/v1/simulations", json={"scenario": {"vehicles": 99}})
    assert r.status_code == 422 and r.json()["code"] == "invalid"
