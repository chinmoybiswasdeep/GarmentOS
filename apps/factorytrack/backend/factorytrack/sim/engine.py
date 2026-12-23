"""Transport simulation of a virtual vehicle fleet on the floor graph (SimPy).

What it models: transport requests arriving at random (Poisson) on weighted lanes between stations; a fleet
of identical vehicles that drive the shortest aisle path at a fixed speed, spend a random time picking up
and dropping off, and go to the charger when the battery runs low; and a dispatch policy that pairs waiting
requests with idle vehicles. Each request moves through CREATED -> QUEUED -> ASSIGNED -> PICKUP ->
IN_TRANSIT -> DELIVERED -> COMPLETED.

What it leaves out (stated wherever results are shown): congestion between vehicles, station buffers that
fill up, breakdowns, shifts and breaks, people, and any calibration against a real floor. It is a way to
compare policies under the same made-up demand, not a twin of a real factory. It never writes stock or
movements.

For one seed, every policy sees exactly the same requests and the same starting fleet (common random
numbers), so differences between policies come from the policy and not from luck.
"""

from __future__ import annotations

import math
import random
from collections.abc import Generator, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

import simpy

from ..layout import Layout

ENGINE = "transport-sim-1"
POLICIES = ("FIFO", "NEAREST")
POLICY_NAMES = {
    "FIFO": "First come, first served: the oldest request goes to the vehicle idle longest",
    "NEAREST": "Nearest pair: the idle vehicle and waiting request closest to each other are matched first",
}


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class Scenario:
    layout: str = "knit-floor"
    vehicles: int = 3
    tasks_per_hour: float = 36.0  # three vehicles keep up with this; 60 overloads them
    hours: float = 8.0
    warmup_hours: float = 0.5
    speed_m_s: float = 1.0
    pick_seconds: tuple[float, float] = (30.0, 60.0)
    drop_seconds: tuple[float, float] = (30.0, 60.0)
    battery_m: float = 4000.0  # metres a full battery drives
    recharge_below: float = 0.25  # go to the charger after a job when the battery is below this share
    charge_minutes: float = 30.0  # empty to full, charged at a constant rate
    blocked: tuple[tuple[str, str], ...] = ()  # aisles closed in this scenario

    def check(self, layout: Layout, distances: dict[str, dict[str, float]]) -> None:
        problems = []
        if not 1 <= self.vehicles <= 20:
            problems.append("vehicles must be 1 to 20")
        if not 0 < self.tasks_per_hour <= 600:
            problems.append("tasks_per_hour must be above 0 and at most 600")
        if not 0 < self.hours <= 24:
            problems.append("hours must be above 0 and at most 24")
        if not 0 <= self.warmup_hours < self.hours:
            problems.append("warmup_hours must be at least 0 and less than hours")
        if self.speed_m_s <= 0 or self.battery_m <= 0 or self.charge_minutes <= 0:
            problems.append("speed, battery and charge time must be positive")
        for lo, hi in (self.pick_seconds, self.drop_seconds):
            if not 0 <= lo <= hi:
                problems.append("handling times must satisfy 0 <= low <= high")
        for a, b in self.blocked:
            if not any({a, b} == {x, y} for x, y, _ in layout.edges):
                problems.append(f"{a}-{b} is not an aisle of the layout")
        codes = list(layout.stations)
        unreachable = [f"{a}->{b}" for a in codes for b in codes if b not in distances.get(a, {})]
        if unreachable:
            problems.append("closing those aisles cuts off part of the floor: " + ", ".join(unreachable[:4]))
        else:
            # The battery reserve must cover the longest job plus the trip to the charger.
            longest = max(max(d.values()) for d in distances.values())
            reserve = self.battery_m * self.recharge_below
            if reserve < 3 * longest:
                problems.append(f"the battery reserve ({reserve:.0f} m) must be at least {3 * longest:.0f} m")
        if problems:
            raise ScenarioError("; ".join(problems))


@dataclass(frozen=True)
class TaskSpec:
    at: float
    origin: str
    dest: str
    pick_s: float
    drop_s: float


@dataclass
class Task:
    id: int
    spec: TaskSpec
    state: str = "CREATED"
    vehicle: int | None = None
    assigned: float | None = None
    at_pickup: float | None = None
    picked: float | None = None
    delivered: float | None = None
    completed: float | None = None
    empty_m: float = 0.0
    loaded_m: float = 0.0

    @property
    def created(self) -> float:
        return self.spec.at


@dataclass
class Vehicle:
    id: int
    node: str
    battery_m: float
    idle_since: float = 0.0
    trips: list[tuple[float, float, str]] = field(
        default_factory=list
    )  # start, metres, EMPTY/LOADED/TO_CHARGER
    busy: list[tuple[float, float]] = field(default_factory=list)
    charging: list[tuple[float, float]] = field(default_factory=list)


def demand(layout: Layout, sc: Scenario, seed: int) -> list[TaskSpec]:
    """The requests of one replication. Depends only on the layout, the scenario and the seed."""
    rng = random.Random(f"demand-{seed}")
    lanes = layout.lanes
    weights = [w for _, _, w in lanes]
    horizon, rate = sc.hours * 3600, sc.tasks_per_hour / 3600
    out: list[TaskSpec] = []
    t = 0.0
    while True:
        t += rng.expovariate(rate)
        if t >= horizon:
            return out
        a, b, _ = rng.choices(lanes, weights)[0]
        out.append(TaskSpec(t, a, b, rng.uniform(*sc.pick_seconds), rng.uniform(*sc.drop_seconds)))


def fleet(layout: Layout, sc: Scenario, seed: int) -> list[tuple[str, float]]:
    """Where each vehicle starts and how full its battery is (50% to 100%), the same for every policy."""
    rng = random.Random(f"fleet-{seed}")
    return [(layout.charger, sc.battery_m * rng.uniform(0.5, 1.0)) for _ in range(sc.vehicles)]


class Run:
    def __init__(
        self,
        sc: Scenario,
        policy: str,
        distances: dict[str, dict[str, float]],
        charger: str,
        specs: Sequence[TaskSpec],
        start: Sequence[tuple[str, float]],
    ) -> None:
        if policy not in POLICIES:
            raise ScenarioError(f"Unknown policy {policy}")
        self.sc, self.policy, self.dist, self.charger = sc, policy, distances, charger
        self.env = simpy.Environment()
        self.specs = specs
        self.vehicles = [Vehicle(i + 1, node, battery) for i, (node, battery) in enumerate(start)]
        self.idle = list(self.vehicles)
        self.pending: list[Task] = []
        self.tasks: list[Task] = []
        self.window = (sc.warmup_hours * 3600, sc.hours * 3600)
        self.queue_area, self.queue_mark = 0.0, 0.0
        self.events: list[tuple[float, int, str]] = []  # time, task id, new state: kept for chronology checks

    # -- bookkeeping -------------------------------------------------------------------------------------
    def _overlap(self, a: float, b: float) -> float:
        lo, hi = self.window
        return max(0.0, min(b, hi) - max(a, lo))

    def _queue_changing(self) -> None:
        now = self.env.now
        self.queue_area += len(self.pending) * self._overlap(self.queue_mark, now)
        self.queue_mark = now

    def _state(self, task: Task, state: str) -> None:
        task.state = state
        self.events.append((self.env.now, task.id, state))

    # -- processes ---------------------------------------------------------------------------------------
    def arrivals(self) -> Generator[simpy.Event, None, None]:
        for i, spec in enumerate(self.specs):
            yield self.env.timeout(spec.at - self.env.now)
            task = Task(i + 1, spec)
            self.tasks.append(task)
            self._state(task, "CREATED")
            self._queue_changing()
            self.pending.append(task)
            self._state(task, "QUEUED")
            self.dispatch()

    def choose(self) -> tuple[Task, Vehicle]:
        if self.policy == "FIFO":
            return self.pending[0], min(self.idle, key=lambda v: (v.idle_since, v.id))
        return min(
            ((t, v) for t in self.pending for v in self.idle),
            key=lambda p: (self.dist[p[1].node][p[0].spec.origin], p[0].created, p[1].id),
        )

    def dispatch(self) -> None:
        while self.pending and self.idle:
            task, vehicle = self.choose()
            self._queue_changing()
            self.pending.remove(task)
            self.idle.remove(vehicle)
            task.vehicle, task.assigned = vehicle.id, self.env.now
            self._state(task, "ASSIGNED")
            self.env.process(self.serve(vehicle, task))

    def drive(self, v: Vehicle, to: str, kind: str) -> Generator[simpy.Event, None, float]:
        metres = self.dist[v.node][to]
        v.trips.append((self.env.now, metres, kind))
        if metres:
            yield self.env.timeout(metres / self.sc.speed_m_s)
        v.node = to
        v.battery_m -= metres
        if v.battery_m < 0:
            raise AssertionError(f"vehicle {v.id} ran out of battery")  # Scenario.check prevents this
        return metres

    def serve(self, v: Vehicle, task: Task) -> Generator[simpy.Event, Any, None]:
        began = self.env.now
        task.empty_m = yield from self.drive(v, task.spec.origin, "EMPTY")
        task.at_pickup = self.env.now
        self._state(task, "PICKUP")
        yield self.env.timeout(task.spec.pick_s)
        task.picked = self.env.now
        self._state(task, "IN_TRANSIT")
        task.loaded_m = yield from self.drive(v, task.spec.dest, "LOADED")
        yield self.env.timeout(task.spec.drop_s)
        task.delivered = task.completed = self.env.now
        self._state(task, "DELIVERED")
        self._state(task, "COMPLETED")
        v.busy.append((began, self.env.now))
        if v.battery_m < self.sc.battery_m * self.sc.recharge_below:
            yield from self.drive(v, self.charger, "TO_CHARGER")
            began = self.env.now
            minutes = (self.sc.battery_m - v.battery_m) / self.sc.battery_m * self.sc.charge_minutes
            yield self.env.timeout(minutes * 60)
            v.battery_m = self.sc.battery_m
            v.charging.append((began, self.env.now))
        v.idle_since = self.env.now
        self.idle.append(v)
        self.dispatch()

    # -- result ------------------------------------------------------------------------------------------
    def run(self) -> dict[str, Any]:
        self.env.process(self.arrivals())
        self.env.run(until=self.window[1])
        self._queue_changing()
        return self.metrics()

    def metrics(self) -> dict[str, Any]:
        lo, hi = self.window
        hours = (hi - lo) / 3600
        inside = [t for t in self.tasks if lo <= t.created < hi]
        waits = [t.at_pickup - t.created for t in inside if t.at_pickup is not None]
        leads = [t.completed - t.created for t in inside if t.completed is not None]
        done = [t for t in self.tasks if t.completed is not None and lo <= t.completed < hi]
        trips = [x for v in self.vehicles for x in v.trips if lo <= x[0] < hi]
        empty = sum(m for _, m, k in trips if k != "LOADED")
        loaded = sum(m for _, m, k in trips if k == "LOADED")
        busy = sum(self._overlap(a, b) for v in self.vehicles for a, b in v.busy)
        # A job still under way at the end counts as busy from its start.
        busy += sum(
            self._overlap(t.assigned, hi)
            for t in self.tasks
            if t.assigned is not None and t.completed is None
        )
        charging = sum(self._overlap(a, b) for v in self.vehicles for a, b in v.charging)
        capacity = len(self.vehicles) * (hi - lo)
        in_progress = sum(1 for t in self.tasks if t.assigned is not None and t.completed is None)
        return {
            "requests": len(inside),
            "completed": len(done),
            "throughput_per_hour": len(done) / hours,
            "wait_mean_s": _mean(waits),
            "wait_p95_s": _quantile(waits, 0.95),
            "wait_max_s": max(waits, default=0.0),
            "not_picked_up": len(inside) - len(waits),
            "lead_mean_s": _mean(leads),
            "empty_m": empty,
            "loaded_m": loaded,
            "empty_share": empty / (empty + loaded) if empty + loaded else 0.0,
            "utilization": busy / capacity,
            "charging_share": charging / capacity,
            "queue_mean": self.queue_area / (hi - lo),
            "queued_at_end": len(self.pending),
            "in_progress_at_end": in_progress,
            "checks": self.checks(),
        }

    def checks(self) -> dict[str, bool]:
        completed = sum(1 for t in self.tasks if t.completed is not None)
        in_progress = sum(1 for t in self.tasks if t.assigned is not None and t.completed is None)
        conserved = len(self.tasks) == completed + in_progress + len(self.pending)
        order = ["CREATED", "QUEUED", "ASSIGNED", "PICKUP", "IN_TRANSIT", "DELIVERED", "COMPLETED"]
        seen: dict[int, tuple[float, int]] = {}
        chronological = True
        for at, tid, state in self.events:
            step = order.index(state)
            last = seen.get(tid, (0.0, -1))
            if step != last[1] + 1 or at < last[0]:
                chronological = False
            seen[tid] = (at, step)
        return {"conservation": conserved, "chronology": chronological}


def simulate(layout: Layout, sc: Scenario, policy: str, seed: int) -> dict[str, Any]:
    blocked = frozenset(tuple(b) for b in sc.blocked)
    distances = layout.distances(blocked)  # type: ignore[arg-type]
    sc.check(layout, distances)
    return Run(sc, policy, distances, layout.charger, demand(layout, sc, seed), fleet(layout, sc, seed)).run()


def compare(layout: Layout, sc: Scenario, policies: Sequence[str], seeds: Sequence[int]) -> dict[str, Any]:
    """Every policy on every seed, then the mean and a 95% interval across seeds, and each policy's paired
    difference from the first one (same seeds, so the pairing removes most of the run-to-run noise)."""
    if not policies or len(set(policies)) != len(policies) or any(p not in POLICIES for p in policies):
        raise ScenarioError(f"Choose policies from {', '.join(POLICIES)}, each once")
    if not 2 <= len(seeds) <= 30 or len(set(seeds)) != len(seeds):
        raise ScenarioError("Use 2 to 30 different seeds")
    runs = [{"policy": p, "seed": s, **simulate(layout, sc, p, s)} for s in seeds for p in policies]
    summary = {p: _summarise([r for r in runs if r["policy"] == p]) for p in policies}
    base = policies[0]
    paired: dict[str, dict[str, dict[str, float]]] = {}
    for p in policies[1:]:
        paired[p] = {}
        for m in METRICS:
            diffs = [
                next(r[m] for r in runs if r["policy"] == p and r["seed"] == s)
                - next(r[m] for r in runs if r["policy"] == base and r["seed"] == s)
                for s in seeds
            ]
            paired[p][m] = _interval(diffs)
    return {
        "engine": ENGINE,
        "layout": {"code": layout.code, "version": layout.version},
        "scenario": asdict(sc),
        "policies": {p: POLICY_NAMES[p] for p in policies},
        "seeds": list(seeds),
        "baseline": base,
        "summary": summary,
        "paired": paired,
        "runs": runs,
        "checks": {
            "conservation": all(r["checks"]["conservation"] for r in runs),
            "chronology": all(r["checks"]["chronology"] for r in runs),
        },
    }


METRICS = (
    "throughput_per_hour",
    "wait_mean_s",
    "wait_p95_s",
    "wait_max_s",
    "not_picked_up",
    "lead_mean_s",
    "empty_m",
    "empty_share",
    "utilization",
    "charging_share",
    "queue_mean",
    "queued_at_end",
)


def _summarise(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    return {m: _interval([r[m] for r in runs]) for m in METRICS}


# Two-sided 95% Student t critical values by degrees of freedom.
_T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}
_T95 |= {10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110}
_T95 |= {18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060}
_T95 |= {26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045}


def _interval(xs: list[float]) -> dict[str, float]:
    n = len(xs)
    mean = _mean(xs)
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    half = _T95.get(n - 1, 1.96) * sd / math.sqrt(n) if n > 1 else 0.0
    return {"mean": mean, "sd": sd, "low": mean - half, "high": mean + half, "n": n}


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _quantile(xs: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (the usual 'type 7' definition)."""
    if not xs:
        return 0.0
    s = sorted(xs)
    pos = (len(s) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)
