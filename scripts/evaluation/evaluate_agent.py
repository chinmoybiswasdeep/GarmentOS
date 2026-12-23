"""Run the finance dispute agent on open discrepancies with the real model, and report what happened.

    make llm                                  # in another terminal
    TEXTILEFLOW_MODE=FULL_AI python scripts/evaluation/evaluate_agent.py --per-issue 5

Uses the demo database after `make setup` and a matching run; everything happens in a transaction that is rolled
back. Writes evaluations/textileflow/agent.json (every draft, for a person to read) and agent.md.

The automatic checks only prove a draft is grounded: its citations were given to it, its numbers exist in the
records or policy, and it names the invoice and order. They do not prove it is well reasoned or well written;
that is the approver's job, and the drafts in the JSON should be read.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from textileflow.ai import provider
from textileflow.config import get_settings
from textileflow.context import Context
from textileflow.db import get_engine
from textileflow.models import AiStep, InvoiceMatch, Role, User
from textileflow.services import finance_agent

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/textileflow"
ISSUES = ["PRICE_ABOVE_ORDER", "QUANTITY_OVER_RECEIPT", "DUPLICATE_INVOICE", "UNSUPPORTED_CHARGE"]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--per-issue", type=int, default=5)
    args = parser.parse_args()
    if get_settings().mode != "FULL_AI":
        raise SystemExit("Set TEXTILEFLOW_MODE=FULL_AI and start the model with `make llm`.")
    rows = []
    with Session(get_engine()) as db:
        try:
            user = db.scalar(select(User).where(User.role == Role.FINANCE, User.factory_id == 1))
            if user is None:
                raise SystemExit("No finance officer in the demo data")
            ctx = Context(db, user, f"eval-{uuid.uuid4()}")
            matches = db.scalars(
                select(InvoiceMatch)
                .where(InvoiceMatch.status == "DISCREPANCY", InvoiceMatch.review.is_(None))
                .order_by(InvoiceMatch.id)
            ).all()
            if not matches:
                raise SystemExit("No open discrepancies. Run invoice matching first (Finance page or API).")
            chosen = []
            for issue in ISSUES:
                chosen += [m for m in matches if m.issues["items"][0]["code"] == issue][: args.per_issue]
            for m in chosen:
                result = finance_agent.run(ctx, m.id)
                steps = db.scalars(
                    select(AiStep).where(AiStep.run_id == result["run_id"]).order_by(AiStep.position)
                ).all()
                checks = [s.output.get("problems", []) for s in steps if s.kind == "check" and s.output]
                out = result["output"] or {}
                rows.append(
                    {
                        "issue": m.issues["items"][0]["code"],
                        "all_issues": [i["code"] for i in m.issues["items"]],
                        "match_id": m.id,
                        "status": result["status"],
                        "model_calls": sum(s.kind == "llm" for s in steps),
                        "check_problems": checks,
                        "error": result["error"],
                        "latency_ms": result["latency_ms"],
                        "tokens": result["tokens"],
                        "reviewer_note": out.get("reviewer_note"),
                        "supplier_letter": out.get("supplier_letter"),
                        "citations": [c["anchor"] for c in out.get("citations", [])],
                    }
                )
        finally:
            db.rollback()

    ok = [r for r in rows if r["status"] == "AWAITING_APPROVAL"]
    problems = Counter(p.split(":")[0] for r in rows for check in r["check_problems"] for p in check)
    by_issue = {
        i: f"{sum(r['status'] == 'AWAITING_APPROVAL' for r in rows if r['issue'] == i)} of "
        f"{sum(r['issue'] == i for r in rows)}"
        for i in ISSUES
    }
    latency = [r["latency_ms"] for r in rows]
    summary = {
        "runs": len(rows),
        "reached_approval": len(ok),
        "first_draft_passed": sum(r["status"] == "AWAITING_APPROVAL" and r["model_calls"] == 1 for r in rows),
        "needed_retry_and_passed": sum(
            r["status"] == "AWAITING_APPROVAL" and r["model_calls"] > 1 for r in rows
        ),
        "failed": len(rows) - len(ok),
        "by_issue": by_issue,
        "check_problem_kinds": dict(problems),
        "latency_ms_p50": statistics.median(latency),
        "latency_ms_p95": sorted(latency)[min(len(latency) - 1, round(0.95 * (len(latency) - 1)))],
        "tokens_mean": round(statistics.mean(r["tokens"] for r in rows)),
    }
    info = provider.describe()
    report = {
        "evaluated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "workflow": f"{finance_agent.WORKFLOW} v{finance_agent.VERSION}",
        "provider": info["provider"],
        "model_weights": "mlx-community/Qwen3-4B-Instruct-2507-4bit@50d42775 (if served by `make llm`)",
        "platform": platform.platform(),
        "summary": summary,
        "runs": rows,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "agent.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    s = summary
    lines = [
        "# Finance dispute agent evaluation (real model)",
        "",
        f"Run {report['evaluated_at_utc']} on {report['platform']}. Workflow {report['workflow']}, provider "
        f"{report['provider']}, weights {report['model_weights']}. The first {args.per_issue} open discrepancies "
        "of each kind, by id, from the demo data (synthetic).",
        "",
        "Passing the checks means a draft is grounded (citations given, numbers from the records or policy, invoice "
        "and order named), not that it is well reasoned. Every draft is in agent.json; an approver reads it before "
        "anything is recorded, and nothing is ever sent to a supplier.",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Drafts that reached approval | {s['reached_approval']} of {s['runs']} |",
        f"| ... on the first draft / after the one retry | {s['first_draft_passed']} / {s['needed_retry_and_passed']} |",
        f"| Runs that failed | {s['failed']} |",
        *[f"| Reached approval, {k.replace('_', ' ').lower()} | {v} |" for k, v in s["by_issue"].items()],
        f"| Latency per run, p50 / p95 | {s['latency_ms_p50']} / {s['latency_ms_p95']} ms |",
        f"| Tokens per run, mean | {s['tokens_mean']} |",
        "",
        "Problems found by the checks (each draft and retry counted):",
        "",
    ]
    lines += [f"- {k}: {v}" for k, v in sorted(problems.items(), key=lambda kv: -kv[1])] or ["- None."]
    lines += ["", "## Failed runs", ""]
    lines += [
        f"- {r['issue']} (match {r['match_id']}): {r['error']}; {r['check_problems'][-1:] or ''}"
        for r in rows
        if r["status"] != "AWAITING_APPROVAL"
    ] or ["None."]
    (OUT / "agent.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
