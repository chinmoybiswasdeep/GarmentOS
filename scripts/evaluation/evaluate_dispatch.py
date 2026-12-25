"""Compare manual handling and FactoryTrack's three dispatch policies in the transport simulation.

    python scripts/evaluation/evaluate_dispatch.py [--seeds 20]

Writes evaluations/factorytrack/dispatch.json and dispatch.md. Every scenario runs every policy on the same
seeds, so each faces exactly the same requests (common random numbers). Intervals are 95% Student t
intervals across seeds; paired differences are taken seed by seed.

OPTIMISED has one setting, the credit for waiting (`age_weight`). It was chosen on seeds 101 to 110; the
figures reported here use seeds 1 to 20, which played no part in choosing it. The sweep is rerun and
reported below so the choice can be checked.

The simulation is not calibrated against any real floor: the layout, demand, speeds and handling times are
made up. It shows how the rules behave relative to each other under those assumptions, nothing more.
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from factorytrack import layout as layouts
from factorytrack.sim.engine import ENGINE, POLICIES, POLICY_NAMES, Scenario, ScenarioError, compare, simulate

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/factorytrack"
ALL = list(POLICIES)
TUNING_SEEDS = list(range(101, 111))
WEIGHTS = (0.0, 0.1, 0.25, 0.5, 1.0, 2.0)

# label, key, scale, digits, which way is better (-1 lower, +1 higher, 0 neither)
ROWS = [
    ("Requests completed per hour", "throughput_per_hour", 1, 1, +1),
    ("Mean wait for pickup (min)", "wait_mean_s", 1 / 60, 2, -1),
    ("95th percentile wait (min)", "wait_p95_s", 1 / 60, 2, -1),
    ("Longest wait (min)", "wait_max_s", 1 / 60, 1, -1),
    ("Mean time from request to delivery (min)", "lead_mean_s", 1 / 60, 2, -1),
    ("Delivered by the due time (%)", "on_time_share", 100, 1, +1),
    ("Mean lateness (min)", "tardiness_mean_s", 1 / 60, 2, -1),
    ("Requests waiting over 20 min (starved)", "starved", 1, 1, -1),
    ("Distance travelled (km)", "travel_m", 1 / 1000, 2, -1),
    ("Share of travel done empty (%)", "empty_share", 100, 1, -1),
    ("Time on jobs (%)", "utilization", 100, 1, 0),
    ("Time charging (%)", "charging_share", 100, 1, -1),
    ("Mean wait for a free dock (s)", "dock_wait_mean_s", 1, 1, -1),
    ("Mean requests waiting", "queue_mean", 1, 2, -1),
    ("Mean requests open (work in progress)", "wip_mean", 1, 2, -1),
    ("Requests still waiting at the end", "queued_at_end", 1, 1, -1),
]
HEADS = {
    "throughput_per_hour": ("Completed per hour", 1, 1),
    "wait_mean_s": ("Mean wait (min)", 1 / 60, 2),
    "empty_share": ("Travel empty (%)", 100, 1),
    "dock_wait_mean_s": ("Wait for a dock (s)", 1, 1),
}


def fmt(x: dict, scale: float = 1.0, digits: int = 1) -> str:
    return f"{x['mean'] * scale:.{digits}f} ({x['low'] * scale:.{digits}f} to {x['high'] * scale:.{digits}f})"


def judge(diff: dict, better: int) -> str:
    """What a paired interval (B minus A) shows for B, or that it does not exclude no difference."""
    if diff["low"] <= 0 <= diff["high"]:
        return "no clear difference"
    up = diff["low"] > 0
    if better == 0:
        return "higher" if up else "lower"
    return "better" if up == (better > 0) else "worse"


def head_to_head(run: dict, b: str) -> tuple[list[str], dict[str, list[str]]]:
    """Table rows and a tally of B against the run's baseline on each measure where a direction is better."""
    d = run["paired"][b]
    rows: list[str] = []
    tally: dict[str, list[str]] = {"better": [], "worse": [], "no clear difference": []}
    for label, key, scale, digits, better in ROWS:
        j = judge(d[key], better)
        rows.append(f"| {label} | {fmt(d[key], scale, digits)} | {j} |")
        if better:
            tally[j].append(label.split(" (")[0].lower())
    return rows, tally


def slim(r: dict) -> dict[str, Any]:
    return {"summary": r["summary"], "paired": r["paired"], "scenario": r["scenario"]}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seeds", type=int, default=20)
    a = p.parse_args()
    seeds = list(range(1, a.seeds + 1))
    if set(seeds) & set(TUNING_SEEDS):
        raise SystemExit("The reported seeds must not overlap the tuning seeds 101 to 110")
    layout = layouts.load()
    started = time.perf_counter()
    base = Scenario()
    main_run = compare(layout, base, ALL, seeds)
    again = compare(layout, base, ALL, seeds)
    reproducible = main_run == again
    versus = compare(layout, base, ["NEAREST", "OPTIMISED"], seeds)
    busy = compare(layout, Scenario(tasks_per_hour=48), ["NEAREST", "OPTIMISED"], seeds)
    fleets = {n: compare(layout, Scenario(vehicles=n), ALL, seeds) for n in (2, 3, 4, 5)}
    loads = {r: compare(layout, Scenario(tasks_per_hour=r), ALL, seeds) for r in (24.0, 36.0, 48.0, 60.0)}
    closed = compare(layout, Scenario(blocked=(("FAB-IN", "CUT"),)), ALL, seeds)
    one_dock = compare(layout, Scenario(docks_per_station=1), ALL, seeds)
    walking = {
        v: compare(layout, Scenario(manual_speed_m_s=v), ["MANUAL", "NEAREST"], seeds)
        for v in (0.6, 0.8, 1.0)
    }
    tuning = {
        rate: {
            w: compare(
                layout, replace(Scenario(tasks_per_hour=rate), age_weight=w), ["OPTIMISED"], TUNING_SEEDS
            )["summary"]["OPTIMISED"]
            for w in WEIGHTS
        }
        for rate in (36.0, 48.0)
    }
    tuning_nearest = {
        rate: compare(layout, Scenario(tasks_per_hour=rate), ["NEAREST"], TUNING_SEEDS)["summary"]["NEAREST"]
        for rate in (36.0, 48.0)
    }
    refused: list[tuple[str, str]] = []
    impossible: list[tuple[str, dict[str, Any]]] = [
        ("Battery of 500 m", {"battery_m": 500.0}),
        ("Aisles FIN-QC and QC-PACK both closed", {"blocked": (("FIN", "QC"), ("QC", "PACK"))}),
        ("An aisle that does not exist", {"blocked": (("WH-RAW", "QC"),)}),
        ("No docks", {"docks_per_station": 0}),
    ]
    for label, change in impossible:
        try:
            simulate(layout, Scenario(**change), "FIFO", 1)
            refused.append((label, "ACCEPTED (unexpected)"))
        except ScenarioError as e:
            refused.append((label, str(e)))
    seconds = time.perf_counter() - started
    every = [
        main_run,
        again,
        versus,
        busy,
        *fleets.values(),
        *loads.values(),
        closed,
        one_dock,
        *walking.values(),
    ]
    checks = {
        "runs": sum(len(r["runs"]) for r in every),
        "conservation": all(r["checks"]["conservation"] for r in every),
        "chronology": all(r["checks"]["chronology"] for r in every),
        "reproducible": reproducible,
        "refused": all(not msg.startswith("ACCEPTED") for _, msg in refused),
    }

    OUT.mkdir(parents=True, exist_ok=True)
    data = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": f"{platform.platform()}, {platform.processor() or platform.machine()}",
        "engine": ENGINE,
        "layout": {"code": layout.code, "version": layout.version},
        "seeds": seeds,
        "tuning_seeds": TUNING_SEEDS,
        "seconds": round(seconds, 2),
        "checks": checks,
        "baseline": main_run,
        "optimised_vs_nearest": {"36": slim(versus), "48": slim(busy)},
        "fleet_sizes": {str(n): slim(r) for n, r in fleets.items()},
        "loads": {str(k): slim(r) for k, r in loads.items()},
        "closed_aisle": slim(closed),
        "one_dock": slim(one_dock),
        "walking_speed": {str(v): slim(r) for v, r in walking.items()},
        "tuning": {str(r): {str(w): s for w, s in by.items()} for r, by in tuning.items()},
        "refused": refused,
    }
    (OUT / "dispatch.json").write_text(json.dumps(data, indent=2, default=str))

    s = main_run["summary"]
    sc = main_run["scenario"]
    md = [
        "# FactoryTrack dispatch comparison (simulation)",
        "",
        f"Run {data['run_at']} on {data['machine']}. Engine `{ENGINE}`, layout `{layout.code}` v{layout.version}, "
        f"seeds 1 to {len(seeds)} (the optimiser's one setting was chosen on seeds 101 to 110). "
        f"{checks['runs']} simulated shifts in {seconds:.1f} s.",
        "",
        "**This is a simulation of a made-up floor.** The layout, demand, speeds, handling times and battery "
        "figures are assumptions written for the demo, not measurements. The results compare rules under "
        "those assumptions; they do not predict what a real fleet or a real team would do. No vehicle is "
        "controlled by this software, and the simulation says nothing about physical safety, which needs a "
        "site-specific assessment by qualified people.",
        "",
        "## Policies",
        "",
        *[f"- **{k}**: {v}" for k, v in POLICY_NAMES.items()],
        "",
        "## Base scenario",
        "",
        f"{sc['vehicles']} vehicles (or {sc['vehicles']} people for MANUAL); {sc['tasks_per_hour']:g} transport "
        f"requests per hour on average (Poisson arrivals on {len(layout.lanes)} weighted lanes), each due "
        f"{sc['due_minutes']:g} minutes after it is raised; an {sc['hours']:g}-hour shift with the first "
        f"{sc['warmup_hours'] * 60:g} minutes discarded; vehicles at {sc['speed_m_s']:g} m/s and people at "
        f"{sc['manual_speed_m_s']:g} m/s along the shortest aisle path; {sc['docks_per_station']} docks per "
        f"station; {sc['pick_seconds'][0]:g} to {sc['pick_seconds'][1]:g} s to pick up and the same to drop off; "
        f"{sc['battery_m']:g} m per charge, charging below {sc['recharge_below']:.0%}, "
        f"{sc['charge_minutes']:g} minutes from empty to full. A request waiting more than "
        f"{sc['starve_minutes']:g} minutes for pickup counts as starved.",
        "",
        "Mean across seeds, with the 95% interval in brackets.",
        "",
        "| Measure | " + " | ".join(ALL) + " |",
        "|---|" + "---|" * len(ALL),
    ]
    for label, key, scale, digits, _ in ROWS:
        md.append(f"| {label} | " + " | ".join(fmt(s[pol][key], scale, digits) for pol in ALL) + " |")
    md += [
        "",
        "Each vehicle rule against MANUAL, seed by seed (rule minus MANUAL):",
        "",
        "| Measure | " + " | ".join(f"{pol} minus MANUAL" for pol in ALL[1:]) + " |",
        "|---|" + "---|" * (len(ALL) - 1),
    ]
    for label, key, scale, digits, _ in ROWS:
        cells = " | ".join(fmt(main_run["paired"][pol][key], scale, digits) for pol in ALL[1:])
        md.append(f"| {label} | {cells} |")
    manual_wait = {pol: judge(main_run["paired"][pol]["wait_mean_s"], -1) for pol in ALL[1:]}
    md += [
        "",
        "Mean wait for pickup against people with trolleys: "
        + "; ".join(f"{pol} {verdict}" for pol, verdict in manual_wait.items())
        + ". MANUAL never stops to charge, and breaks, fatigue and shift changes are not modelled, which "
        "flatters it.",
        "",
        "## Does the optimiser improve on NEAREST?",
        "",
        "OPTIMISED minus NEAREST on the same seeds. *better* or *worse* means the 95% interval of the paired "
        "difference excludes zero.",
        "",
    ]
    for title, run in (("36 requests per hour (base)", versus), ("48 requests per hour (busy)", busy)):
        rows, tally = head_to_head(run, "OPTIMISED")
        md += [
            f"### {title}",
            "",
            "| Measure | OPTIMISED minus NEAREST | For OPTIMISED |",
            "|---|---|---|",
            *rows,
            "",
        ]
        if tally["better"]:
            md.append(f"Better: {', '.join(tally['better'])}.")
        else:
            md.append("**The optimiser does not improve on NEAREST on any measure here.**")
        worse = ", ".join(tally["worse"]) or "none"
        same = ", ".join(tally["no clear difference"]) or "none"
        md += [f"Worse: {worse}. No clear difference: {same}.", ""]
    md += [
        "At most decisions only one vehicle is free, so matching all idle vehicles at once rarely changes the "
        "choice; what changes it is the credit for waiting, which trades mean wait for shorter worst cases. "
        "It is a one-step assignment: it does not plan ahead for vehicles about to become free.",
        "",
        "## How the credit for waiting was chosen (seeds 101 to 110)",
        "",
        "| Requests per hour | Credit (s of driving per s waited) | Mean wait (min) | Longest wait (min) "
        "| Starved | On time (%) |",
        "|---|---|---|---|---|---|",
    ]
    for rate, by in tuning.items():
        n = tuning_nearest[rate]
        md.append(
            f"| {rate:g} | NEAREST, for reference | {fmt(n['wait_mean_s'], 1 / 60, 2)} | "
            f"{fmt(n['wait_max_s'], 1 / 60)} | {fmt(n['starved'])} | {fmt(n['on_time_share'], 100)} |"
        )
        for w, x in by.items():
            md.append(
                f"| {rate:g} | {w:g} | {fmt(x['wait_mean_s'], 1 / 60, 2)} | {fmt(x['wait_max_s'], 1 / 60)} | "
                f"{fmt(x['starved'])} | {fmt(x['on_time_share'], 100)} |"
            )
    md += [
        "",
        f"The engine's default is {base.age_weight:g}, chosen by reading this table (not by a formal search): "
        "at 36 requests per hour on these seeds it kept the mean wait close to NEAREST's while cutting the "
        "longest waits and starved requests. At 48 it already costs mean wait (see the busy comparison above), "
        "and larger credits cost more. A busier floor would need its own setting, or a rule that plans ahead.",
        "",
        "## Fleet size (36 requests per hour)",
        "",
        "| Vehicles | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | On time (%) "
        "| Time on jobs (%) | Waiting at end |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for n, r in fleets.items():
        for pol in ALL:
            x = r["summary"][pol]
            md.append(
                f"| {n} | {pol} | {fmt(x['throughput_per_hour'])} | {fmt(x['wait_mean_s'], 1 / 60, 2)} | "
                f"{fmt(x['wait_max_s'], 1 / 60)} | {fmt(x['on_time_share'], 100)} | "
                f"{fmt(x['utilization'], 100)} | {fmt(x['queued_at_end'])} |"
            )
    md += [
        "",
        "## Demand (3 vehicles)",
        "",
        "| Requests per hour | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Starved "
        "| Waiting at end |",
        "|---|---|---|---|---|---|---|",
    ]
    for k, r in loads.items():
        for pol in ALL:
            x = r["summary"][pol]
            md.append(
                f"| {k:g} | {pol} | {fmt(x['throughput_per_hour'])} | {fmt(x['wait_mean_s'], 1 / 60, 2)} | "
                f"{fmt(x['wait_max_s'], 1 / 60)} | {fmt(x['starved'])} | {fmt(x['queued_at_end'])} |"
            )
    md += [
        "",
        "Where completions fall short of arrivals the queue grows through the shift, so those rows show "
        "saturation rather than a steady state and depend on the shift length.",
        "",
    ]
    for title, run, cols in (
        (
            "Aisle between fabric inspection and cutting closed",
            closed,
            ("throughput_per_hour", "wait_mean_s", "empty_share"),
        ),
        ("One dock per station", one_dock, ("throughput_per_hour", "wait_mean_s", "dock_wait_mean_s")),
    ):
        md += [
            f"## {title} (base scenario otherwise)",
            "",
            "| Policy | " + " | ".join(HEADS[c][0] for c in cols) + " |",
            "|---|" + "---|" * len(cols),
            *[
                f"| {pol} | "
                + " | ".join(fmt(run["summary"][pol][c], HEADS[c][1], HEADS[c][2]) for c in cols)
                + " |"
                for pol in ALL
            ],
            "",
        ]
    md += [
        "## Walking speed for MANUAL (base scenario otherwise)",
        "",
        "| Walking speed (m/s) | MANUAL mean wait (min) | NEAREST mean wait (min) | NEAREST minus MANUAL |",
        "|---|---|---|---|",
        *[
            f"| {v:g} | {fmt(r['summary']['MANUAL']['wait_mean_s'], 1 / 60, 2)} | "
            f"{fmt(r['summary']['NEAREST']['wait_mean_s'], 1 / 60, 2)} | "
            f"{fmt(r['paired']['NEAREST']['wait_mean_s'], 1 / 60, 2)} |"
            for v, r in walking.items()
        ],
        "",
        "How much the vehicles gain over people depends heavily on this assumption; it would have to be measured "
        "on a real floor before a comparison is used for a decision.",
        "",
        "## Scenarios the engine refuses",
        "",
        "| Scenario | Answer |",
        "|---|---|",
        *[f"| {label} | {msg} |" for label, msg in refused],
        "",
        "## Checks",
        "",
        f"- Every request accounted for (created = completed + under way + waiting) in all {checks['runs']} runs: "
        f"{'yes' if checks['conservation'] else 'NO'}.",
        "- Every request passed through its states in order, never back in time: "
        f"{'yes' if checks['chronology'] else 'NO'}.",
        f"- The base comparison run twice gave identical results: {'yes' if reproducible else 'NO'}.",
        f"- Impossible scenarios refused: {'yes' if checks['refused'] else 'NO'}.",
        "- Cases with a known answer (one vehicle and one request; manual handling; nearest against longest-idle; "
        "the optimiser's matching; a shared dock; lateness and starvation; charging time; replay along the "
        "aisles) are in `apps/factorytrack/tests/test_sim.py`.",
        "",
        "Intervals are symmetric t intervals; a lower bound below zero for a count or a share only means zero "
        "cannot be ruled out.",
        "",
        "## Not modelled",
        "",
        "Vehicles blocking each other in aisles, station buffers filling up, breakdowns, shifts and breaks, loads "
        "that need more than one trip, physical safety, and any data from a real floor. Results depend on the "
        "made-up layout and demand; with other assumptions the size of a difference, and possibly its "
        "direction, may change.",
        "",
    ]
    (OUT / "dispatch.md").write_text("\n".join(md))
    print(f"Wrote {OUT / 'dispatch.md'} ({checks['runs']} runs in {seconds:.1f} s)")
    print(json.dumps(checks))


if __name__ == "__main__":
    main()
