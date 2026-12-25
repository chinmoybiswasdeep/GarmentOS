"""Write a dataset to disk.

textileflow/    rows TextileFlow loads
factorytrack/   rows FactoryTrack will load
documents/      files to upload
knowledge/      handbook TextileFlow indexes for document search
ground_truth/   answers, kept away from every application
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from . import NOTICE
from .config import PRESETS, SynthConfig, preset
from .documents import dump_truth, write_documents
from .generate import generate
from .knowledge import write_knowledge


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(rows[0])
        writer.writerows([json.dumps(v) if isinstance(v, dict) else v for v in row.values()] for row in rows)


def write_dataset(config: SynthConfig, out: Path, documents: bool = True) -> dict:
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; choose a new folder or remove it first")
    ds = generate(config)
    for app, tables in (("textileflow", ds.textileflow), ("factorytrack", ds.factorytrack)):
        for table, rows in tables.items():
            if rows:
                _write_csv(out / app / f"{table}.csv", rows)
    if ds.labels:
        _write_csv(out / "ground_truth" / "anomalies.csv", ds.labels)
    if documents:
        truth = write_documents(ds, out / "documents")
        (out / "ground_truth").mkdir(exist_ok=True)
        dump_truth(truth, out / "ground_truth" / "document_fields.jsonl")
    write_knowledge(out)
    files = sorted(p for p in out.rglob("*") if p.is_file())
    manifest = {
        "notice": NOTICE,
        "config": asdict(config),
        "history_start": ds.history_start,
        "row_counts": {t: len(r) for t, r in (ds.textileflow | ds.factorytrack).items()},
        "sha256": {str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--size", choices=PRESETS, default="medium")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--seed", type=int)
    for name in (
        "buyers",
        "suppliers",
        "materials",
        "products",
        "orders",
        "lines",
        "production-records",
        "documents",
        "stations",
        "devices",
        "agvs",
    ):
        parser.add_argument(f"--{name}", type=int)
    args = vars(parser.parse_args())
    size, out = args.pop("size"), args.pop("out")
    manifest = write_dataset(preset(size, **args), out or Path("datasets/synthetic") / size)
    for table, count in manifest["row_counts"].items():
        print(f"{table:24}{count:>10,}")


if __name__ == "__main__":
    main()
