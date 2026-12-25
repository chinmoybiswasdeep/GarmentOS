"""Score VisionQC's fitted PatchCore model and the image-processing baseline on synthetic fabric.

    python scripts/evaluation/evaluate_vision.py [--refit]

Uses the model in .data/visionqc/models (fitting one with `make fit-vision` settings if there is none,
or if --refit). Both detectors are fitted on the train split and get thresholds from the validation
split; the test and unseen splits are only scored here. Writes evaluations/visionqc/vision.json and
vision.md.

Every image is generated. These numbers describe the generator's textures and defects, not real
fabric, cameras or lighting, and they are not factory acceptance.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from visionqc.vision.baseline import Baseline
from visionqc.vision.image import quality_problems
from visionqc.vision.inspector import Inspector, fit, load_split
from visionqc.vision.metrics import auroc, average_precision, percentile
from visionqc.vision.policy import ACCEPT, REJECT, REVIEW, Policy

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "datasets/synthetic/fabric"
MODELS = ROOT / ".data/visionqc/models"
BACKBONE = ROOT / ".tools/models/vision"
OUT = ROOT / "evaluations/visionqc"
DEFECTS = ("hole", "stain", "broken_yarn", "slub", "oil_spot")


def variants(img: np.ndarray, rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Each kind of change at several strengths, mildest first, so a reader sees where each one breaks."""
    h, w = img.shape
    out: dict[str, np.ndarray] = {}
    for sigma in (0.5, 1.0, 1.5, 2.5):
        out[f"blur, Gaussian sigma {sigma} px"] = cv2.GaussianBlur(img, (0, 0), sigma)
    for sigma in (0.02, 0.05, 0.1):
        out[f"noise, sigma {sigma}"] = np.clip(img + rng.normal(0, sigma, img.shape).astype(np.float32), 0, 1)
    for f in (0.6, 0.75, 0.9, 1.1, 1.25, 1.4):
        out[f"brightness x{f}"] = np.clip(img * f, 0, 1)
    for spread in (0.1, 0.25, 0.4):
        gradient = np.linspace(1 - spread, 1 + spread, w, dtype=np.float32)[None, :]
        out[f"uneven light, x{1 - spread:.2f} to x{1 + spread:.2f} across"] = np.clip(img * gradient, 0, 1)
    return out


def outcome(scores: list[float], labels: list[int], policy: Policy) -> dict:
    d = [policy.decide(s) for s in scores]
    bad = [x for x, y in zip(d, labels, strict=True) if y]
    good = [x for x, y in zip(d, labels, strict=True) if not y]
    flagged = sum(x != ACCEPT for x in d)
    caught = sum(x != ACCEPT for x in bad)
    return {
        "images": len(d),
        "recall": caught / len(bad) if bad else None,
        "precision_of_flagged": caught / flagged if flagged else None,
        "false_accept_rate": sum(x == ACCEPT for x in bad) / len(bad) if bad else None,
        "false_reject_rate": sum(x == REJECT for x in good) / len(good) if good else None,
        "good_sent_to_review": sum(x == REVIEW for x in good) / len(good) if good else None,
        "share_sent_to_review": sum(x == REVIEW for x in d) / len(d),
        "decisions": {k: d.count(k) for k in (ACCEPT, REVIEW, REJECT)},
    }


def pixel_auroc(maps: list[np.ndarray], rows: list[dict], step: int = 4) -> float:
    scores, truth = [], []
    for amap, r in zip(maps, rows, strict=True):
        mask = (
            cv2.imread(str(DATASET / r["mask"]), cv2.IMREAD_GRAYSCALE) > 0
            if r.get("mask")
            else np.zeros(amap.shape, bool)
        )
        scores.append(amap[::step, ::step].ravel())
        truth.append(mask[::step, ::step].ravel())
    return auroc(np.concatenate(scores), np.concatenate(truth).astype(int))


def detector_report(name, score_fn, policy, splits, rng_seed=11) -> dict:
    report: dict = {"policy": policy.to_dict(), "splits": {}}
    for split, (rows, images) in splits.items():
        labels = [1 if r["defect"] else 0 for r in rows]
        results = [score_fn(i) for i in images]
        scores = [s for s, _ in results]
        entry = {
            "auroc": auroc(scores, labels),
            "average_precision": average_precision(scores, labels),
            "at_thresholds": outcome(scores, labels, policy),
            "per_defect": {},
        }
        for d in DEFECTS:
            keep = [i for i, r in enumerate(rows) if r["defect"] in (None, d)]
            if any(rows[i]["defect"] == d for i in keep):
                caught = [policy.decide(scores[i]) != ACCEPT for i in keep if rows[i]["defect"] == d]
                entry["per_defect"][d] = {
                    "images": len(caught),
                    "auroc_vs_good": auroc([scores[i] for i in keep], [labels[i] for i in keep]),
                    "recall": sum(caught) / len(caught),
                }
        entry["per_texture"] = {}
        for tex in sorted({r["texture"] for r in rows}):
            idx = [i for i, r in enumerate(rows) if r["texture"] == tex]
            entry["per_texture"][tex] = {
                "auroc": auroc([scores[i] for i in idx], [labels[i] for i in idx]),
                **outcome([scores[i] for i in idx], [labels[i] for i in idx], policy),
            }
        if split == "test":
            entry["pixel_auroc"] = pixel_auroc([m for _, m in results], rows)
            entry["sensitivity"] = [
                {
                    "review_from_x": f,
                    **outcome(
                        scores,
                        labels,
                        Policy(policy.review_from * f, policy.reject_from, policy.target_recall),
                    ),
                }
                for f in (0.8, 0.9, 1.0, 1.1, 1.2)
            ]
            entry["missed"] = [
                {"image": r["image"], "defect": r["defect"], "score": round(s, 4)}
                for r, s in zip(rows, scores, strict=True)
                if r["defect"] and policy.decide(s) == ACCEPT
            ]
        report["splits"][split] = entry
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--refit", action="store_true")
    args = parser.parse_args()
    if args.refit or not (MODELS / "current").exists():
        fit(DATASET, BACKBONE, MODELS)
    inspector = Inspector(MODELS)
    meta = inspector.meta
    model = inspector.model

    rows_tr, train = load_split(DATASET, "train")
    splits = {s: load_split(DATASET, s) for s in ("validation", "test", "unseen")}

    baseline = Baseline.fit(train)
    val_rows, val_images = splits["validation"]
    val_scores = [baseline.score(i)[0] for i in val_images]
    baseline_policy = Policy.calibrate(
        [s for s, r in zip(val_scores, val_rows, strict=True) if not r["defect"]],
        [s for s, r in zip(val_scores, val_rows, strict=True) if r["defect"]],
        meta["settings"]["target_recall"],
    )

    def patchcore_score(img):
        s, amap = model.score(img)
        return s, amap

    scored = {"test": splits["test"], "unseen": splits["unseen"]}
    report = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpus": os.cpu_count(),
        },
        "model": {
            k: meta[k] for k in ("version", "algorithm", "backbone", "settings", "fit", "policy", "quality")
        },
        "dataset": meta["dataset"],
        "patchcore": detector_report("patchcore", patchcore_score, inspector.policy, scored),
        "baseline": detector_report("baseline", baseline.score, baseline_policy, scored)
        | {"fit": baseline.to_dict()},
    }

    # Robustness: altered copies of the test images, scored by both detectors with unchanged thresholds.
    rng = np.random.default_rng(3)
    rows, images = splits["test"]
    labels = [1 if r["defect"] else 0 for r in rows]
    altered: dict[str, list[np.ndarray]] = {}
    for img in images:
        for k, v in variants(img, rng).items():
            altered.setdefault(k, []).append(v)
    robustness = {}
    for k, imgs in altered.items():
        pc = [model.score(i)[0] for i in imgs]
        bl = [baseline.score(i)[0] for i in imgs]
        robustness[k] = {
            "refused_by_quality_check": sum(bool(quality_problems(i, inspector.limits)) for i in imgs)
            / len(imgs),
            "patchcore": {"auroc": auroc(pc, labels), **outcome(pc, labels, inspector.policy)},
            "baseline": {"auroc": auroc(bl, labels), **outcome(bl, labels, baseline_policy)},
        }
    report["robustness"] = robustness

    # Speed of the whole inspection (decode, quality check, features, score, heat map) on one image at a time.
    files = [(DATASET / r["image"]).read_bytes() for r in rows]
    inspector.inspect(files[0])  # first call loads kernels
    times = []
    for data in files:
        t = time.perf_counter()
        inspector.inspect(data)
        times.append((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    for i in range(0, len(images), 16):
        model.anomaly_maps(images[i : i + 16])
    report["latency"] = {
        "single_image_ms_p50": round(percentile(times, 50), 1),
        "single_image_ms_p95": round(percentile(times, 95), 1),
        "batch16_images_per_second": round(len(images) / (time.perf_counter() - t), 1),
        "device": "CPU (ONNX Runtime CPUExecutionProvider)",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "vision.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    (OUT / "vision.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))


def pct(x) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def markdown(r: dict) -> str:
    m, pc, bl = r["model"], r["patchcore"]["splits"], r["baseline"]["splits"]
    t, tb = pc["test"], bl["test"]
    lines = [
        "# VisionQC inspection evaluation (synthetic fabric)",
        "",
        f"Run {r['run_at']} on {r['machine']['platform']}, {r['machine']['cpus']} CPUs. Model `{m['version']}`: "
        f"{m['algorithm']}; backbone {m['backbone']['name']} ({m['backbone']['license']}), not retrained. "
        f"Fitted on {r['dataset']['train_images']} good images in {m['fit']['fit_seconds']} s; memory bank of "
        f"{m['fit']['bank']} patches from {m['fit']['patches']:,}.",
        "",
        "**Every image is generated** by `garmentos_demo_data.fabric` (seed "
        f"{r['dataset']['seed']}): two textures, five painted defect kinds. Neither detector has seen a real "
        "fabric photograph, and these numbers do not predict results on one. Thresholds were set on the "
        "validation split. The test split was also scored once during a feasibility check, with the same "
        "default settings; the settings were then chosen on validation only (2x2 tiling and a 5,000-patch "
        "bank were tried and scored lower).",
        "",
        "## Test split (72 good, 72 defective; rolls not seen in fitting)",
        "",
        "| Measure | PatchCore | Baseline (local statistics) |",
        "|---|---|---|",
        f"| Image AUROC | {t['auroc']:.3f} | {tb['auroc']:.3f} |",
        f"| Average precision (PR-AUC) | {t['average_precision']:.3f} | {tb['average_precision']:.3f} |",
        f"| Pixel AUROC (painted masks) | {t['pixel_auroc']:.3f} | {tb['pixel_auroc']:.3f} |",
        f"| Defects caught (review or reject) | {pct(t['at_thresholds']['recall'])} | {pct(tb['at_thresholds']['recall'])} |",
        f"| False accept rate (defect passed) | {pct(t['at_thresholds']['false_accept_rate'])} | {pct(tb['at_thresholds']['false_accept_rate'])} |",
        f"| False reject rate (good proposed for rejection) | {pct(t['at_thresholds']['false_reject_rate'])} | {pct(tb['at_thresholds']['false_reject_rate'])} |",
        f"| Good images sent to a person | {pct(t['at_thresholds']['good_sent_to_review'])} | {pct(tb['at_thresholds']['good_sent_to_review'])} |",
        f"| Precision of what was flagged | {pct(t['at_thresholds']['precision_of_flagged'])} | {pct(tb['at_thresholds']['precision_of_flagged'])} |",
        "",
        f"Thresholds (PatchCore): review from {m['policy']['review_from']:.3f}, propose rejection from "
        f"{m['policy']['reject_from']:.3f}; set to catch {pct(m['policy']['target_recall'])} of validation defects "
        "and to propose rejecting no good validation image.",
        "",
        "### By defect kind (test, 12 or more images each, against all good test images)",
        "",
        "| Defect | PatchCore AUROC | PatchCore caught | Baseline AUROC | Baseline caught |",
        "|---|---|---|---|---|",
    ]
    for d, e in t["per_defect"].items():
        b = tb["per_defect"][d]
        lines.append(
            f"| {d.replace('_', ' ')} | {e['auroc_vs_good']:.3f} | {pct(e['recall'])} | {b['auroc_vs_good']:.3f} | {pct(b['recall'])} |"
        )
    lines += [
        "",
        "### By texture (test, one set of thresholds for both)",
        "",
        "| Texture | Detector | AUROC | Defects caught | Good accepted automatically | Good sent to a person | Good proposed for rejection |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, det in (("PatchCore", t), ("Baseline", tb)):
        for tex, e in det["per_texture"].items():
            accepted = 1 - (e["good_sent_to_review"] or 0) - (e["false_reject_rate"] or 0)
            lines.append(
                f"| {tex} | {name} | {e['auroc']:.3f} | {pct(e['recall'])} | {pct(accepted)} | "
                f"{pct(e['good_sent_to_review'])} | {pct(e['false_reject_rate'])} |"
            )
    lines += [
        "",
        "The two textures share thresholds, and good jersey scores higher than good plain weave, so the shared "
        "line sends good jersey to a person far more often. Fitting each fabric article on its own, with its own "
        "thresholds, is the obvious next step and is not built.",
        "",
        "### Threshold sensitivity (PatchCore, test): review threshold scaled",
        "",
        "| Review threshold x | Defects caught | Defects passed | Good sent to a person |",
        "|---|---|---|---|",
    ]
    for s in t["sensitivity"]:
        lines.append(
            f"| {s['review_from_x']} | {pct(s['recall'])} | {pct(s['false_accept_rate'])} | {pct(s['good_sent_to_review'])} |"
        )
    u, ub = pc["unseen"], bl["unseen"]
    lines += [
        "",
        "## Unseen texture (twill; 12 good, 12 defective)",
        "",
        f"PatchCore AUROC {u['auroc']:.3f}, good images proposed for rejection {pct(u['at_thresholds']['false_reject_rate'])}, "
        f"sent to a person {pct(u['at_thresholds']['good_sent_to_review'])}. Baseline AUROC {ub['auroc']:.3f}, "
        f"proposed for rejection {pct(ub['at_thresholds']['false_reject_rate'])}. A model fitted on jersey and plain weave "
        "does not know twill; a new fabric needs its own good images and thresholds.",
        "",
        "## Altered test images (same thresholds)",
        "",
        "Each change is applied to every test image at several strengths, mildest first. The thresholds are the "
        "ones set on unaltered validation images. Unaltered test images, for comparison: PatchCore AUROC "
        f"{t['auroc']:.3f}, defects caught {pct(t['at_thresholds']['recall'])}.",
        "",
        "| Change | Refused by the image check | PatchCore AUROC | PatchCore defects caught | PatchCore good proposed for rejection | Baseline AUROC |",
        "|---|---|---|---|---|---|",
    ]
    for k, v in r["robustness"].items():
        lines.append(
            f"| {k} | {pct(v['refused_by_quality_check'])} | {v['patchcore']['auroc']:.3f} | "
            f"{pct(v['patchcore']['recall'])} | {pct(v['patchcore']['false_reject_rate'])} | {v['baseline']['auroc']:.3f} |"
        )
    # Changes that get past the image check (most images scored) and still push good images to rejection.
    unguarded = [
        k
        for k, v in r["robustness"].items()
        if v["refused_by_quality_check"] < 0.5 and (v["patchcore"]["false_reject_rate"] or 0) >= 0.1
    ]
    min_caught = min(v["patchcore"]["recall"] for v in r["robustness"].values())
    lines += [
        "",
        f"The lowest share of defects caught under any change is {pct(min_caught)}: the scores of all images rise, "
        "so what breaks is the good images. Changes that the image check lets through for most images and that still have at least 10% "
        "of good images proposed for rejection: "
        + ("; ".join(unguarded) if unguarded else "none")
        + ". A person reviews every proposed rejection, so these cost review time rather than wrong rejections, "
        "but a camera with that much noise or uneven light needs fixing before the thresholds mean anything.",
    ]
    lat = r["latency"]
    lines += [
        "",
        "## Speed",
        "",
        f"Whole inspection of one 256 x 256 image (decode, image check, features, score, heat map): p50 "
        f"{lat['single_image_ms_p50']} ms, p95 {lat['single_image_ms_p95']} ms. In batches of 16: "
        f"{lat['batch16_images_per_second']} images per second. {lat['device']}; no GPU was used.",
        "",
        "## Defects passed as good (PatchCore, test)",
        "",
    ]
    lines += [
        f"- {x['image']}: {x['defect'].replace('_', ' ')}, score {x['score']}" for x in t["missed"]
    ] or ["None."]
    lines += [
        "",
        "## Not measured",
        "",
        "Real fabric photographs, real cameras and lighting, line speed, missing or repeated video frames, GPU, "
        "and how people use the review queue. Nothing here is factory acceptance: a pilot needs its own good "
        "images per fabric, calibrated lighting and camera mounting, and operator review of every rejection.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
