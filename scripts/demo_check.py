"""Walk the minimum MVP path of the specification (section 13) against the running demo, and say what happened.

    make start                      # API, VisionQC, FactoryTrack, web and the event relay
    make demo-check                 # or: python scripts/demo_check.py

Each step uses the applications' own HTTP APIs, as the web app does, signed in as the demo role that would do
it. Nothing is written to a database directly. Each step prints PASS, FAIL or SKIP with what it saw; the exit
status is 1 if any step failed. The AI step is SKIPPED, not passed, unless the API runs in FULL_AI mode with
`make llm` serving the local model.

It creates records on the demo database each time it runs: one purchase order document and its order, one
batch, one inspection with its review and one simulation run. They are ordinary records, audited like any.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
FABRIC = ROOT / "datasets/synthetic/fabric/images/test"  # images only; their labels stay in ground_truth/
results: list[tuple[str, str, str]] = []


class Step(Exception):
    pass


def check(condition: object, message: str) -> None:
    if not condition:
        raise Step(message)


def step(name: str, run: Callable[[], str]) -> Any:
    started = time.monotonic()
    try:
        detail = run()
        outcome = "SKIP" if detail.startswith("SKIP:") else "PASS"
        detail = detail.removeprefix("SKIP:").strip()
    except (Step, httpx.HTTPError, KeyError, IndexError) as e:
        outcome, detail = "FAIL", f"{type(e).__name__}: {e}"
    seconds = time.monotonic() - started
    results.append((outcome, name, detail))
    print(f"{outcome:4}  {name} ({seconds:.1f} s)\n      {detail}", flush=True)


def wait(what: str, probe: Callable[[], Any], seconds: float = 30) -> tuple[Any, float]:
    """Poll until probe() returns something truthy: events arrive a moment after the change behind them."""
    start = time.monotonic()
    while time.monotonic() - start < seconds:
        value = probe()
        if value:
            return value, time.monotonic() - start
        time.sleep(0.5)
    raise Step(f"waited {seconds:.0f} s for {what}; is the relay running? (see .data/logs/relay.log)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--textileflow", default="http://127.0.0.1:8010")
    p.add_argument("--visionqc", default="http://127.0.0.1:8020")
    p.add_argument("--factorytrack", default="http://127.0.0.1:8030")
    a = p.parse_args()
    password = os.environ.get("DEMO_PASSWORD")
    if not password:
        sys.exit(
            "DEMO_PASSWORD is not set. Run through `make demo-check`, or `set -a; . ./.env; set +a` first."
        )
    tf, vqc, ft = (f"{u.rstrip('/')}/api/v1" for u in (a.textileflow, a.visionqc, a.factorytrack))
    people: dict[str, httpx.Client] = {}

    def who(role: str) -> httpx.Client:
        if role not in people:
            c = httpx.Client(headers={"X-Requested-With": "textileflow"}, timeout=120)
            r = c.post(f"{tf}/session", data={"email": f"{role}@demo.example", "password": password})
            check(r.status_code == 200, f"could not sign in as {role}: HTTP {r.status_code}")
            people[role] = c
        return people[role]

    run_id = time.strftime("%H%M%S")
    state: dict[str, Any] = {}

    def services() -> str:
        for name, url in (
            ("TextileFlow", a.textileflow),
            ("VisionQC", a.visionqc),
            ("FactoryTrack", a.factorytrack),
        ):
            try:
                check(
                    httpx.get(f"{url}/ready", timeout=5).status_code == 200, f"{name} is not ready at {url}"
                )
            except httpx.HTTPError as e:
                raise Step(f"{name} does not answer at {url} ({type(e).__name__}); run `make start`") from e
        mode = who("merchandiser").get(f"{tf}/session").json().get("mode")
        state["mode"] = mode
        return f"all three services ready; TextileFlow mode {mode}"

    def purchase_order() -> str:
        merch, owner = who("merchandiser"), who("factory.owner")
        buyer = next(b for b in merch.get(f"{tf}/buyers").json()["items"] if b["currency"] == "EUR")
        product = merch.get(f"{tf}/products/1").json()
        sku = product["skus"][0]
        price = (Decimal(product["list_price_usd"]) / Decimal("1.08")).quantize(Decimal("0.01"))
        text = (
            f"Purchase Order\nPO Number: DEMO-{run_id}\nBuyer: {buyer['name']}\nOrder Date: 2026-12-14\n"
            f"Delivery Date: 2027-03-20\nCurrency: EUR\nLine | SKU | Color | Size | Quantity | Unit Price | Amount\n"
            f"1 | {sku['code']} | {sku['color']} | {sku['size']} | 100 | {price} | {price * 100}\nOrder Total: {price * 100}\n"
        )
        doc = merch.post(f"{tf}/documents", files={"file": (f"demo-{run_id}.txt", text.encode())}).json()
        check(doc.get("doc_type") == "PURCHASE_ORDER", f"read as {doc.get('doc_type')}, not a purchase order")
        check(doc["open_fields"] == 0, f"{doc['open_fields']} fields still need a person")
        doc = merch.post(f"{tf}/documents/{doc['id']}/submit", json={"version": doc["version"]}).json()
        check(doc["status"] == "APPROVAL_PENDING", f"after submitting: {doc['status']}")
        r = owner.post(
            f"{tf}/approvals/{doc['approval_id']}/decision",
            json={"decision": "approve", "version": doc["version"], "comment": "demo check"},
        )
        check(r.status_code == 200, f"approval refused: HTTP {r.status_code} {r.text[:200]}")
        doc = merch.get(f"{tf}/documents/{doc['id']}").json()
        order = merch.get(f"{tf}/orders/{doc['order']['id']}").json()
        check(order["status"] == "APPROVED", f"order is {order['status']}")
        state["order"] = order
        return (
            f"document {doc['id']} read with no open fields, approved by a second person; order {order['order_no']} "
            f"is {order['status']}, {len(order['materials'])} materials required"
        )

    def ai() -> str:
        if state.get("mode") != "FULL_AI":
            return "SKIP: the API is not in FULL_AI mode. Run `make llm`, then `TEXTILEFLOW_MODE=FULL_AI make start`"
        r = who("quality.inspector").post(
            f"{tf}/knowledge/ask",
            json={"question": "When is a fabric roll rejected on the four-point system?"},
        )
        check(r.status_code == 200, f"HTTP {r.status_code} {r.text[:200]}")
        body = r.json()
        cites = body.get("citations") or []
        check(body.get("answer") and cites, f"no cited answer: {str(body)[:200]}")
        return f"cited answer with {len(cites)} citation(s), run {body.get('run_id')}"

    def batch() -> str:
        order, logistics = state["order"], who("logistics.operator")
        code = f"DEMO-{run_id}"
        r = logistics.post(
            f"{ft}/batches",
            json={
                "code": code,
                "description": "Single jersey for the demo check",
                "quantity": "18.5",
                "uom": "KG",
                "station": "FAB-IN",
                "order_ref": order["order_no"],
            },
        )
        check(r.status_code == 201, f"HTTP {r.status_code} {r.text[:200]}")
        r = logistics.post(
            f"{ft}/batches/{code}/move", json={"station": "QC", "note": "demo check: to inspection"}
        )
        check(r.status_code in (200, 201), f"move refused: HTTP {r.status_code} {r.text[:200]}")
        moves = logistics.get(f"{ft}/batches/{code}").json()["movements"]
        check([m["to"] for m in moves] == ["FAB-IN", "QC"], f"movements {moves}")
        state["batch"] = code
        merch = who("merchandiser")
        _, took = wait(
            "the batch on the TextileFlow order",
            lambda: [
                b for b in merch.get(f"{tf}/orders/{order['id']}").json()["floor"] if b["batch_code"] == code
            ],
        )
        return f"batch {code} registered and moved FAB-IN -> QC; shown on order {order['order_no']} after {took:.1f} s"

    def inspection() -> str:
        images = sorted(FABRIC.glob("*.png"))
        check(images, f"no fabric images in {FABRIC}; run `make setup`")
        image = images[0]
        with image.open("rb") as f:
            r = who("production.manager").post(
                f"{vqc}/inspections",
                data={
                    "station": "FAB-IN-1",
                    "batch_ref": state["batch"],
                    "order_ref": state["order"]["order_no"],
                },
                files={"image": (image.name, f, "image/png")},
            )
        check(r.status_code in (200, 201), f"HTTP {r.status_code} {r.text[:200]}")
        ins = r.json()
        check(ins.get("model_version"), "no model version on the inspection")
        state["inspection"] = ins
        score = "no score" if ins.get("score") is None else f"score {ins['score']:.3f}"
        return (
            f"inspection {ins['id']} of {image.name}: {ins['status']}, {score}, model recommends "
            f"{ins.get('decision')} (model {ins['model_version']})"
        )

    def review_and_hold() -> str:
        ins, code, order = state["inspection"], state["batch"], state["order"]
        r = who("quality.inspector").post(
            f"{vqc}/inspections/{ins['id']}/review",
            json={"disposition": "REJECT", "comment": "Demo check: hold this roll"},
        )
        check(r.status_code == 200, f"review refused: HTTP {r.status_code} {r.text[:200]}")
        logistics, merch = who("logistics.operator"), who("merchandiser")
        _, on_floor = wait(
            "the hold in FactoryTrack",
            lambda: logistics.get(f"{ft}/batches/{code}").json()["status"] == "QUARANTINED",
        )
        page, on_order = wait(
            "the hold on the TextileFlow order",
            lambda: (
                lambda o: (
                    o
                    if any(b["batch_code"] == code and b["status"] == "QUARANTINED" for b in o["floor"])
                    and any(
                        q["inspection_id"] == ins["id"] and q["disposition"] == "REJECT" for q in o["quality"]
                    )
                    else None
                )
            )(merch.get(f"{tf}/orders/{order['id']}").json()),
        )
        return (
            f"a second person rejected inspection {ins['id']}; batch {code} on hold in FactoryTrack after "
            f"{on_floor:.1f} s and on order {order['order_no']} (with the decision) {on_order:.1f} s later"
        )

    def simulation() -> str:
        r = who("logistics.operator").post(
            f"{ft}/simulations", json={"name": f"Demo check {run_id}", "seeds": [1, 2, 3, 4, 5]}
        )
        check(r.status_code == 201, f"HTTP {r.status_code} {r.text[:200]}")
        s = r.json()
        again = who("logistics.operator").post(
            f"{ft}/simulations", json={"name": f"Demo check {run_id} repeat", "seeds": [1, 2, 3, 4, 5]}
        )
        same = again.json()["summary"] == s["summary"]
        check(same, "the same seeds gave different results")
        w = {k: v["wait_mean_s"]["mean"] / 60 for k, v in s["summary"].items()}
        return (
            f"run {s['id']}: mean wait FIFO {w['FIFO']:.2f} min, NEAREST {w['NEAREST']:.2f} min over seeds 1-5; "
            f"run {again.json()['id']} on the same seeds gave identical results"
        )

    def metrics() -> str:
        d = who("factory.owner").get(f"{tf}/dashboard").json()
        named = [m for m in d["metrics"] if m.get("definition") and m.get("source")]
        check(len(named) == len(d["metrics"]) > 0, "a metric has no definition or source")
        shown = ", ".join(f"{m['label']} {m['value']}" for m in d["metrics"][:3])
        return (
            f"{len(d['metrics'])} metrics computed by the API, each with definition and source ({shown}, ...)"
        )

    step("Services are up", services)
    if results[-1][0] == "FAIL":
        sys.exit(1)
    step("Purchase order upload, review and approval (TextileFlow)", purchase_order)
    step("Cited handbook answer from the local model (TextileFlow, FULL_AI)", ai)
    if "order" in state:
        step("Batch for the order, moved on the floor (FactoryTrack -> TextileFlow)", batch)
    if "batch" in state:
        step("Fabric image inspected by the fitted model (VisionQC)", inspection)
    if "inspection" in state:
        step(
            "Person's rejection holds the batch everywhere (VisionQC -> FactoryTrack -> TextileFlow)",
            review_and_hold,
        )
    step("Transport simulation compares two dispatch rules, repeatably (FactoryTrack)", simulation)
    step("Dashboard metrics from the backend (TextileFlow)", metrics)

    counts = {k: sum(1 for r in results if r[0] == k) for k in ("PASS", "SKIP", "FAIL")}
    print(f"\n{counts['PASS']} passed, {counts['SKIP']} skipped, {counts['FAIL']} failed")
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()
