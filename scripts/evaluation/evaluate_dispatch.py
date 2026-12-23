"""Compare FactoryTrack's two dispatch policies in the transport simulation, with fixed seeds.

    python scripts/evaluation/evaluate_dispatch.py [--seeds 20]

Writes evaluations/factorytrack/dispatch.json and dispatch.md. Every scenario runs both policies on the
same seeds, so each policy faces exactly the same requests (common random numbers). Intervals are 95%
Student t intervals across seeds; paired differences are NEAREST minus FIFO, seed by seed.

The simulation is not calibrated against any real floor: the layout, demand, speeds and handling times are
made up. It shows how the two rules behave relative to each other under those assumptions, nothing more.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

from factorytrack import layout as layouts
from factorytrack.sim.engine import ENGINE, POLICY_NAMES, Scenario, compare

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/factorytrack"
POLICIES = ["FIFO", "NEAREST"]


def fmt(x: dict, scale: float = 1.0, digits: int = 1) -> str:
    return f"{x['mean'] * scale:.{digits}f} ({x['low'] * scale:.{digits}f} to {x['high'] * scale:.{digits}f})"


def direction(diff: dict, lower: str, higher: str) -> str:
    """Name what the paired interval shows, or say that it does not exclude no difference."""
    if diff["high"] < 0:
        return lower
    if diff["low"] > 0:
        return higher
    return "no clear difference"


def verdict(run: dict) -> str:
    """The base scenario's findings in words, written from the numbers so a rerun cannot leave them stale."""
    demand = run["scenario"]["tasks_per_hour"]
    s, d = run["summary"], run["paired"]["NEAREST"]
    keeps_up = all(abs(s[p]["throughput_per_hour"]["mean"] - demand) <= 0.03 * demand for p in POLICIES)
    first = (
        f"Both rules complete close to the {demand:g} requests per hour that arrive, so the fleet keeps up "
        "and the rules differ in waiting and empty driving rather than in output."
        if keeps_up
        else f"At least one rule completes noticeably fewer than the {demand:g} requests per hour that arrive."
    )
    mean = direction(d["wait_mean_s"], "NEAREST shortens the mean wait", "NEAREST lengthens the mean wait")
    worst = direction(d["wait_max_s"], "and shortens the longest wait", "but lengthens the longest wait")
    if worst == "no clear difference":
        worst = "with no clear difference in the longest wait"
    text = f"{first} {mean} {worst} (paired intervals above)."
    if d["wait_max_s"]["low"] > 0:
        text += (
            " The likely cause, not measured separately: under NEAREST a request far from where vehicles "
            "finish their jobs can be passed over again and again, and nothing in the rule prevents it. A real "
            "dispatcher would need an age limit or priority."
        )
    return text


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=20)
    a = p.parse_args()
    seeds = list(range(1, a.seeds + 1))
    layout = layouts.load()
    started = time.perf_counter()
    base = Scenario()
    main_run = compare(layout, base, POLICIES, seeds)
    fleets = {n: compare(layout, Scenario(vehicles=n), POLICIES, seeds) for n in (2, 3, 4, 5)}
    loads = {r: compare(layout, Scenario(tasks_per_hour=r), POLICIES, seeds) for r in (24.0, 36.0, 48.0)}
    closed = compare(layout, Scenario(blocked=(("FAB-IN", "CUT"),)), POLICIES, seeds)
    seconds = time.perf_counter() - started
    every = [main_run, *fleets.values(), *loads.values(), closed]
    checks = {
        "runs": sum(len(r["runs"]) for r in every),
        "conservation": all(r["checks"]["conservation"] for r in every),
        "chronology": all(r["checks"]["chronology"] for r in every),
    }

    OUT.mkdir(parents=True, exist_ok=True)
    data = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": f"{platform.platform()}, {platform.processor() or platform.machine()}",
        "engine": ENGINE,
        "layout": {"code": layout.code, "version": layout.version},
        "seeds": seeds,
        "seconds": round(seconds, 2),
        "checks": checks,
        "baseline": main_run,
        "fleet_sizes": {str(n): {"summary": r["summary"], "paired": r["paired"]} for n, r in fleets.items()},
        "loads": {str(k): {"summary": r["summary"], "paired": r["paired"]} for k, r in loads.items()},
        "closed_aisle": {
            "summary": closed["summary"],
            "paired": closed["paired"],
            "scenario": closed["scenario"],
        },
    }
    (OUT / "dispatch.json").write_text(json.dumps(data, indent=2, default=str))

    s, d = main_run["summary"], main_run["paired"]["NEAREST"]
    rows = [
        ("Requests completed per hour", "throughput_per_hour", 1, 1),
        ("Mean wait for a vehicle (min)", "wait_mean_s", 1 / 60, 2),
        ("95th percentile wait (min)", "wait_p95_s", 1 / 60, 2),
        ("Longest wait (min)", "wait_max_s", 1 / 60, 1),
        ("Mean time from request to delivery (min)", "lead_mean_s", 1 / 60, 2),
        ("Share of driving done empty (%)", "empty_share", 100, 1),
        ("Vehicle time on jobs (%)", "utilization", 100, 1),
        ("Vehicle time charging (%)", "charging_share", 100, 1),
        ("Mean requests waiting", "queue_mean", 1, 2),
        ("Requests still waiting at the end", "queued_at_end", 1, 1),
    ]
    sc = main_run["scenario"]
    md = [
        "# FactoryTrack dispatch comparison (simulation)",
        "",
        f"Run {data['run_at']} on {data['machine']}. Engine `{ENGINE}`, layout `{layout.code}` v{layout.version}, "
        f"seeds 1 to {len(seeds)}. {checks['runs']} simulated shifts in {seconds:.1f} s.",
        "",
        "**This is a simulation of a made-up floor.** The layout, demand, vehicle speed, handling times and "
        "battery figures are assumptions written for the demo, not measurements. The results compare two "
        "dispatch rules under those assumptions; they do not predict what a real fleet would do, and no "
        "vehicle is controlled by this software.",
        "",
        "## Policies",
        "",
        *[f"- **{k}**: {v}" for k, v in POLICY_NAMES.items()],
        "",
        "## Base scenario",
        "",
        f"{sc['vehicles']} vehicles; {sc['tasks_per_hour']:g} transport requests per hour on average (Poisson "
        f"arrivals on {len(layout.lanes)} weighted lanes); an {sc['hours']:g}-hour shift with the first "
        f"{sc['warmup_hours'] * 60:g} minutes discarded; {sc['speed_m_s']:g} m/s along the shortest aisle path; "
        f"{sc['pick_seconds'][0]:g} to {sc['pick_seconds'][1]:g} s to pick up and the same to drop off; "
        f"{sc['battery_m']:g} m per charge, charging below {sc['recharge_below']:.0%}, "
        f"{sc['charge_minutes']:g} minutes from empty to full.",
        "",
        "Mean across seeds, with the 95% interval in brackets.",
        "",
        "| Measure | FIFO | NEAREST | NEAREST minus FIFO (paired) |",
        "|---|---|---|---|",
    ]
    for label, key, scale, digits in rows:
        md.append(
            f"| {label} | {fmt(s['FIFO'][key], scale, digits)} | {fmt(s['NEAREST'][key], scale, digits)} | "
            f"{fmt(d[key], scale, digits)} |"
        )
    md += [
        "",
        verdict(main_run),
        "",
        "Intervals are symmetric t intervals; a lower bound below zero for a count only means zero cannot be "
        "ruled out.",
        "",
        "## Fleet size (36 requests per hour)",
        "",
        "| Vehicles | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Time on jobs (%) | Waiting at end |",
        "|---|---|---|---|---|---|---|",
    ]
    for n, r in fleets.items():
        for pol in POLICIES:
            x = r["summary"][pol]
            md.append(
                f"| {n} | {pol} | {fmt(x['throughput_per_hour'])} | {fmt(x['wait_mean_s'], 1 / 60, 2)} | "
                f"{fmt(x['wait_max_s'], 1 / 60)} | {fmt(x['utilization'], 100)} | {fmt(x['queued_at_end'])} |"
            )
    md += [
        "",
        "## Demand (3 vehicles)",
        "",
        "| Requests per hour | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Waiting at end |",
        "|---|---|---|---|---|---|",
    ]
    for k, r in loads.items():
        for pol in POLICIES:
            x = r["summary"][pol]
            md.append(
                f"| {k:g} | {pol} | {fmt(x['throughput_per_hour'])} | {fmt(x['wait_mean_s'], 1 / 60, 2)} | "
                f"{fmt(x['wait_max_s'], 1 / 60)} | {fmt(x['queued_at_end'])} |"
            )
    c = closed["summary"]
    md += [
        "",
        "## Aisle between fabric inspection and cutting closed (base scenario otherwise)",
        "",
        "| Policy | Completed per hour | Mean wait (min) | Share of driving done empty (%) |",
        "|---|---|---|---|",
        *[
            f"| {pol} | {fmt(c[pol]['throughput_per_hour'])} | {fmt(c[pol]['wait_mean_s'], 1 / 60, 2)} | "
            f"{fmt(c[pol]['empty_share'], 100)} |"
            for pol in POLICIES
        ],
        "",
        "## Checks",
        "",
        f"- Every request accounted for (created = completed + under way + waiting) in all {checks['runs']} runs: "
        f"{'yes' if checks['conservation'] else 'NO'}.",
        f"- Every request passed through its states in order, never back in time: "
        f"{'yes' if checks['chronology'] else 'NO'}.",
        "- Cases with a known answer (one vehicle and one request; nearest against longest-idle vehicle; "
        "charging time) are in `apps/factorytrack/tests/test_sim.py`.",
        "",
        "## Not modelled",
        "",
        "Vehicles blocking each other in aisles, station buffers filling up, breakdowns, shifts and breaks, "
        "people doing the transport, and any data from a real floor. Results depend on the made-up layout "
        "and demand; with other assumptions the size of the difference, and possibly its direction, may change.",
        "",
    ]
    (OUT / "dispatch.md").write_text("\n".join(md))
    print(f"Wrote {OUT / 'dispatch.md'} ({checks['runs']} runs in {seconds:.1f} s)")


if __name__ == "__main__":
    main()
