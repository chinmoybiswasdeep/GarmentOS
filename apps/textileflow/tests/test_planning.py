"""Production plans on the demo records: three methods side by side, approval by a second person, release."""

from datetime import date

import pytest
from sqlalchemy import text

PLANNABLE_SQL = text(
    "SELECT order_no FROM sales_order WHERE status IN ('APPROVED', 'MATERIAL_PENDING', 'PRODUCTION_READY')"
)
FAST = {"time_limit_s": 3}


@pytest.fixture
def planner(as_role):
    return as_role("production.manager")


def propose(client, body=None, expect=201):
    r = client.post("/api/v1/planning/schedules", json=FAST | (body or {}))
    assert r.status_code == expect, r.text
    return r.json()


def get(client, schedule_id):
    return client.get(f"/api/v1/planning/schedules/{schedule_id}").json()


def test_a_plan_covers_every_plannable_order_and_breaks_no_constraint(planner, engine):
    plan = get(planner, propose(planner)["id"])
    with engine.connect() as c:
        expected = set(c.execute(PLANNABLE_SQL).scalars())
    assert set(plan["results"]) == {"CP_SAT", "FIFO", "EDD"}
    for method, result in plan["results"].items():
        planned = {a["order_no"] for a in result["assignments"]}
        left_out = {w["order_no"] for w in plan["waiting"]} | {u["order_no"] for u in result["unscheduled"]}
        assert planned | left_out == expected, method  # every order is planned or listed with a reason
        assert not planned & left_out
        assert result["violations"] == [], method
        for a in result["assignments"]:
            assert a["cut_start"] >= a["release"] and a["sew_start"] >= a["cut_end"]
            assert a["finish_start"] >= a["sew_end"]
            assert date.fromisoformat(a["start_date"]).weekday() != 4  # no work on the weekly holiday
    assert all(w["reason"] for w in plan["waiting"])
    assert plan["status"] == "PENDING" and plan["method"] == "CP_SAT"
    assert plan["results"]["CP_SAT"]["status"] in ("OPTIMAL", "FEASIBLE")


def test_the_optimised_plan_is_no_later_than_the_baselines(planner):
    plan = get(planner, propose(planner)["id"])
    s = plan["summary"]
    assert s["CP_SAT"]["total_tardiness_days"] <= s["EDD"]["total_tardiness_days"]
    assert s["CP_SAT"]["total_tardiness_days"] <= s["FIFO"]["total_tardiness_days"]


def test_the_stored_inputs_reproduce_the_plan(planner):
    """The plan keeps the order versions and parameters it was made from, and two runs on the same records agree."""
    first = get(planner, propose(planner)["id"])
    second = get(planner, propose(planner)["id"])
    assert first["inputs"]["orders"] == second["inputs"]["orders"]
    assert all("version" in o for o in first["inputs"]["orders"])
    assert first["params"]["efficiency"] == second["params"]["efficiency"]
    for method in ("FIFO", "EDD"):
        assert first["results"][method]["assignments"] == second["results"][method]["assignments"]
    assert first["schedule_no"] != second["schedule_no"]


def test_downtime_keeps_the_line_free(planner):
    plan = get(
        planner,
        propose(planner, {"downtime": [{"line_code": "LINE-01", "starts_on": "2026-12-15", "days": 20}]})[
            "id"
        ],
    )
    window_end = 20 * plan["inputs"]["day_minutes"]
    for result in plan["results"].values():
        for a in result["assignments"]:
            if a["line"] == "LINE-01":
                assert a["sew_start"] >= window_end
    bad = propose(planner, {"downtime": [{"line_code": "LINE-99", "starts_on": "2026-12-15"}]}, expect=422)
    assert bad["code"] == "unknown_line"
    past = propose(planner, {"downtime": [{"line_code": "LINE-01", "starts_on": "2026-12-01"}]}, expect=422)
    assert past["code"] == "past_downtime"


def test_only_production_may_plan_and_only_the_owner_approves(as_role, planner, approve):
    assert propose(as_role("merchandiser"), expect=403)["code"] == "forbidden"
    plan = get(planner, propose(planner)["id"])
    assert approve(planner, plan["approval_id"], plan["version"], expect=403)["code"] == "forbidden"
    r = planner.post(f"/api/v1/planning/schedules/{plan['id']}/release", json={"version": plan["version"]})
    assert (r.status_code, r.json()["code"]) == (409, "not_approved")


def test_release_announces_each_order_once(as_role, planner, approve, engine):
    plan = get(planner, propose(planner)["id"])
    approve(as_role("factory.owner"), plan["approval_id"], plan["version"], comment="Plan checked")
    plan = get(planner, plan["id"])
    assert plan["status"] == "APPROVED"
    r = planner.post(f"/api/v1/planning/schedules/{plan['id']}/release", json={"version": plan["version"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "RELEASED"
    with engine.connect() as c:
        events = c.execute(
            text(
                "SELECT envelope->'payload'->>'order_no', envelope->'payload'->>'line_code' FROM outbox_event"
                " WHERE event_type = 'production.order.released' AND envelope->'payload'->>'schedule_no' = :s"
            ),
            {"s": plan["schedule_no"]},
        ).all()
        created = c.execute(
            text(
                "SELECT count(*) FROM outbox_event WHERE event_type = 'production.schedule.created'"
                " AND envelope->>'entity_id' = :s"
            ),
            {"s": plan["schedule_no"]},
        ).scalar_one()
    assigned = {(a["order_no"], a["line"]) for a in plan["results"]["CP_SAT"]["assignments"]}
    assert set(events) == assigned and len(events) == len(assigned)
    assert created == 1
    again = planner.post(
        f"/api/v1/planning/schedules/{plan['id']}/release", json={"version": r.json()["version"]}
    )
    assert (again.status_code, again.json()["code"]) == (409, "not_approved")  # released plans stay released


def test_a_plan_is_not_released_after_its_orders_change(as_role, planner, approve, engine, merch, act):
    plan = get(planner, propose(planner)["id"])
    approve(as_role("factory.owner"), plan["approval_id"], plan["version"])
    order_no = plan["results"]["CP_SAT"]["assignments"][0]["order_no"]
    with engine.connect() as c:
        order_id = c.execute(
            text("SELECT id FROM sales_order WHERE order_no = :n"), {"n": order_no}
        ).scalar_one()
    order = merch.get(f"/api/v1/orders/{order_id}").json()
    act(merch, order, "cancel", "Buyer withdrew the order")
    plan = get(planner, plan["id"])
    r = planner.post(f"/api/v1/planning/schedules/{plan['id']}/release", json={"version": plan["version"]})
    assert (r.status_code, r.json()["code"]) == (409, "stale_plan")
    assert order_no in r.json()["detail"]["changed"]
    assert get(planner, plan["id"])["status"] == "APPROVED"  # the refusal changes nothing


def test_calendar_skips_the_weekly_holiday():
    from textileflow.services.planning import Calendar

    cal = Calendar(date(2026, 12, 15), 480)  # a Tuesday
    assert cal.minute(date(2026, 12, 17)) == 2 * 480  # Tuesday, Wednesday
    assert cal.minute(date(2026, 12, 19)) == 3 * 480  # Friday 18th is skipped
    assert cal.date_at(3 * 480) == date(2026, 12, 19)
    assert cal.date_at(2 * 480) == date(2026, 12, 17)
    assert cal.end_of(date(2026, 12, 15)) == 480
    assert cal.minute(date(2026, 12, 14)) == -480
