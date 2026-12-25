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


# --- manual handling, optimised dispatch, docks, due times, replay ---------------------------------------
def test_manual_handling_walks_slower_and_never_charges():
    sc = Scenario(vehicles=1, hours=1, warmup_hours=0, manual_speed_m_s=0.5)
    task = TaskSpec(at=10.0, origin="A", dest="B", pick_s=30.0, drop_s=20.0)
    run = Run(sc, "MANUAL", line(("A", 0), ("B", 100), ("C", 300)), "C", [task], [("A", 900.0)])
    m = run.run()
    assert run.tasks[0].completed == pytest.approx(10 + 30 + 100 / 0.5 + 20)
    assert run.vehicles[0].battery_m == 900.0 and run.vehicles[0].charging == []
    assert m["charging_share"] == 0
    # Open from 10 s to 260 s of a one-hour window.
    assert m["wip_mean"] == pytest.approx(250 / 3600)


def _waiting(run: Run, at: float, tasks: list[tuple[int, str, float]], vehicles: list[tuple[int, str]]):
    """Put requests in the queue and vehicles in the idle list by hand, at time `at`."""
    if at > run.env.now:
        run.env.run(until=at)
    run.pending = [engine.Task(i, TaskSpec(created, origin, "B", 0.0, 0.0)) for i, origin, created in tasks]
    run.idle = [engine.Vehicle(i, node, 4000.0) for i, node in vehicles]


def test_optimised_matches_all_idle_vehicles_at_once_where_nearest_pair_does_not():
    # V1 at 0 m, V2 at 10 m; requests at 9 m and 20 m. Nearest pair first takes V2-9 (1 m), leaving V1-20
    # (20 m): 21 m. Matching both at once gives V1-9 and V2-20: 19 m.
    dist = line(("P0", 0), ("P9", 9), ("P10", 10), ("P20", 20), ("B", 50))
    sc = Scenario(vehicles=2, hours=1, warmup_hours=0, age_weight=0)
    run = Run(sc, "OPTIMISED", dist, "B", [], [("P0", 4000.0), ("P10", 4000.0)])
    _waiting(run, 0, [(1, "P9", 0.0), (2, "P20", 0.0)], [(1, "P0"), (2, "P10")])
    pairs = {t.id: v.id for t, v in run.optimise()}
    assert pairs == {1: 1, 2: 2}
    greedy = Run(sc, "NEAREST", dist, "B", [], [("P0", 4000.0), ("P10", 4000.0)])
    _waiting(greedy, 0, [(1, "P9", 0.0), (2, "P20", 0.0)], [(1, "P0"), (2, "P10")])
    assert greedy.choose()[0].id == 1 and greedy.choose()[1].id == 2  # V2 takes the request at 9 m


def test_optimised_gives_one_vehicle_the_older_request_when_waiting_outweighs_distance():
    dist = line(("P0", 0), ("NEAR", 10), ("FAR", 100), ("B", 200))
    run = Run(
        Scenario(hours=1, warmup_hours=0, age_weight=0.25), "OPTIMISED", dist, "B", [], [("P0", 4000.0)]
    )
    # At 1000 s: the far request (90 m further) has waited 600 s longer. 0.25 x 600 = 150 > 90.
    _waiting(run, 1000, [(1, "NEAR", 900.0), (2, "FAR", 300.0)], [(1, "P0")])
    assert [(t.id, v.id) for t, v in run.optimise()] == [(2, 1)]
    # With no credit for waiting it takes the near one, and with more vehicles than requests all are served.
    run.sc = Scenario(hours=1, warmup_hours=0, age_weight=0)
    assert [t.id for t, _ in run.optimise()] == [1]
    run.idle = [
        engine.Vehicle(1, "P0", 4000.0),
        engine.Vehicle(2, "FAR", 4000.0),
        engine.Vehicle(3, "B", 4000.0),
    ]
    assert {t.id: v.id for t, v in run.optimise()} == {1: 1, 2: 2}


def test_a_second_vehicle_waits_for_the_only_dock():
    sc = Scenario(vehicles=2, hours=1, warmup_hours=0, docks_per_station=1)
    tasks = [TaskSpec(0.0, "A", "B", 30.0, 0.0), TaskSpec(0.0, "A", "B", 30.0, 0.0)]
    run = Run(sc, "FIFO", line(("A", 0), ("B", 100)), "B", tasks, [("A", 4000.0), ("A", 4000.0)])
    m = run.run()
    first, second = run.tasks
    assert first.at_pickup == 0 and second.at_pickup == 30 and second.dock_wait_s == 30
    assert any(s[2] == "DOCK_WAIT" for v in run.vehicles for s in v.segments)
    assert m["dock_wait_mean_s"] == pytest.approx(15)


def test_late_and_starved_requests_are_counted():
    sc = Scenario(vehicles=1, hours=1, warmup_hours=0, due_minutes=1, starve_minutes=1)
    tasks = [TaskSpec(0.0, "A", "B", 0.0, 0.0), TaskSpec(1.0, "A", "B", 0.0, 0.0)]
    run = Run(sc, "FIFO", line(("A", 0), ("B", 100)), "B", tasks, [("A", 4000.0)])
    m = run.run()
    # The first is delivered at 100 s (due at 60): 40 s late. The second waits for the vehicle to drive back:
    # picked up at 200 s, delivered at 300 s, due at 61 s.
    assert [t.completed for t in run.tasks] == [100.0, 300.0]
    assert m["on_time_share"] == 0 and m["tardiness_mean_s"] == pytest.approx((40 + 239) / 2)
    assert m["starved"] == 1


def test_every_policy_sees_the_same_requests_and_stays_consistent():
    r = compare(LAYOUT, Scenario(tasks_per_hour=48), list(engine.POLICIES), [1, 2, 3])
    assert r["checks"] == {"conservation": True, "chronology": True}
    for seed in (1, 2, 3):
        assert len({x["requests"] for x in r["runs"] if x["seed"] == seed}) == 1
    assert r["summary"]["MANUAL"]["charging_share"]["mean"] == 0
    assert set(r["paired"]) == {"FIFO", "NEAREST", "OPTIMISED"}  # each against MANUAL, the first given


def test_a_saved_scenario_comes_back_unchanged():
    import json
    from dataclasses import asdict

    sc = Scenario(blocked=(("FAB-IN", "CUT"),), docks_per_station=1)
    assert engine.scenario_from(json.loads(json.dumps(asdict(sc)))) == sc


def test_the_replay_trace_is_the_same_run_and_follows_the_aisles():
    sc = Scenario(hours=2, warmup_hours=0)
    t = engine.trace(LAYOUT, sc, "OPTIMISED", 3)
    assert t["metrics"] == {k: v for k, v in simulate(LAYOUT, sc, "OPTIMISED", 3).items() if k != "checks"}
    aisles = {frozenset((a, b)) for a, b, _ in LAYOUT.edges}
    for v in t["vehicles"]:
        at, last_end, battery = v["start"]["node"], 0.0, v["start"]["battery"]
        for s in v["segments"]:
            assert s["t0"] >= last_end - 0.1 and s["t1"] >= s["t0"]  # one thing at a time, in order
            assert s["path"][0] == at
            assert all(frozenset(p) in aisles for p in zip(s["path"], s["path"][1:], strict=False))
            assert s["battery"] <= battery + 1e-9 or s["kind"] == "CHARGE"
            at, last_end, battery = s["path"][-1], s["t1"], s["battery"]
    with pytest.raises(ScenarioError):
        engine.trace(LAYOUT, sc, "RANDOM", 1)
