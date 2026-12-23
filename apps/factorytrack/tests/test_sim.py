"""The transport simulation on cases whose answer is known by hand, plus its own consistency checks."""

from __future__ import annotations

import pytest
from factorytrack import layout as layouts
from factorytrack.sim import engine
from factorytrack.sim.engine import Run, Scenario, ScenarioError, TaskSpec, compare, simulate

LAYOUT = layouts.load()


def line(*points: tuple[str, float]) -> dict[str, dict[str, float]]:
    """Distances between stations on a straight line, by position in metres."""
    return {a: {b: abs(x - y) for b, y in points} for a, x in points}


def test_layout_distances_follow_the_aisles():
    d = LAYOUT.distances()
    assert d["WH-RAW"]["FAB-IN"] == 22
    assert d["WH-RAW"]["CUT"] == 44  # through fabric inspection, not a straight line
    assert LAYOUT.path("WH-RAW", "CUT") == ["WH-RAW", "FAB-IN", "CUT"]
    assert all(d[a][b] == d[b][a] for a in d for b in d)


def test_closing_an_aisle_reroutes_and_lengthens_the_trip():
    blocked = frozenset({("FAB-IN", "CUT")})
    assert LAYOUT.distances(blocked)["WH-RAW"]["CUT"] > LAYOUT.distances()["WH-RAW"]["CUT"]
    assert LAYOUT.path("WH-RAW", "CUT", blocked) == ["WH-RAW", "CHG", "DISP", "SEW-B", "CUT"]


def test_layout_errors_are_reported():
    spec = dict(LAYOUT.spec)
    with pytest.raises(layouts.LayoutError, match="unknown station"):
        layouts.parse({**spec, "edges": [*spec["edges"], ["CUT", "NOWHERE"]]})
    with pytest.raises(layouts.LayoutError, match="reachable"):
        layouts.parse({**spec, "edges": spec["edges"][:3]})


def test_one_vehicle_one_request_takes_pick_travel_and_drop_time():
    sc = Scenario(vehicles=1, hours=1, warmup_hours=0, speed_m_s=2.0)
    task = TaskSpec(at=10.0, origin="A", dest="B", pick_s=30.0, drop_s=20.0)
    run = Run(sc, "FIFO", line(("A", 0), ("B", 100), ("C", 300)), "C", [task], [("A", 4000.0)])
    m = run.run()
    t = run.tasks[0]
    assert t.at_pickup == 10.0  # the vehicle was already there
    assert t.completed == pytest.approx(10 + 30 + 100 / 2.0 + 20)
    assert t.empty_m == 0 and t.loaded_m == 100
    assert m["completed"] == 1 and m["wait_mean_s"] == 0
    assert [s for _, _, s in run.events] == [
        "CREATED",
        "QUEUED",
        "ASSIGNED",
        "PICKUP",
        "IN_TRANSIT",
        "DELIVERED",
        "COMPLETED",
    ]


def test_nearest_sends_the_close_vehicle_fifo_the_one_idle_longest():
    sc = Scenario(vehicles=2, hours=1, warmup_hours=0)
    dist = line(("FAR", 0), ("A", 200), ("B", 210), ("C", 400))
    task = TaskSpec(at=5.0, origin="A", dest="B", pick_s=0.0, drop_s=0.0)
    start = [("FAR", 4000.0), ("A", 4000.0)]  # vehicle 1 is far; both have been idle since 0
    fifo = Run(sc, "FIFO", dist, "C", [task], start)
    fifo.run()
    nearest = Run(sc, "NEAREST", dist, "C", [task], start)
    nearest.run()
    assert fifo.tasks[0].vehicle == 1 and fifo.tasks[0].at_pickup == pytest.approx(5 + 200)
    assert nearest.tasks[0].vehicle == 2 and nearest.tasks[0].at_pickup == 5.0


def test_a_low_battery_vehicle_charges_after_its_job():
    sc = Scenario(vehicles=1, hours=2, warmup_hours=0, battery_m=1000, recharge_below=0.5, charge_minutes=10)
    task = TaskSpec(at=0.0, origin="A", dest="B", pick_s=0.0, drop_s=0.0)
    run = Run(sc, "FIFO", line(("A", 0), ("B", 100), ("C", 50)), "C", [task], [("A", 520.0)])
    run.run()
    v = run.vehicles[0]
    # 520 - 100 loaded = 420 (< 500), so it drives 50 m to the charger and charges from 370 m to full.
    assert v.charging == [(150.0, pytest.approx(150 + (1000 - 370) / 1000 * 10 * 60))]
    assert v.battery_m == 1000


def test_same_seed_same_result_and_both_policies_see_the_same_requests():
    sc = Scenario()
    a = compare(LAYOUT, sc, ["FIFO", "NEAREST"], [1, 2, 3])
    b = compare(LAYOUT, sc, ["FIFO", "NEAREST"], [1, 2, 3])
    assert a == b
    for seed in (1, 2, 3):
        counts = {r["policy"]: r["requests"] for r in a["runs"] if r["seed"] == seed}
        assert counts["FIFO"] == counts["NEAREST"] > 0
    assert engine.demand(LAYOUT, sc, 1) != engine.demand(LAYOUT, sc, 2)


@pytest.mark.parametrize("load", [20.0, 36.0, 90.0])  # light, the default, and overloaded
def test_every_request_is_accounted_for_and_in_order(load):
    result = compare(LAYOUT, Scenario(tasks_per_hour=load), ["FIFO", "NEAREST"], [1, 2])
    assert result["checks"] == {"conservation": True, "chronology": True}


def test_the_chronology_check_catches_a_skipped_state():
    run = Run(Scenario(hours=1, warmup_hours=0), "FIFO", line(("A", 0), ("B", 10)), "A", [], [("A", 4000.0)])
    run.events = [(0.0, 1, "CREATED"), (0.0, 1, "QUEUED"), (1.0, 1, "PICKUP")]
    assert run.checks()["chronology"] is False


def test_an_underloaded_fleet_completes_about_what_arrives():
    r = simulate(LAYOUT, Scenario(vehicles=6, tasks_per_hour=20), "FIFO", 4)
    assert r["queued_at_end"] == 0
    assert r["completed"] == pytest.approx(
        r["requests"], abs=3
    )  # only jobs still under way at the end differ


def test_paired_differences_use_the_same_seeds():
    r = compare(LAYOUT, Scenario(), ["FIFO", "NEAREST"], [1, 2, 3, 4])
    fifo = {x["seed"]: x["wait_mean_s"] for x in r["runs"] if x["policy"] == "FIFO"}
    near = {x["seed"]: x["wait_mean_s"] for x in r["runs"] if x["policy"] == "NEAREST"}
    diff = r["paired"]["NEAREST"]["wait_mean_s"]
    assert diff["mean"] == pytest.approx(sum(near[s] - fifo[s] for s in fifo) / 4)
    assert diff["low"] <= diff["mean"] <= diff["high"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"blocked": (("FIN", "QC"), ("QC", "PACK"))}, "cuts off"),
        ({"blocked": (("WH-RAW", "QC"),)}, "not an aisle"),
        ({"battery_m": 500}, "battery reserve"),
        ({"warmup_hours": 9}, "warmup_hours"),
    ],
)
def test_impossible_scenarios_are_refused(change, message):
    with pytest.raises(ScenarioError, match=message):
        simulate(LAYOUT, Scenario(**change), "FIFO", 1)


def test_policies_and_seeds_are_checked():
    with pytest.raises(ScenarioError):
        compare(LAYOUT, Scenario(), ["FIFO", "RANDOM"], [1, 2])
    with pytest.raises(ScenarioError):
        compare(LAYOUT, Scenario(), ["FIFO"], [1])
