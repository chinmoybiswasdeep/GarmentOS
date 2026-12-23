"""Score three-way invoice matching against the anomalies the generator injected.

    python scripts/evaluation/evaluate_matching.py --seeds 201 202 203

Writes evaluations/textileflow/matching.json and matching.md. It runs the same `match` function as the API,
on medium datasets generated in memory from seeds not used during development.

What this measures: whether the rules catch the kinds of error the generator injects. The generator and the
rules were written by the same author, so a high score is expected and says little about real invoices.
"""

from __future__ import annotations

import argparse
import json
import platform
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from garmentos_demo_data.config import preset
from garmentos_demo_data.generate import generate
from textileflow.services import matching as m

# Generator label -> the issue code that should catch it.
EXPECTED = {
    "duplicate_invoice": m.DUPLICATE_INVOICE,
    "invoice_price": m.PRICE_ABOVE_ORDER,
    "invoice_quantity": m.QUANTITY_OVER_RECEIPT,
    "unsupported_charge": m.UNSUPPORTED_CHARGE,
}


def run(seed: int) -> dict:
    ds = generate(preset("medium", seed=seed))
    t = ds.textileflow
    pos = {p["id"]: p for p in t["supplier_po"]}
    po_lines = defaultdict(list)
    for x in t["supplier_po_line"]:
        po_lines[x["supplier_po_id"]].append(x)
    line_po = {x["id"]: x["supplier_po_id"] for x in t["supplier_po_line"]}
    line_material = {x["id"]: x["material_id"] for x in t["supplier_po_line"]}
    receipts = defaultdict(list)
    for g in t["goods_receipt"]:
        receipts[line_po[g["supplier_po_line_id"]]].append(
            m.Receipt(g["grn_no"], line_material[g["supplier_po_line_id"]], g["qty_accepted"])
        )
    inv_lines = defaultdict(list)
    for x in t["invoice_line"]:
        inv_lines[x["invoice_id"]].append(
            m.InvoiceLine(x["description"], x["material_id"], x["quantity"], x["unit_price"], x["amount"])
        )
    invoices = sorted(
        (i for i in t["invoice"] if i["kind"] == "SUPPLIER"), key=lambda i: (i["issue_date"], i["id"])
    )
    labels = defaultdict(set)
    for label in ds.labels:
        if label["entity_type"] == "invoice" and label["anomaly"] in EXPECTED:
            labels[label["entity_id"]].add(EXPECTED[label["anomaly"]])

    seen: dict[int, list[m.SupplierInvoice]] = defaultdict(list)
    flagged: dict[int, set[str]] = {}
    for i in invoices:
        po = pos[i["supplier_po_id"]]
        invoice = m.SupplierInvoice(
            i["id"],
            i["invoice_no"],
            po["supplier_id"],
            i["currency"],
            i["issue_date"],
            i["total"],
            tuple(inv_lines[i["id"]]),
            po["po_no"],
        )
        order = m.PurchaseOrder(
            po["po_no"],
            po["supplier_id"],
            po["currency"],
            tuple(m.OrderLine(x["material_id"], x["quantity"], x["unit_price"]) for x in po_lines[po["id"]]),
        )
        result = m.match(invoice, order, receipts[po["id"]], seen[po["supplier_id"]])
        seen[po["supplier_id"]].append(invoice)
        flagged[i["id"]] = {x.code for x in result.issues}
    return {"seed": seed, "invoices": len(invoices), "labels": labels, "flagged": flagged}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seeds", type=int, nargs="+", default=[201, 202, 203])
    parser.add_argument("--out", type=Path, default=Path("evaluations/textileflow"))
    args = parser.parse_args()
    runs = [run(seed) for seed in args.seeds]

    per_code = {
        code: {"true_positive": 0, "false_negative": 0, "false_positive": 0} for code in EXPECTED.values()
    }
    any_issue = {"true_positive": 0, "false_negative": 0, "false_positive": 0, "true_negative": 0}
    misses: list[str] = []
    for r in runs:
        for invoice_id, codes in r["flagged"].items():
            truth = r["labels"].get(invoice_id, set())
            for code in per_code:
                if code in truth and code in codes:
                    per_code[code]["true_positive"] += 1
                elif code in truth:
                    per_code[code]["false_negative"] += 1
                    misses.append(f"seed {r['seed']} invoice {invoice_id}: missed {code}")
                elif code in codes:
                    per_code[code]["false_positive"] += 1
                    misses.append(f"seed {r['seed']} invoice {invoice_id}: {code} without a label")
            key = (
                ("true_positive" if codes else "false_negative")
                if truth
                else ("false_positive" if codes else "true_negative")
            )
            any_issue[key] += 1

    def rates(c: dict) -> dict:
        tp, fn, fp = c["true_positive"], c["false_negative"], c["false_positive"]
        return c | {
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        }

    summary = {
        "evaluated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "rules_version": m.RULES_VERSION,
        "price_tolerance": str(m.PRICE_TOLERANCE),
        "seeds": args.seeds,
        "preset": "medium",
        "supplier_invoices": sum(r["invoices"] for r in runs),
        "platform": platform.platform(),
        "by_issue": {code: rates(c) for code, c in per_code.items()},
        "any_discrepancy": rates(any_issue),
        "errors": misses[:50],
    }
    pct = lambda v: "n/a" if v is None else f"{100 * v:.1f}%"  # noqa: E731
    out = [
        "# Three-way invoice matching",
        "",
        f"Generated by `scripts/evaluation/evaluate_matching.py` on {summary['evaluated_at_utc']}, rules version "
        f"{m.RULES_VERSION}. Seeds {args.seeds}, medium preset, {summary['supplier_invoices']} supplier invoices.",
        "",
        "The labels come from the same synthetic generator, written by the same author as the rules. A high score",
        "shows the rules catch the injected kinds of error; it does not predict results on real invoices.",
        "",
        "The generator never bills the same goods twice under different invoice numbers, and never splits a",
        "delivery across invoices. Rules version 3 checks quantities billed on earlier invoices of the same",
        "order; only unit tests cover that, so this table says nothing about it.",
        "",
        "| Issue | Labelled | Caught | Missed | Flagged without a label | Precision | Recall |",
        "|---|---|---|---|---|---|---|",
    ]
    for code, c in summary["by_issue"].items():
        out.append(
            f"| {code} | {c['true_positive'] + c['false_negative']} | {c['true_positive']} | {c['false_negative']} | "
            f"{c['false_positive']} | {pct(c['precision'])} | {pct(c['recall'])} |"
        )
    a = summary["any_discrepancy"]
    out += [
        "",
        f"Any discrepancy, per invoice: precision {pct(a['precision'])}, recall {pct(a['recall'])} "
        f"({a['true_positive']} caught, {a['false_negative']} missed, {a['false_positive']} flagged without a label, "
        f"{a['true_negative']} clean and passed).",
        "",
        f"Errors listed: {len(misses)}" + (". First 20:" if misses else "."),
        "",
        *[f"- {x}" for x in misses[:20]],
    ]
    text = "\n".join(out)
    print(text)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "matching.md").write_text(text + "\n", encoding="utf-8")
    (args.out / "matching.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
