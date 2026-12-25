"""Score document search on the synthetic handbook's question set.

    python scripts/evaluation/evaluate_retrieval.py

Runs the same SQL search the API uses (vector, full text and hybrid) against the demo database, after
`make index`. Writes evaluations/textileflow/retrieval.json and retrieval.md.

What this measures: whether the section that answers a question is ranked near the top, whether a role ever
sees a section from a department it may not read, and how long a search takes. The handbook and the questions
were written by the same author, so the scores say little about a real factory's documents.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

from garmentos_demo_data.knowledge import write_knowledge
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from textileflow.ai import embeddings
from textileflow.db import get_engine
from textileflow.models import KnowledgeChunk, KnowledgeDocument
from textileflow.security import DEPARTMENTS, DOCUMENT_ACCESS
from textileflow.services.knowledge import _rank

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/textileflow"
KS = (1, 3, 5)


def load(folder: Path, name: str) -> list[dict]:
    path = folder / "ground_truth" / name
    if not path.exists():
        write_knowledge(folder)
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dataset", default=str(ROOT / "datasets/synthetic/medium"))
    args = parser.parse_args()
    folder = Path(args.dataset)
    questions = load(folder, "rag_questions.jsonl")
    forbidden = load(folder, "rag_permissions.jsonl")
    engine = get_engine()
    embeddings.embed_query("warm up")  # model load is not part of a search's latency

    with Session(engine) as db:
        chunks = db.scalar(select(func.count()).select_from(KnowledgeChunk))
        docs = db.execute(
            select(KnowledgeDocument.key, KnowledgeDocument.version, KnowledgeDocument.sha256).where(
                KnowledgeDocument.is_current.is_(True)
            )
        ).all()
        if not chunks:
            raise SystemExit("No handbook is indexed. Run `make models` and `make index` first.")
        results: dict = {}
        failures: dict[str, list] = {}
        for mode in ("vector", "text", "hybrid"):
            hits_at = dict.fromkeys(KS, 0)
            reciprocal, latency = [], []
            missed = []
            answerable = [q for q in questions if q["answerable"]]
            for q in answerable:
                started = time.perf_counter()
                hits = _rank(db, 1, DEPARTMENTS, q["q"], max(KS), mode)  # type: ignore[arg-type]
                latency.append((time.perf_counter() - started) * 1000)
                got = [h.anchor for h in hits]
                ranks = [got.index(s) + 1 for s in q["sections"] if s in got]
                first = min(ranks) if ranks else None
                reciprocal.append(1 / first if first else 0)
                for k in KS:
                    hits_at[k] += bool(first and first <= k)
                if not first or first > 3:
                    missed.append({"question": q["q"], "expected": q["sections"], "got": got[:3]})
            results[mode] = {
                "questions": len(answerable),
                **{f"recall@{k}": round(hits_at[k] / len(answerable), 4) for k in KS},
                "mrr": round(sum(reciprocal) / len(reciprocal), 4),
                "latency_ms_p50": round(statistics.median(latency), 1),
                "latency_ms_p95": round(percentile(latency, 95), 1),
            }
            failures[mode] = missed

        # Best vector similarity for questions the handbook does and does not answer: is there a usable gap?
        similarity = {"answerable": [], "unanswerable": []}
        for q in questions:
            hits = _rank(db, 1, DEPARTMENTS, q["q"], 1, "vector")
            similarity["answerable" if q["answerable"] else "unanswerable"].append(
                hits[0].similarity if hits else 0
            )

        leaks = []
        for f in forbidden:
            allowed = DOCUMENT_ACCESS[f["role"]]
            for mode in ("vector", "text", "hybrid"):
                got = [h.anchor for h in _rank(db, 1, allowed, f["q"], 10, mode)]  # type: ignore[arg-type]
                leaks += [{"role": f["role"], "mode": mode, "anchor": a} for a in got if a in f["hidden"]]

    report = {
        "evaluated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "embedding_model": embeddings.MODEL_NAME,
        "handbook": [{"key": k, "version": v, "sha256": s} for k, v, s in docs],
        "sections_indexed": chunks,
        "platform": platform.platform(),
        "results": results,
        "misses_outside_top3": failures,
        "top_similarity": {
            k: {"min": min(v), "median": statistics.median(v), "max": max(v)} for k, v in similarity.items()
        },
        "permission_checks": len(forbidden) * 3,
        "permission_leaks": leaks,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "retrieval.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    lines = [
        "# Document search evaluation",
        "",
        f"Run {report['evaluated_at_utc']} on {report['platform']}. Embedding model {embeddings.MODEL_NAME} "
        f"(quantised ONNX). {chunks} handbook sections in {len(docs)} documents.",
        "",
        "The handbook and its questions were written by the same author, for this demo. These scores show the "
        "search works on this corpus; they do not predict results on a real factory's documents.",
        "",
        "| Mode | Questions | Recall@1 | Recall@3 | Recall@5 | MRR | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for mode, r in results.items():
        lines.append(
            f"| {mode} | {r['questions']} | {r['recall@1']:.1%} | {r['recall@3']:.1%} | {r['recall@5']:.1%} "
            f"| {r['mrr']:.3f} | {r['latency_ms_p50']} | {r['latency_ms_p95']} |"
        )
    ts = report["top_similarity"]
    lines += [
        "",
        "Latency is one search from Python, including embedding the question, with the model already loaded.",
        "",
        f"Best cosine similarity: answerable questions {ts['answerable']['min']:.3f} to "
        f"{ts['answerable']['max']:.3f} (median {ts['answerable']['median']:.3f}); questions the handbook "
        f"cannot answer {ts['unanswerable']['min']:.3f} to {ts['unanswerable']['max']:.3f} (median "
        f"{ts['unanswerable']['median']:.3f}).",
        "",
        f"Permissions: {report['permission_checks']} searches by roles that may not read the answering "
        f"department; sections from that department returned: {len(leaks)}.",
        "",
        "## Answer outside the top 3 (hybrid)",
        "",
    ]
    lines += [f"- {m['question']} Expected {m['expected']}, got {m['got']}" for m in failures["hybrid"]] or [
        "None."
    ]
    (OUT / "retrieval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
