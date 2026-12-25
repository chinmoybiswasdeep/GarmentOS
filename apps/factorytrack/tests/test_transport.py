"""Transport tasks and the virtual fleet through the API: the state machine, dispatch, charge, and who may act."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pytest
from factorytrack import layout as layouts

D = layouts.load().distances()


def pct(metres: float) -> Decimal:
    return (Decimal(str(metres)) / 4000 * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)


@pytest.fixture
def ops(as_user):
    return as_user("logistics")


def new_task(c, origin="WH-RAW", dest="CUT", **extra):
    r = c.post("/api/v1/transport/tasks", json={"origin": origin, "dest": dest, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def fleet(c) -> dict[str, dict]:
    return {v["code"]: v for v in c.get("/api/v1/transport/fleet").json()}


def test_a_task_runs_through_every_state_once_and_moves_the_virtual_vehicle(ops, sql):
    t = new_task(ops, batch="ROLL-24001", note="Roll for the cutting table")
    assert (t["state"], t["vehicle"], t["batch"], t["metres"]) == (
        "QUEUED",
        None,
        "ROLL-24001",
        D["WH-RAW"]["CUT"],
    )
    t = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": t["version"]}).json()
    # All three start at the charger; AGV-01 is first by code and has the charge.
    assert (t["state"], t["vehicle"], t["dispatch"], t["next"]) == ("ASSIGNED", "AGV-01", "NEAREST", "PICKUP")
    assert fleet(ops)["AGV-01"]["state"] == "ON_TASK"
    for step in ("PICKUP", "IN_TRANSIT", "DELIVERED", "COMPLETED"):
        r = ops.post(f"/api/v1/transport/tasks/{t['id']}/step", json={"to": step, "version": t["version"]})
        assert r.status_code == 200, r.text
        t = r.json()
    v = fleet(ops)["AGV-01"]
    assert (v["state"], v["station"]) == ("IDLE", "CUT")
    assert Decimal(str(v["battery_pct"])) == 100 - pct(D["CHG"]["WH-RAW"]) - pct(D["WH-RAW"]["CUT"])
    assert [(h["from"], h["to"]) for h in t["history"]] == [
        (None, "QUEUED"),
        ("QUEUED", "ASSIGNED"),
        ("ASSIGNED", "PICKUP"),
        ("PICKUP", "IN_TRANSIT"),
        ("IN_TRANSIT", "DELIVERED"),
        ("DELIVERED", "COMPLETED"),
    ]
    assert t["history"][0]["by"] == "Logistics Operator"
    # The batch moves in FactoryTrack's records only when a reader at the destination sees it.
    assert ops.get("/api/v1/batches/ROLL-24001").json()["station"] == "WH-RAW"
    actions = [
        a for (a,) in sql("SELECT action FROM audit_log WHERE entity_type = 'transport_task' ORDER BY id")
    ]
    assert actions == ["transport.created", "transport.assigned"] + ["transport.step"] * 4
    assert ops.get("/api/v1/transport/tasks").json() == []  # nothing open
    assert [x["id"] for x in ops.get("/api/v1/transport/tasks?state=all").json()] == [t["id"]]


def test_a_skipped_repeated_or_stale_step_is_refused(ops):
    t = new_task(ops)
    stale = t["version"]
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/step", json={"to": "PICKUP", "version": stale})
    assert (r.status_code, r.json()["code"]) == (409, "bad_transition")  # no vehicle yet
    t = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": stale}).json()
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": stale})
    assert (r.status_code, r.json()["code"]) == (409, "stale")  # a second click on an old page
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/step", json={"to": "DELIVERED", "version": t["version"]})
    assert (r.status_code, r.json()["code"]) == (409, "bad_transition")
    assert "next step is pickup" in r.json()["message"]
    t = ops.post(
        f"/api/v1/transport/tasks/{t['id']}/step", json={"to": "PICKUP", "version": t["version"]}
    ).json()
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/step", json={"to": "PICKUP", "version": t["version"]})
    assert (r.status_code, r.json()["code"]) == (409, "bad_transition")
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/step", json={"to": "QUEUED", "version": t["version"]})
    assert r.status_code == 422  # not a step a vehicle reports


def test_a_person_can_choose_the_vehicle_but_not_a_busy_or_flat_one(ops, sql):
    a, b = new_task(ops), new_task(ops, "FIN", "QC")
    r = ops.post(f"/api/v1/transport/tasks/{a['id']}/assign", json={"vehicle": "AGV-03", "version": 1})
    assert (r.json()["vehicle"], r.json()["dispatch"]) == ("AGV-03", "MANUAL")
    r = ops.post(f"/api/v1/transport/tasks/{b['id']}/assign", json={"vehicle": "AGV-03", "version": 1})
    assert (r.status_code, r.json()["code"]) == (409, "vehicle_busy")
    sql("UPDATE fleet_vehicle SET battery_pct = 12 WHERE code = 'AGV-02'")
    r = ops.post(f"/api/v1/transport/tasks/{b['id']}/assign", json={"vehicle": "AGV-02", "version": 1})
    assert (r.status_code, r.json()["code"]) == (422, "low_battery")
    r = ops.post(f"/api/v1/transport/tasks/{b['id']}/assign", json={"vehicle": "AGV-09", "version": 1})
    assert r.status_code == 404


def test_nearest_dispatch_skips_vehicles_without_the_charge_and_says_when_none_can_go(ops, sql):
    sql("UPDATE fleet_vehicle SET battery_pct = 11 WHERE code IN ('AGV-01', 'AGV-02')")
    t = new_task(ops, "PACK", "WH-FG")
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": 1})
    assert r.json()["vehicle"] == "AGV-03"
    t2 = new_task(ops, "PACK", "WH-FG")
    r = ops.post(f"/api/v1/transport/tasks/{t2['id']}/assign", json={"version": 1})
    assert (r.status_code, r.json()["code"]) == (409, "no_vehicle")
    assert "charge" in r.json()["message"]


def test_the_nearest_vehicle_is_the_one_closest_to_the_pickup(ops, sql):
    sql(
        "UPDATE fleet_vehicle SET station_id = (SELECT id FROM station WHERE code = 'QC') WHERE code = 'AGV-03'"
    )
    t = new_task(ops, "PACK", "WH-FG")
    assert (
        ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": 1}).json()["vehicle"]
        == "AGV-03"
    )


def test_cancelling_frees_the_vehicle_but_not_once_loaded(ops):
    t = new_task(ops)
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/cancel", json={"reason": "x", "version": 1})
    assert r.status_code == 422  # a reason of at least five characters
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/cancel", json={"reason": "Raised twice", "version": 1})
    assert r.json()["state"] == "CANCELLED" and r.json()["history"][-1]["reason"] == "Raised twice"
    t = new_task(ops)
    t = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": 1}).json()
    t = ops.post(
        f"/api/v1/transport/tasks/{t['id']}/cancel", json={"reason": "Order on hold", "version": t["version"]}
    ).json()
    assert t["state"] == "CANCELLED" and t["vehicle"] == "AGV-01"
    assert fleet(ops)["AGV-01"]["state"] == "IDLE"
    t = new_task(ops)
    t = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": 1}).json()
    for step in ("PICKUP", "IN_TRANSIT"):
        t = ops.post(
            f"/api/v1/transport/tasks/{t['id']}/step", json={"to": step, "version": t["version"]}
        ).json()
    r = ops.post(
        f"/api/v1/transport/tasks/{t['id']}/cancel",
        json={"reason": "Changed my mind", "version": t["version"]},
    )
    assert (r.status_code, r.json()["code"]) == (409, "bad_transition")


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"origin": "CUT", "dest": "CUT"}, 422, "same_station"),
        ({"origin": "CHG", "dest": "CUT"}, 422, "charger"),
        ({"origin": "NOWHERE", "dest": "CUT"}, 422, "unknown_station"),
        ({"origin": "CUT", "dest": "FIN", "batch": "ROLL-24001"}, 422, "batch_elsewhere"),
        ({"origin": "WH-RAW", "dest": "CUT", "batch": "ROLL-99999"}, 404, "not_found"),
    ],
)
def test_impossible_tasks_are_refused(ops, body, status, code):
    r = ops.post("/api/v1/transport/tasks", json=body)
    assert (r.status_code, r.json()["code"]) == (status, code)


def test_a_held_batch_goes_only_to_inspection_and_on_one_task_at_a_time(ops, sql):
    sql("UPDATE batch SET status = 'QUARANTINED' WHERE code = 'ROLL-24001'")
    r = ops.post("/api/v1/transport/tasks", json={"origin": "WH-RAW", "dest": "CUT", "batch": "ROLL-24001"})
    assert (r.status_code, r.json()["code"]) == (422, "batch_held")
    new_task(ops, "WH-RAW", "FAB-IN", batch="ROLL-24001")
    r = ops.post(
        "/api/v1/transport/tasks", json={"origin": "WH-RAW", "dest": "FAB-IN", "batch": "ROLL-24001"}
    )
    assert (r.status_code, r.json()["code"]) == (409, "batch_on_task")


def test_charging_drives_to_the_charger_and_fills_up(ops, sql):
    t = new_task(ops, "WH-RAW", "FAB-IN")
    t = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"vehicle": "AGV-02", "version": 1}).json()
    v = fleet(ops)["AGV-02"]
    r = ops.post("/api/v1/transport/fleet/AGV-02/state", json={"to": "CHARGING", "version": v["version"]})
    assert (r.status_code, r.json()["code"]) == (409, "bad_transition")  # on a task: only the task moves it
    for step in ("PICKUP", "IN_TRANSIT", "DELIVERED", "COMPLETED"):
        t = ops.post(
            f"/api/v1/transport/tasks/{t['id']}/step", json={"to": step, "version": t["version"]}
        ).json()
    v = fleet(ops)["AGV-02"]
    before = Decimal(str(v["battery_pct"]))
    v = ops.post(
        "/api/v1/transport/fleet/AGV-02/state", json={"to": "CHARGING", "version": v["version"]}
    ).json()
    assert (v["state"], v["station"]) == ("CHARGING", "CHG")
    assert Decimal(str(v["battery_pct"])) == before - pct(D["FAB-IN"]["CHG"])
    v = ops.post("/api/v1/transport/fleet/AGV-02/state", json={"to": "IDLE", "version": v["version"]}).json()
    assert (v["state"], Decimal(str(v["battery_pct"]))) == ("IDLE", 100)
    r = ops.post(
        "/api/v1/transport/fleet/AGV-02/state", json={"to": "OUT_OF_SERVICE", "version": v["version"]}
    )
    assert (r.status_code, r.json()["code"]) == (422, "reason_required")
    r = ops.post(
        "/api/v1/transport/fleet/AGV-02/state",
        json={"to": "OUT_OF_SERVICE", "version": v["version"], "reason": "Bumper sensor fault"},
    )
    assert r.json()["note"] == "Bumper sensor fault"
    t = new_task(ops)
    r = ops.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"vehicle": "AGV-02", "version": 1})
    assert (r.status_code, r.json()["code"]) == (409, "vehicle_busy")
    assert sql("SELECT count(*) FROM audit_log WHERE action = 'vehicle.state'")[0][0] == 3


def test_who_may_read_and_who_may_act(as_user):
    t = new_task(as_user("logistics"))
    auditor = as_user("auditor")
    assert auditor.get("/api/v1/transport/tasks").status_code == 200
    assert auditor.get(f"/api/v1/transport/tasks/{t['id']}").status_code == 200
    assert (
        auditor.post("/api/v1/transport/tasks", json={"origin": "WH-RAW", "dest": "CUT"}).status_code == 403
    )
    assert auditor.post(f"/api/v1/transport/tasks/{t['id']}/assign", json={"version": 1}).status_code == 403
    assert as_user("finance").get("/api/v1/transport/fleet").status_code == 403
    assert (
        as_user("quality")
        .post("/api/v1/transport/fleet/AGV-01/state", json={"to": "CHARGING", "version": 1})
        .status_code
        == 403
    )


def test_task_history_is_append_only(ops, sql):
    new_task(ops)
    with pytest.raises(Exception, match="append-only"):
        sql("UPDATE transport_task_event SET reason = 'edited'")
    with pytest.raises(Exception, match="append-only"):
        sql("DELETE FROM transport_task_event")


def test_a_saved_run_replays_one_seed_and_an_older_engine_is_refused(ops, sql):
    body = {"name": "Replay", "scenario": {"hours": 1, "warmup_hours": 0}, "seeds": [1, 2]}
    run = ops.post("/api/v1/simulations", json=body).json()
    run = ops.get(f"/api/v1/simulations/{run['id']}").json()  # read back from the database, not the session
    assert run["order"] == ["MANUAL", "FIFO", "NEAREST", "OPTIMISED"] and run["baseline"] == "MANUAL"
    listed = next(x for x in ops.get("/api/v1/simulations").json() if x["id"] == run["id"])
    assert listed["policies"] == run["order"]
    t = ops.get(f"/api/v1/simulations/{run['id']}/trace", params={"policy": "NEAREST", "seed": 2}).json()
    saved = next(r for r in run["runs"] if r["policy"] == "NEAREST" and r["seed"] == 2)
    assert t["metrics"]["completed"] == saved["completed"] and t["seed"] == 2 and len(t["vehicles"]) == 3
    r = ops.get(f"/api/v1/simulations/{run['id']}/trace", params={"policy": "NEAREST", "seed": 7})
    assert (r.status_code, r.json()["code"]) == (422, "not_in_run")
    sql("UPDATE sim_run SET engine = 'transport-sim-1'")
    r = ops.get(f"/api/v1/simulations/{run['id']}/trace", params={"policy": "NEAREST", "seed": 2})
    assert (r.status_code, r.json()["code"]) == (409, "engine_changed")
