"""Score purchase order extraction on documents generated from seeds the rules were not written against.

    python scripts/evaluate_extraction.py --seeds 101 102 103

It calls the same reader and extractor that the API uses, before any person has corrected anything.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from garmentos_synth.config import preset
from garmentos_synth.documents import write_documents
from garmentos_synth.generate import generate
from textileflow.docintel import extract, reader


def normalise(value: str | None) -> str:
    return re.sub(r"[^a-z0-9.]", "", (value or "").lower())


def score(seed: int) -> list[dict]:
    results = []
    with tempfile.TemporaryDirectory() as folder:
        truth = write_documents(generate(preset("small", seed=seed, documents=165)), Path(folder))
        for item in truth:
            data = (Path(folder) / item["filename"]).read_bytes()
            started = time.perf_counter()
            content = reader.read(data, reader.sniff(data, item["filename"]), 50)
            kind = extract.classify(content)
            found = extract.extract_purchase_order(content) if item["doc_type"] == "PURCHASE_ORDER" else {}
            wrong = {
                p: (v, found[p].value if p in found else None)
                for p, v in item["fields"].items()
                if found and (found[p].value if p in found else None) != v
            }
            results.append(
                {
                    "seed": seed,
                    "file": item["filename"],
                    "format": item["filename"].rsplit(".", 1)[1],
                    "doc_type": item["doc_type"],
                    "classified": kind == item["doc_type"],
                    "fields": len(item["fields"]) if found else 0,
                    "wrong": wrong,
                    "wrong_normalised": sum(normalise(a) != normalise(b) for a, b in wrong.values()),
                    "ms": (time.perf_counter() - started) * 1000,
                }
            )
    return results


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}% ({part}/{whole})" if whole else "n/a"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--seeds", type=int, nargs="+", default=[101, 102, 103])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with ProcessPoolExecutor(min(3, len(args.seeds))) as pool:  # OCR is itself multi-threaded
        rows = [r for batch in pool.map(score, args.seeds) for r in batch]
    orders = [r for r in rows if r["doc_type"] == "PURCHASE_ORDER"]
    groups = defaultdict(list)
    for r in orders:
        groups["PNG scan (OCR)" if r["format"] == "png" else "Digital (PDF, XLSX, CSV, TXT)"].append(r)
    groups["All purchase orders"] = orders
    out = [
        f"Seeds {args.seeds}, {len(rows)} documents, {platform.platform()}",
        "",
        f"Document type identified: {percent(sum(r['classified'] for r in rows), len(rows))}",
        "",
        "| Purchase orders | Documents | Exact field match | Normalised field match | Every field right | Median ms |",
        "|---|---|---|---|---|---|",
    ]
    for name, group in sorted(groups.items()):
        fields = sum(r["fields"] for r in group)
        times = sorted(r["ms"] for r in group)
        out.append(
            f"| {name} | {len(group)} | {percent(fields - sum(len(r['wrong']) for r in group), fields)} | "
            f"{percent(fields - sum(r['wrong_normalised'] for r in group), fields)} | "
            f"{percent(sum(not r['wrong'] for r in group), len(group))} | {times[len(times) // 2]:.0f} |"
        )
    failures = [r for r in rows if r["wrong"] or not r["classified"]]
    out += ["", f"Documents with at least one error: {len(failures)}. First 12:", ""]
    out += [
        f"- seed {r['seed']} {r['file']}: {json.dumps(r['wrong'])[:230] if r['wrong'] else 'wrong document type'}"
        for r in failures[:12]
    ]
    text = "\n".join(out)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
