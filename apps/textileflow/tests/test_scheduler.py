"""The scheduling core on generated instances; no database. The API tests are in test_planning.py."""

import random

import pytest
from textileflow.planning.scheduler import Job, Line, Params, evaluate, list_schedule, solve, violations

DAY = 480
LINES = [Line("L1", 54), Line("L2", 62), Line("L3", 60, frozenset({"T-Shirt", "Polo Shirt"}))]
FAST = Params(time_limit_s=5)


def instance(seed: int, n: int = 8) -> list[Job]:
    rng = random.Random(seed)
    cats = {"T-Shirt": 7, "Polo Shirt": 13, "Hoodie": 24, "Sweatpants": 17}
    jobs = []
    for k in range(n):
        cat = rng.choice(list(cats))
        pieces = rng.randrange(300, 3000, 50)
        jobs.append(
            Job(
                order_no=f"SO-{k:03d}",
                category=cat,
                pieces=pieces,
                sew_minutes=pieces * cats[cat],
                release=rng.choice([0, 0, DAY, 3 * DAY]),
                due=rng.randrange(3, 15) * DAY,
                order_date=f"2026-11-{10 + k:02d}",
            )
        )
    return jobs


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_method_respects_every_modelled_constraint(seed):
    jobs = instance(seed)
    downtime = {"L1": [(DAY, DAY + 120)]}
    for plan in (
        solve(jobs, LINES, downtime, FAST),
        list_schedule(jobs, LINES, downtime, FAST, "FIFO"),
        list_schedule(jobs, LINES, downtime, FAST, "EDD"),
    ):
        assert plan.status in ("OPTIMAL", "FEASIBLE"), plan.method
        assert len(plan.assignments) == len(jobs)
        assert violations(plan, jobs, LINES, downtime, FAST) == [], plan.method


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_solver_is_never_later_than_either_baseline_when_it_proves_optimality(seed):
    jobs = instance(seed, n=6)
    best = solve(jobs, LINES, {}, FAST)
    assert best.status == "OPTIMAL"
    late = evaluate(best, LINES, DAY)["total_tardiness_days"]
    for rule in ("FIFO", "EDD"):
        assert (
            late <= evaluate(list_schedule(jobs, LINES, {}, FAST, rule), LINES, DAY)["total_tardiness_days"]
        )


def test_the_same_input_gives_the_same_plan():
    jobs = instance(4)
    assert solve(jobs, LINES, {}, FAST).assignments == solve(jobs, LINES, {}, FAST).assignments


def test_an_order_no_line_can_sew_is_reported_not_dropped_silently():
    knit = frozenset({"T-Shirt", "Polo Shirt", "Hoodie", "Sweatpants"})
    lines = [Line("L1", 54, knit), Line("L2", 62, knit)]  # every line lists what it sews
    jobs = [Job("SO-X", "Jacket", 100, 3000, 0, 5 * DAY, "2026-11-01")] + instance(5, n=3)
    plan = solve(jobs, lines, {}, FAST)
    assert plan.unscheduled == [{"order_no": "SO-X", "reason": "No line is able to sew Jacket"}]
    assert {r["order_no"] for r in plan.assignments} == {j.order_no for j in jobs[1:]}


def test_capability_and_release_are_kept():
    jobs = [Job("SO-H", "Hoodie", 1000, 24000, 2 * DAY, 20 * DAY, "2026-11-01")]
    for plan in (solve(jobs, LINES, {}, FAST), list_schedule(jobs, LINES, {}, FAST, "EDD")):
        (row,) = plan.assignments
        assert row["line"] in ("L1", "L2") and row["cut_start"] >= 2 * DAY


def test_impossible_hard_due_dates_are_reported_infeasible():
    jobs = [Job("SO-1", "Hoodie", 3000, 72000, 0, DAY, "2026-11-01")]  # days of sewing, due in one
    plan = solve(jobs, LINES, {}, Params(time_limit_s=5, hard_due_dates=True))
    assert plan.status == "INFEASIBLE" and plan.assignments == []
