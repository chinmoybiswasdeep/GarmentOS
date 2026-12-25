"""Production scheduling: one CP-SAT model and two list-scheduling baselines on the same constraints.

Pure functions over plain data, so the model can be tested without a database. What is modelled:

* Each order passes three stages in order: cutting, then sewing, then finishing (precedence).
* Cutting and finishing are shared areas with a number of parallel stations (cumulative capacity).
* Sewing runs on exactly one line able to sew the product category (line capability), and a line sews
  one order at a time (no overlap).
* Time is counted in working minutes of the factory's standard shift. Friday is the weekly holiday.
  A line's output rate is its operators times the measured efficiency.
* An order cannot start before its release time (when its material is reserved or due to arrive).
* Downtime windows block a line.
* Changeover: a fixed setup is added to every order on a line. Real changeovers depend on the previous
  order; this is an upper bound, not a sequence-dependent model.

Not modelled: operator skills, overtime, splitting an order across lines, partial deliveries, WIP limits.
The objective is total tardiness (minutes after the due date), then makespan.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any

from ortools.sat.python import cp_model


@dataclass(frozen=True)
class Line:
    code: str
    operators: int
    capabilities: frozenset[str] | None = None  # None: sews every category

    def can_sew(self, category: str) -> bool:
        return self.capabilities is None or category in self.capabilities


@dataclass(frozen=True)
class Job:
    order_no: str
    category: str
    pieces: int
    sew_minutes: float  # standard minutes for the whole order (pieces x SAM)
    release: int  # working minute from which work may start
    due: int  # working minute by which finishing should end
    order_date: str  # ISO date, for first-come-first-served


@dataclass(frozen=True)
class Params:
    efficiency: float = 0.75  # share of operator time that produces standard minutes
    setup_minutes: int = 90  # changeover added to every order on a line
    # Assumed, not measured: a cutting table cuts a lay of many plies at once (about 60 plies of a 6-minute marker).
    cut_minutes_per_piece: float = 0.12
    cut_stations: int = 2
    finish_minutes_per_piece: float = 1.2
    finish_stations: int = 3
    finish_team: int = 6  # people per finishing station
    time_limit_s: float = 10.0
    seed: int = 7
    hard_due_dates: bool = False


@dataclass
class Plan:
    method: str
    status: str
    assignments: list[dict[str, Any]] = field(default_factory=list)
    unscheduled: list[dict[str, str]] = field(default_factory=list)
    runtime_ms: int = 0
    objective: int | None = None


def durations(job: Job, line: Line, p: Params) -> tuple[int, int, int]:
    cut = math.ceil(job.pieces * p.cut_minutes_per_piece)
    sew = math.ceil(job.sew_minutes / (line.operators * p.efficiency)) + p.setup_minutes
    finish = math.ceil(job.pieces * p.finish_minutes_per_piece / p.finish_team)
    return cut, sew, finish


def _eligible(jobs: list[Job], lines: list[Line]) -> tuple[list[Job], list[dict[str, str]]]:
    ok, skipped = [], []
    for j in jobs:
        if any(line.can_sew(j.category) for line in lines):
            ok.append(j)
        else:
            skipped.append({"order_no": j.order_no, "reason": f"No line is able to sew {j.category}"})
    return ok, skipped


def solve(
    jobs: list[Job],
    lines: list[Line],
    downtime: dict[str, list[tuple[int, int]]],
    p: Params,
    hint: Plan | None = None,
) -> Plan:
    """Optimise all stages at once. A feasible `hint` (a list schedule) is the solver's starting point, so the
    result is at least as good as the hint whenever the solver returns a solution."""
    started = time.perf_counter()
    jobs, skipped = _eligible(jobs, lines)
    plan = Plan(method="CP_SAT", status="EMPTY", unscheduled=skipped)
    if not jobs:
        return plan
    horizon = max(j.release for j in jobs) + sum(
        sum(durations(j, min(lines, key=lambda x: x.operators), p))
        for j in jobs  # slowest line: an upper bound
    )
    horizon += max((e for windows in downtime.values() for _, e in windows), default=0)
    horizon = max(horizon, max(j.due for j in jobs)) + 1
    m = cp_model.CpModel()
    cut_iv: list[Any] = []
    finish_iv: list[Any] = []
    per_line: dict[str, list[Any]] = {line.code: [] for line in lines}
    record: dict[str, dict[str, Any]] = {}
    tardiness = []
    for j in jobs:
        cut_len = math.ceil(j.pieces * p.cut_minutes_per_piece)
        fin_len = math.ceil(j.pieces * p.finish_minutes_per_piece / p.finish_team)
        cut_s = m.new_int_var(j.release, horizon, f"cut_s_{j.order_no}")
        cut_iv.append(m.new_fixed_size_interval_var(cut_s, cut_len, f"cut_{j.order_no}"))
        sew_s = m.new_int_var(0, horizon, f"sew_s_{j.order_no}")
        sew_e = m.new_int_var(0, horizon, f"sew_e_{j.order_no}")
        m.add(sew_s >= cut_s + cut_len)
        choices = {}
        for line in lines:
            if not line.can_sew(j.category):
                continue
            here = m.new_bool_var(f"on_{j.order_no}_{line.code}")
            length = durations(j, line, p)[1]
            per_line[line.code].append(
                m.new_optional_fixed_size_interval_var(sew_s, length, here, f"sew_{j.order_no}_{line.code}")
            )
            m.add(sew_e == sew_s + length).only_enforce_if(here)
            choices[line.code] = here
        m.add_exactly_one(choices.values())
        fin_s = m.new_int_var(0, horizon, f"fin_s_{j.order_no}")
        m.add(fin_s >= sew_e)
        finish_iv.append(m.new_fixed_size_interval_var(fin_s, fin_len, f"fin_{j.order_no}"))
        end = fin_s + fin_len
        if p.hard_due_dates:
            m.add(end <= j.due)
        late = m.new_int_var(0, horizon, f"late_{j.order_no}")
        m.add(late >= end - j.due)
        tardiness.append(late)
        record[j.order_no] = {
            "cut": cut_s,
            "cut_len": cut_len,
            "sew": sew_s,
            "sew_end": sew_e,
            "fin": fin_s,
            "fin_len": fin_len,
            "lines": choices,
        }
    for code, intervals in per_line.items():
        for k, (s, e) in enumerate(downtime.get(code, [])):
            intervals.append(m.new_fixed_size_interval_var(s, e - s, f"down_{code}_{k}"))
        if intervals:
            m.add_no_overlap(intervals)
    m.add_cumulative(cut_iv, [1] * len(cut_iv), p.cut_stations)
    m.add_cumulative(finish_iv, [1] * len(finish_iv), p.finish_stations)
    makespan = m.new_int_var(0, horizon, "makespan")
    m.add_max_equality(makespan, [r["fin"] + r["fin_len"] for r in record.values()])
    # Tardiness first; makespan only breaks ties (it is smaller than one minute of tardiness in weight).
    m.minimize(sum(tardiness) * (horizon + 1) + makespan)
    if hint is not None and not hint.unscheduled and {a["order_no"] for a in hint.assignments} == set(record):
        lates = dict(zip(record, tardiness, strict=True))
        for a in hint.assignments:
            r = record[a["order_no"]]
            m.add_hint(r["cut"], a["cut_start"])
            m.add_hint(r["sew"], a["sew_start"])
            m.add_hint(r["sew_end"], a["sew_end"])
            m.add_hint(r["fin"], a["finish_start"])
            for code, var in r["lines"].items():
                m.add_hint(var, code == a["line"])
            m.add_hint(lates[a["order_no"]], max(0, a["finish_end"] - a["due"]))
        m.add_hint(makespan, max(a["finish_end"] for a in hint.assignments))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = p.time_limit_s
    solver.parameters.random_seed = p.seed
    solver.parameters.num_workers = 1  # one worker: the same input gives the same plan
    status = solver.solve(m)
    plan.status = solver.status_name(status)
    plan.runtime_ms = round((time.perf_counter() - started) * 1000)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        plan.objective = round(solver.objective_value)
        for j in jobs:
            r = record[j.order_no]
            line = next(code for code, var in r["lines"].items() if solver.boolean_value(var))
            plan.assignments.append(
                _row(
                    j,
                    line,
                    solver.value(r["cut"]),
                    r["cut_len"],
                    solver.value(r["sew"]),
                    solver.value(r["sew_end"]),
                    solver.value(r["fin"]),
                    r["fin_len"],
                )
            )
    return plan


def _row(
    j: Job, line: str, cut: int, cut_len: int, sew: int, sew_end: int, fin: int, fin_len: int
) -> dict[str, Any]:
    return {
        "order_no": j.order_no,
        "line": line,
        "cut_start": cut,
        "cut_end": cut + cut_len,
        "sew_start": sew,
        "sew_end": sew_end,
        "finish_start": fin,
        "finish_end": fin + fin_len,
        "due": j.due,
        "release": j.release,
    }


def _first_free(busy: list[tuple[int, int]], start: int, length: int) -> int:
    """Earliest start at or after `start` for a task of `length` that overlaps none of the busy windows."""
    for s, e in sorted(busy):
        if start + length <= s:
            break
        if start < e:
            start = max(start, e)
    return start


def _first_free_station(stations: list[list[tuple[int, int]]], start: int, length: int) -> tuple[int, int]:
    options = [(_first_free(b, start, length), k) for k, b in enumerate(stations)]
    return min(options)


def list_schedule(
    jobs: list[Job], lines: list[Line], downtime: dict[str, list[tuple[int, int]]], p: Params, rule: str
) -> Plan:
    """Take orders one by one in the rule's order; give each the earliest slot at every stage."""
    started = time.perf_counter()
    jobs, skipped = _eligible(jobs, lines)
    key = {"FIFO": lambda j: (j.order_date, j.order_no), "EDD": lambda j: (j.due, j.order_no)}[rule]
    plan = Plan(method=rule, status="FEASIBLE" if jobs else "EMPTY", unscheduled=skipped)
    cut_st: list[list[tuple[int, int]]] = [[] for _ in range(p.cut_stations)]
    fin_st: list[list[tuple[int, int]]] = [[] for _ in range(p.finish_stations)]
    line_busy = {line.code: list(downtime.get(line.code, [])) for line in lines}
    for j in sorted(jobs, key=key):
        cut_len = math.ceil(j.pieces * p.cut_minutes_per_piece)
        cut, k = _first_free_station(cut_st, j.release, cut_len)
        cut_st[k].append((cut, cut + cut_len))
        best = None
        for line in lines:
            if not line.can_sew(j.category):
                continue
            length = durations(j, line, p)[1]
            s = _first_free(line_busy[line.code], cut + cut_len, length)
            if best is None or (s + length, line.code) < (best[0] + best[1], best[2]):
                best = (s, length, line.code)
        if best is None:  # _eligible keeps only jobs that some line can sew
            raise RuntimeError(f"no line for {j.order_no}")
        sew, sew_len, code = best
        line_busy[code].append((sew, sew + sew_len))
        fin_len = math.ceil(j.pieces * p.finish_minutes_per_piece / p.finish_team)
        fin, k = _first_free_station(fin_st, sew + sew_len, fin_len)
        fin_st[k].append((fin, fin + fin_len))
        plan.assignments.append(_row(j, code, cut, cut_len, sew, sew + sew_len, fin, fin_len))
    plan.runtime_ms = round((time.perf_counter() - started) * 1000)
    return plan


def evaluate(plan: Plan, lines: list[Line], day_minutes: int) -> dict[str, Any]:
    """The same measures for every method, from the assignments alone."""
    rows = plan.assignments
    if not rows:
        return {
            "orders": 0,
            "late_orders": 0,
            "total_tardiness_days": 0.0,
            "makespan_days": 0.0,
            "line_utilisation": None,
        }
    makespan = max(r["finish_end"] for r in rows)
    lateness = [max(0, r["finish_end"] - r["due"]) for r in rows]
    busy = sum(r["sew_end"] - r["sew_start"] for r in rows)
    return {
        "orders": len(rows),
        "late_orders": sum(1 for x in lateness if x > 0),
        "total_tardiness_days": round(sum(lateness) / day_minutes, 2),
        "max_lateness_days": round(max(lateness) / day_minutes, 2),
        "makespan_days": round(makespan / day_minutes, 2),
        "line_utilisation": round(busy / (len(lines) * makespan), 4) if makespan else None,
    }


def violations(
    plan: Plan, jobs: list[Job], lines: list[Line], downtime: dict[str, list[tuple[int, int]]], p: Params
) -> list[str]:
    """Check a plan against every modelled constraint. An empty list means none is broken."""
    found = []
    by_no = {j.order_no: j for j in jobs}
    by_line = {line.code: line for line in lines}

    def overlaps(windows: list[tuple[int, int]]) -> bool:
        w = sorted(windows)
        return any(a[1] > b[0] for a, b in zip(w, w[1:], strict=False))

    def over_capacity(windows: list[tuple[int, int]], cap: int) -> bool:
        points = sorted(
            [(s, 1) for s, _ in windows] + [(e, -1) for _, e in windows], key=lambda x: (x[0], x[1])
        )
        load = 0
        for _, d in points:
            load += d
            if load > cap:
                return True
        return False

    for r in plan.assignments:
        j, line = by_no[r["order_no"]], by_line[r["line"]]
        if r["cut_start"] < j.release:
            found.append(f"{j.order_no}: cutting starts before the material is released")
        if not (r["cut_end"] <= r["sew_start"] and r["sew_end"] <= r["finish_start"]):
            found.append(f"{j.order_no}: stages out of order")
        if not line.can_sew(j.category):
            found.append(f"{j.order_no}: {line.code} cannot sew {j.category}")
        if r["sew_end"] - r["sew_start"] != durations(j, line, p)[1]:
            found.append(f"{j.order_no}: sewing time does not match the line's rate")
        if p.hard_due_dates and r["finish_end"] > j.due:
            found.append(f"{j.order_no}: finishes after its due date")
    for code in by_line:
        windows = [(r["sew_start"], r["sew_end"]) for r in plan.assignments if r["line"] == code]
        if overlaps(windows + list(downtime.get(code, []))):
            found.append(f"{code}: two orders, or an order and downtime, overlap")
    if over_capacity([(r["cut_start"], r["cut_end"]) for r in plan.assignments], p.cut_stations):
        found.append("cutting: more orders at once than stations")
    if over_capacity([(r["finish_start"], r["finish_end"]) for r in plan.assignments], p.finish_stations):
        found.append("finishing: more orders at once than stations")
    return found
