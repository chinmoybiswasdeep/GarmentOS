"""System measurements of the three services on this machine: start-up, API latency (cold and warm), latency
under concurrent clients, event delivery lag, backlog drain, memory and storage.

    make evaluate-systems         # or: python scripts/dev.py evaluate-systems

`scripts/dev.py evaluate-systems` creates fresh databases `<app>_perf` with the medium synthetic dataset and
starts TextileFlow, VisionQC and FactoryTrack on ports 8013, 8023 and 8033, one uvicorn worker each, as in
the demo. The demo databases are not touched. Results go to evaluations/systems/systems.json and .md.

Every request is a real HTTP call to a running service with a signed-in user. Times come from the client
(`time.perf_counter`) except event lag, which is read from the producer's outbox and the consumer's inbox
(database clocks, one server). Nothing here writes to a database except through the services' APIs.
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any

import httpx
import psutil
import psycopg

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/systems"
APPS = ("textileflow", "visionqc", "factorytrack")
HEADERS = {"X-Requested-With": "textileflow"}

WARMUP = 20
SAMPLES = 200
HEAVY_SAMPLES = 30
LOAD_SECONDS = 10.0
LOAD_LEVELS = (1, 4, 16, 32)
LOAD_REPEATS = 3
LAG_ORDERS = 50
BACKLOG_ORDERS = 300
STARTS = 3


def pct(values: list[float], p: float) -> float:
    """Nearest-rank percentile; with fewer than 100 samples p99 is the maximum, and is reported as such."""
    if not values:
        return float("nan")
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round(p / 100 * len(s) + 0.5)) - 1))
    return s[k]


def summary(ms: list[float], errors: int = 0) -> dict[str, Any]:
    return {
        "n": len(ms),
        "errors": errors,
        "p50_ms": round(pct(ms, 50), 2),
        "p95_ms": round(pct(ms, 95), 2),
        "p99_ms": round(pct(ms, 99), 2),
        "max_ms": round(max(ms), 2) if ms else None,
        "mean_ms": round(statistics.fmean(ms), 2) if ms else None,
    }


class Stack:
    def __init__(self, commands: dict[str, list[str]], ports: dict[str, int], log: IO[str]) -> None:
        self.commands, self.ports, self.log = commands, ports, log
        self.children: dict[str, subprocess.Popen] = {}
        self.relay: subprocess.Popen | None = None

    def url(self, app: str) -> str:
        return f"http://127.0.0.1:{self.ports[app]}"

    def start(self, app: str) -> float:
        t0 = time.perf_counter()
        self.children[app] = subprocess.Popen(self.commands[app], stderr=self.log)  # noqa: S603
        for _ in range(600):
            try:
                if httpx.get(f"{self.url(app)}/ready", timeout=2).status_code == 200:
                    return time.perf_counter() - t0
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"{app} did not answer /ready within 30 s")

    def stop(self, app: str) -> None:
        child = self.children.pop(app)
        child.terminate()
        child.wait(timeout=20)

    def start_relay(self) -> None:
        self.relay = subprocess.Popen(  # noqa: S603  the same command and interval as `make start`
            [sys.executable, "scripts/relay.py"], cwd=ROOT, stderr=self.log
        )

    def stop_relay(self) -> None:
        if self.relay:
            self.relay.terminate()
            self.relay.wait(timeout=20)
            self.relay = None

    def stop_all(self) -> None:
        self.stop_relay()
        for app in list(self.children):
            self.stop(app)


def sign_in(stack: Stack, role: str) -> str:
    r = httpx.post(
        f"{stack.url('textileflow')}/api/v1/session",
        data={"email": f"{role}@demo.example", "password": os.environ["DEMO_PASSWORD"]},
        headers=HEADERS,
    )
    r.raise_for_status()
    return f"textileflow_session={r.cookies['textileflow_session']}"


def timed(client: httpx.Client, method: str, url: str, cookie: str, **kw: Any) -> tuple[float, int]:
    t0 = time.perf_counter()
    r = client.request(method, url, headers=HEADERS | {"Cookie": cookie}, **kw)
    return (time.perf_counter() - t0) * 1000, r.status_code


def database(name: str) -> psycopg.Connection:
    url = os.environ["GARMENTOS_ADMIN_DATABASE_URL"].rsplit("/", 1)[0] + f"/{name}"
    return psycopg.connect(url, autocommit=True)


# --- measurements --------------------------------------------------------------------------------------------


def startup(stack: Stack) -> dict[str, Any]:
    """Seconds from launching the process to /ready answering 200 (database reachable), STARTS times each."""
    out: dict[str, Any] = {}
    for app in APPS:
        times = []
        for _ in range(STARTS):
            times.append(stack.start(app))
            stack.stop(app)
        out[app] = {
            "n": STARTS,
            "seconds": [round(t, 2) for t in times],
            "median_s": round(statistics.median(times), 2),
        }
    return out


def endpoints(stack: Stack, ids: dict[str, Any]) -> list[tuple[str, str, str, int]]:
    """(label, app, path, samples). The heavy ones call the other two services on each request."""
    return [
        (
            "TextileFlow session (identity check the other services call)",
            "textileflow",
            "/api/v1/session",
            SAMPLES,
        ),
        ("TextileFlow orders, first page of 50", "textileflow", "/api/v1/orders?size=50", SAMPLES),
        ("TextileFlow one order", "textileflow", f"/api/v1/orders/{ids['order_id']}", SAMPLES),
        ("TextileFlow materials", "textileflow", "/api/v1/materials", SAMPLES),
        ("TextileFlow dashboard", "textileflow", "/api/v1/dashboard", SAMPLES),
        ("VisionQC inspections", "visionqc", "/api/v1/inspections", SAMPLES),
        ("VisionQC figures", "visionqc", "/api/v1/kpis", SAMPLES),
        ("FactoryTrack batches", "factorytrack", "/api/v1/batches", SAMPLES),
        ("FactoryTrack floor", "factorytrack", "/api/v1/floor", SAMPLES),
        ("Control Tower alerts (reads all three)", "textileflow", "/api/v1/control/alerts", HEAVY_SAMPLES),
        ("Control Tower health (reads all three)", "textileflow", "/api/v1/control/health", HEAVY_SAMPLES),
        (
            "Reconciliation (reads all three)",
            "textileflow",
            "/api/v1/integration/reconciliation",
            HEAVY_SAMPLES,
        ),
    ]


def latency(stack: Stack, cookie: str, ids: dict[str, Any]) -> list[dict[str, Any]]:
    """Per endpoint: the first request after start (cold), then WARMUP unmeasured, then sequential samples."""
    rows = []
    with httpx.Client(timeout=60) as client:
        for label, app, path, n in endpoints(stack, ids):
            url = stack.url(app) + path
            cold, status = timed(client, "GET", url, cookie)
            if status != 200:
                raise RuntimeError(f"{label}: HTTP {status}")
            for _ in range(min(WARMUP, n)):
                timed(client, "GET", url, cookie)
            ms, errors = [], 0
            for _ in range(n):
                t, status = timed(client, "GET", url, cookie)
                ms.append(t)
                errors += status != 200
            rows.append({"endpoint": label, "path": path, "cold_ms": round(cold, 2)} | summary(ms, errors))
    return rows


FABRIC = ROOT / "datasets/synthetic/fabric/images/test"


def inspections(stack: Stack, cookie: str) -> dict[str, Any]:
    """Every test image of the synthetic fabric set submitted to VisionQC through its API, one at a time, by a
    quality inspector: upload, image check, PatchCore score, heat map, storage and the database row."""
    ms, errors, cold = [], 0, float("nan")
    images = sorted(FABRIC.glob("*.png"))
    with httpx.Client(timeout=60) as client:
        for i, path in enumerate(images):
            t0 = time.perf_counter()
            r = client.post(
                f"{stack.url('visionqc')}/api/v1/inspections",
                headers=HEADERS | {"Cookie": cookie},
                data={"station": "FAB-IN-1", "idempotency_key": f"perf-{uuid.uuid4().hex}"},
                files={"image": (path.name, path.read_bytes(), "image/png")},
            )
            t = (time.perf_counter() - t0) * 1000
            if r.status_code != 201:
                errors += 1
            elif i:
                ms.append(t)
            else:
                cold = t
    return {"cold_ms": round(cold, 2), "images": len(images)} | summary(ms, errors)


def order_body(ids: dict[str, Any], ref: str) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    return {
        "buyer_id": ids["buyer_id"],
        "buyer_po_ref": ref,
        "currency": "USD",
        "order_date": today.isoformat(),
        "delivery_date": (today + timedelta(days=60)).isoformat(),
        "lines": [{"sku_id": ids["sku_id"], "quantity": "120", "unit_price": "4.50"}],
    }


def create_orders(
    stack: Stack, cookie: str, ids: dict[str, Any], n: int, tag: str, pause: float = 0.0
) -> tuple[list[float], int, list[str]]:
    """Create n orders through the API, one at a time. Returns client times, failures and the order numbers."""
    ms, errors, numbers = [], 0, []
    with httpx.Client(timeout=60) as client:
        for i in range(n):
            t0 = time.perf_counter()
            r = client.post(
                f"{stack.url('textileflow')}/api/v1/orders",
                headers=HEADERS | {"Cookie": cookie},
                json=order_body(ids, f"PERF-{tag}-{i:04d}"),
            )
            ms.append((time.perf_counter() - t0) * 1000)
            if r.status_code == 201:
                numbers.append(r.json()["order_no"])
            else:
                errors += 1
            if pause:
                time.sleep(pause)
    return ms, errors, numbers


MIX = [
    ("textileflow", "/api/v1/orders?size=50"),
    ("textileflow", "/api/v1/materials"),
    ("visionqc", "/api/v1/inspections"),
    ("factorytrack", "/api/v1/batches"),
]


def load_worker(
    stack: Stack, cookie: str, k: int, stop_at: float, lock: threading.Lock, results: list[tuple[float, int]]
) -> None:
    mine = []
    with httpx.Client(timeout=60) as client:
        i = k
        while time.perf_counter() < stop_at:
            app, path = MIX[i % len(MIX)]
            try:
                mine.append(timed(client, "GET", stack.url(app) + path, cookie))
            except httpx.HTTPError:
                mine.append((float("nan"), 0))
            i += 1
    with lock:
        results.extend(mine)


def load_level(
    stack: Stack, cookie: str, clients: int
) -> tuple[list[tuple[float, int]], float, dict[str, float]]:
    results: list[tuple[float, int]] = []
    lock = threading.Lock()
    procs = {app: psutil.Process(stack.children[app].pid) for app in APPS} | {"client": psutil.Process()}
    before = {name: p.cpu_times() for name, p in procs.items()}
    t0 = time.perf_counter()
    stop_at = t0 + LOAD_SECONDS
    threads = [
        threading.Thread(target=load_worker, args=(stack, cookie, k, stop_at, lock, results))
        for k in range(clients)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - t0
    cpu = {}
    for name, p in procs.items():
        after = p.cpu_times()
        busy = (after.user - before[name].user) + (after.system - before[name].system)
        cpu[name] = round(100 * busy / elapsed, 1)
    return results, elapsed, cpu


def load(stack: Stack, cookie: str) -> list[dict[str, Any]]:
    """Closed loop: `clients` threads each send the next request as soon as the last answered, cycling through
    MIX, for LOAD_SECONDS; LOAD_REPEATS times per level. One shared session, so the sign-in throttle is not
    exercised. Percentiles pool the repeats; throughput is given per repeat."""
    rows = []
    for clients in LOAD_LEVELS:
        pooled: list[tuple[float, int]] = []
        rates, cpus = [], []
        for _ in range(LOAD_REPEATS):
            results, elapsed, cpu = load_level(stack, cookie, clients)
            pooled += results
            rates.append(round(len(results) / elapsed, 1))
            cpus.append(cpu)
        ok = [ms for ms, status in pooled if status == 200]
        rows.append(
            {
                "clients": clients,
                "repeats": LOAD_REPEATS,
                "seconds_each": LOAD_SECONDS,
                "requests": len(pooled),
                "throughput_rps_each": rates,
                "throughput_rps_median": statistics.median(rates),
                "error_rate": round(1 - len(ok) / len(pooled), 4) if pooled else None,
                "cpu_percent_of_one_core_median": {
                    name: statistics.median(c[name] for c in cpus) for name in cpus[0]
                },
            }
            | summary(ok, len(pooled) - len(ok))
        )
    return rows


def event_times(numbers: list[str]) -> list[dict[str, Any]]:
    """For TextileFlow's order.created events of these orders: when the outbox row was written (the order's
    transaction), when the relay marked it sent, and when FactoryTrack's inbox recorded it."""
    with database("textileflow_perf") as tf:
        rows = tf.execute(
            "SELECT event_id, created_at, published_at FROM outbox_event "
            "WHERE event_type='order.created' AND envelope->'payload'->>'order_no' = ANY(%s)",
            (numbers,),
        ).fetchall()
    ids = [r[0] for r in rows]
    with database("factorytrack_perf") as ft:
        got = {
            e: (at, rep)
            for e, at, rep in ft.execute(
                "SELECT event_id, received_at, repeats FROM inbox_event WHERE event_id = ANY(%s)", (ids,)
            ).fetchall()
        }
    return [
        {
            "created": c,
            "published": p,
            "received": got.get(e, (None, 0))[0],
            "repeats": got.get(e, (None, 0))[1],
        }
        for e, c, p in rows
    ]


def wait_delivered(numbers: list[str], seconds: float) -> list[dict[str, Any]]:
    end = time.perf_counter() + seconds
    while True:
        rows = event_times(numbers)
        if len(rows) == len(numbers) and all(r["received"] for r in rows):
            return rows
        if time.perf_counter() > end:
            done = sum(1 for r in rows if r["received"])
            raise RuntimeError(f"{done} of {len(numbers)} events delivered after {seconds:.0f} s")
        time.sleep(0.2)


def known_orders(numbers: list[str]) -> int:
    with database("factorytrack_perf") as ft:
        return ft.execute("SELECT count(*) FROM known_order WHERE order_no = ANY(%s)", (numbers,)).fetchone()[
            0
        ]  # type: ignore[index]


def lag(stack: Stack, cookie: str, ids: dict[str, Any]) -> dict[str, Any]:
    """Relay running (its default 1 s interval, as `make start` runs it): orders created one at a time, about
    five a second."""
    stack.start_relay()
    time.sleep(5)  # past the relay's own start-up, so the lag is that of a running relay
    try:
        _, errors, numbers = create_orders(stack, cookie, ids, LAG_ORDERS, "LAG", pause=0.2)
        rows = wait_delivered(numbers, 60)
    finally:
        stack.stop_relay()
    to_sent = [(r["published"] - r["created"]).total_seconds() * 1000 for r in rows]
    to_received = [(r["received"] - r["created"]).total_seconds() * 1000 for r in rows]
    return {
        "events": len(rows),
        "create_errors": errors,
        "commit_to_marked_sent": summary(to_sent),
        "commit_to_consumer_inbox": summary(to_received),
        "repeats_recorded": sum(r["repeats"] for r in rows),
        "orders_known_to_factorytrack": known_orders(numbers),
    }


def backlog(stack: Stack, cookie: str, ids: dict[str, Any]) -> dict[str, Any]:
    """Relay stopped while BACKLOG_ORDERS orders are created, then started: time until every event is in
    FactoryTrack's inbox, and whether any order was applied twice."""
    ms, errors, numbers = create_orders(stack, cookie, ids, BACKLOG_ORDERS, "BACKLOG")
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    stack.start_relay()
    try:
        rows = wait_delivered(numbers, 300)
        drained = time.perf_counter() - t0
    finally:
        stack.stop_relay()
    last = max(r["received"] for r in rows)
    db_seconds = (last - started).total_seconds()
    return {
        "events": len(rows),
        "drain_seconds_from_relay_launch": round(drained, 2),
        "drain_seconds_db_clock": round(db_seconds, 2),
        "events_per_second": round(len(rows) / max(db_seconds, 1e-9), 1),
        "repeats_recorded": sum(r["repeats"] for r in rows),
        "orders_known_to_factorytrack": known_orders(numbers),
        "order_create_while_relay_stopped": summary(ms, errors),
    }


def resources(stack: Stack) -> dict[str, Any]:
    procs = {app: psutil.Process(stack.children[app].pid) for app in APPS}
    with database("postgres") as admin:
        sizes = {
            app: admin.execute("SELECT pg_database_size(%s)", (f"{app}_perf",)).fetchone()[0]  # type: ignore[index]
            for app in APPS
        }
    return {
        "rss_mb": {app: round(p.memory_info().rss / 2**20, 1) for app, p in procs.items()},
        "database_mb": {app: round(b / 2**20, 1) for app, b in sizes.items()},
    }


def environment() -> dict[str, Any]:
    with database("postgres") as admin:
        pg = admin.execute("SHOW server_version").fetchone()[0]  # type: ignore[index]
    return {
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "python": platform.python_version(),
        "postgres": pg,
        "workers": "one uvicorn process per service, no access log",
        "client": "httpx from the same machine; loopback network",
        "dataset": "medium synthetic dataset (garmentos_demo_data), fresh databases <app>_perf",
    }


def counts() -> dict[str, int]:
    with database("textileflow_perf") as tf:
        orders = tf.execute("SELECT count(*) FROM sales_order").fetchone()[0]  # type: ignore[index]
        materials = tf.execute("SELECT count(*) FROM material").fetchone()[0]  # type: ignore[index]
    with database("visionqc_perf") as v:
        inspections = v.execute("SELECT count(*) FROM inspection").fetchone()[0]  # type: ignore[index]
    with database("factorytrack_perf") as f:
        batches = f.execute("SELECT count(*) FROM batch").fetchone()[0]  # type: ignore[index]
    return {"orders": orders, "materials": materials, "inspections": inspections, "batches": batches}


def reference_ids(stack: Stack, cookie: str) -> dict[str, Any]:
    h = HEADERS | {"Cookie": cookie}
    tf = stack.url("textileflow")
    buyer = httpx.get(f"{tf}/api/v1/buyers?size=1", headers=h).json()["items"][0]
    product = httpx.get(f"{tf}/api/v1/products?size=1", headers=h).json()["items"][0]
    sku = httpx.get(f"{tf}/api/v1/products/{product['id']}", headers=h).json()["skus"][0]
    order = httpx.get(f"{tf}/api/v1/orders?size=1", headers=h).json()["items"][0]
    return {"buyer_id": buyer["id"], "sku_id": sku["id"], "order_id": order["id"]}


def table(rows: list[list[Any]], head: list[str]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(x) for x in r) + " |" for r in rows]
    return out


def p99(row: dict[str, Any]) -> str:
    return f"{row['p99_ms']}" + (" (max)" if row["n"] < 100 else "")


def write(result: dict[str, Any]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "systems.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    env, c = result["environment"], result["counts"]
    lines = [
        "# System measurements",
        "",
        f"Generated by `scripts/evaluation/evaluate_systems.py` (`make evaluate-systems`) on {env['when']}.",
        f"{env['platform']}, {env['cpu_count']} cores, {env['memory_gb']} GB; Python {env['python']}; "
        f"PostgreSQL {env['postgres']}. {env['workers']}; {env['client']}.",
        f"Data: {env['dataset']}: {c['orders']} orders, {c['materials']} materials, {c['inspections']} inspections, "
        f"{c['batches']} batches at the start; the medium dataset has no inspections, so the {result['inspections']['images']}"
        " inspections below were made first.",
        "",
        "One person's laptop, one run, services and client on the same machine: these numbers describe this setup,",
        "not a server. Percentiles are nearest-rank; where fewer than 100 samples were taken, p99 is the maximum.",
        "",
        "## Start-up",
        "",
        "Seconds from launching a service to its readiness check answering 200 (it checks its database).",
        "",
    ]
    lines += table(
        [[a, s["n"], s["median_s"], ", ".join(map(str, s["seconds"]))] for a, s in result["startup"].items()],
        ["Service", "Starts", "Median s", "Each"],
    )
    lines += [
        "",
        "## One request at a time",
        "",
        f"After the first request (cold, shown separately) and {WARMUP} unmeasured requests, each endpoint was",
        "called in sequence by one signed-in factory owner. Times include the network round trip on loopback and,",
        "for VisionQC and FactoryTrack, the identity check they make to TextileFlow (cached 30 s).",
        "",
    ]
    lines += table(
        [
            [r["endpoint"], r["n"], r["errors"], r["cold_ms"], r["p50_ms"], r["p95_ms"], p99(r)]
            for r in result["latency"]
        ],
        ["Endpoint", "n", "Errors", "Cold ms", "p50 ms", "p95 ms", "p99 ms"],
    )
    ins = result["inspections"]
    w = result["order_create"]
    lines += [
        "",
        f"Creating an order (POST, one line, writes the order, its audit row and an outbox event): n {w['n']}, "
        f"errors {w['errors']}, p50 {w['p50_ms']} ms, p95 {w['p95_ms']} ms, p99 {p99(w)} ms.",
        "",
        "Inspecting one image through VisionQC's API (upload, image check, PatchCore score, heat map, files and",
        f"database row) for each of the {ins['images']} synthetic test images, before the reads above: first {ins['cold_ms']} ms",
        f"(model loading), then n {ins['n']}, errors {ins['errors']}, p50 {ins['p50_ms']} ms, p95 {ins['p95_ms']} ms, "
        f"p99 {p99(ins)} ms.",
        "",
        "## Concurrent clients",
        "",
        f"Closed loop for {LOAD_SECONDS:.0f} s, {LOAD_REPEATS} times at each level: every client sends its next request as soon as the last",
        "one answers, cycling through TextileFlow orders, TextileFlow materials, VisionQC inspections and",
        "FactoryTrack batches. Percentiles pool the repeats. CPU is the median share of one core each process used; the client is one",
        "Python process with a thread per client, so where its CPU nears 100% the client, not the services, may be",
        "what limits the rate.",
        "",
    ]
    lines += table(
        [
            [
                r["clients"],
                r["requests"],
                f"{r['throughput_rps_median']} ({min(r['throughput_rps_each'])} to {max(r['throughput_rps_each'])})",
                f"{100 * r['error_rate']:.2f}%",
                r["p50_ms"],
                r["p95_ms"],
                p99(r),
                ", ".join(f"{a} {v}%" for a, v in r["cpu_percent_of_one_core_median"].items()),
            ]
            for r in result["load"]
        ],
        ["Clients", "Requests", "Per second, median (range)", "Errors", "p50 ms", "p95 ms", "p99 ms", "CPU"],
    )
    lag, back = result["lag"], result["backlog"]
    a, b = lag["commit_to_marked_sent"], lag["commit_to_consumer_inbox"]
    lines += [
        "",
        "## Event delivery",
        "",
        f"With the relay running as `make start` runs it (one pass a second), {lag['events']} orders were created about",
        "five a second. Lag is measured on the database clock from the order's commit (the outbox row) to the relay",
        "marking the event sent, and to FactoryTrack's inbox recording it.",
        "",
    ]
    lines += table(
        [
            ["Commit to marked sent", a["n"], a["p50_ms"], a["p95_ms"], a["max_ms"]],
            ["Commit to FactoryTrack's inbox", b["n"], b["p50_ms"], b["p95_ms"], b["max_ms"]],
        ],
        ["Lag", "Events", "p50 ms", "p95 ms", "Max ms"],
    )
    lines += [
        "",
        f"Repeats recorded by FactoryTrack: {lag['repeats_recorded']}; orders FactoryTrack knows: "
        f"{lag['orders_known_to_factorytrack']} of {lag['events']}.",
        "",
        f"**Backlog.** With the relay stopped, {back['events']} orders were created; the relay was then started. Every",
        f"event was in FactoryTrack's inbox {back['drain_seconds_db_clock']} s later ({back['events_per_second']} events",
        f"a second, including the relay's start-up; {back['drain_seconds_from_relay_launch']} s by the client's clock).",
        f"Repeats recorded: {back['repeats_recorded']}; orders FactoryTrack knows: {back['orders_known_to_factorytrack']}",
        f"of {back['events']}.",
        "The relay takes at most 100 events per application per pass and passes once a second, so about 100 events a",
        "second is its own ceiling here; the consumer's capacity was not reached.",
        "",
        "## Memory and storage",
        "",
    ]
    res = result["resources"]
    lines += table(
        [[a, res["rss_mb"][a], res["database_mb"][a]] for a in APPS],
        ["Service", "Resident memory after the run, MB", "Database size, MB"],
    )
    lines += [
        "",
        "## Not measured",
        "",
        "- Several worker processes, another machine, a real network, TLS, or more than 32 clients.",
        "- The MQTT path: readers here are not part of the run (see the WP9 MQTT run in the validation report).",
        "- Model inference: VisionQC's inspection time is in [the vision evaluation](../visionqc/vision.md); answer",
        "  and agent times with the local model are in the TextileFlow AI evaluations.",
        "- Recovery after a crash is tested for correctness in journey E, not timed here.",
        "- Disk I/O and cold operating-system caches: the database was warm from seeding.",
    ]
    (OUT / "systems.md").write_text("\n".join(lines) + "\n")


def run(commands: dict[str, list[str]], ports: dict[str, int], log: IO[str]) -> int:
    stack = Stack(commands, ports, log)
    result: dict[str, Any] = {"environment": environment(), "counts": counts()}
    try:
        print("start-up ...", flush=True)
        result["startup"] = startup(stack)
        for app in APPS:
            stack.start(app)
        owner = sign_in(stack, "factory.owner")
        merch = sign_in(stack, "merchandiser")
        ids = reference_ids(stack, owner)
        print("inspections ...", flush=True)
        result["inspections"] = inspections(stack, sign_in(stack, "quality.inspector"))
        result["counts_after_inspections"] = counts()
        print("latency ...", flush=True)
        result["latency"] = latency(stack, owner, ids)
        ms, errors, _ = create_orders(stack, merch, ids, SAMPLES, "WRITE")
        result["order_create"] = summary(ms, errors)
        print("load ...", flush=True)
        result["load"] = load(stack, owner)
        print("event lag ...", flush=True)
        result["lag"] = lag(stack, merch, ids)
        print("backlog ...", flush=True)
        result["backlog"] = backlog(stack, merch, ids)
        result["resources"] = resources(stack)
    finally:
        stack.stop_all()
    write(result)
    print(f"Wrote {(OUT / 'systems.md').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit("Run it with `make evaluate-systems` or `python scripts/dev.py evaluate-systems`.")
