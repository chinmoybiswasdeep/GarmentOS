"""Fit the inspection model, and run the inspection pipeline with it.

Pipeline: decode -> check image quality -> features -> anomaly score and map -> policy -> result.
An image that fails the quality check gets no score: it is UNUSABLE, and says why.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .image import QualityLimits, decode, quality_problems, sharpness
from .patchcore import ModelMissing, PatchCore, feature_extractor, sha256
from .policy import Policy

BACKBONE = {
    "name": "ResNet-18 v1, ImageNet (ONNX model zoo, converted from MXNet)",
    "repo": "onnxmodelzoo/resnet18-v1-7",
    "revision": "e7cb849a949bdceba02356b8b923d53cc01108e1",
    "file": "resnet18-v1-7.onnx",
    "sha256": "4e8f8653e7a2222b3904cc3fe8e304cd8b339ce1d05fd24688162f86fb6df52c",
    "license": "Apache-2.0",
}
# Chosen on the validation split (see evaluations/visionqc/vision.md): 2x2 tiling and a 5,000-patch
# bank were tried and did not help.
SETTINGS: dict[str, Any] = {
    "tiles": 1,
    "bank_size": 2000,
    "max_patches": 100_000,
    "seed": 0,
    "target_recall": 0.95,
}


def load_split(dataset: Path, split: str) -> tuple[list[dict], list[np.ndarray]]:
    labels = [json.loads(line) for line in (dataset / "ground_truth/fabric_labels.jsonl").open()]
    rows = [r for r in labels if r["split"] == split]
    return rows, [decode((dataset / r["image"]).read_bytes()) for r in rows]


def fit(
    dataset: Path,
    backbone_dir: Path,
    models_dir: Path,
    *,
    train_limit: int | None = None,
    bank_size: int | None = None,
) -> dict:
    """Fit on the training split, set thresholds on the validation split, store as a new version.
    train_limit and bank_size make a smaller, faster model for tests; the demo model uses neither."""
    backbone = backbone_dir / BACKBONE["file"]
    if not backbone.exists():
        raise ModelMissing(f"{backbone} is missing. Run `make models` to download it")
    if sha256(backbone) != BACKBONE["sha256"]:
        raise ModelMissing(f"{backbone} is not the expected file (SHA-256 differs)")
    extractor = feature_extractor(backbone, models_dir / f"features-{BACKBONE['sha256'][:12]}.onnx")
    _, train = load_split(dataset, "train")
    if train_limit:  # spread over every roll and texture, not the first few rolls
        train = train[:: max(1, len(train) // train_limit)][:train_limit]
    s = SETTINGS | ({"bank_size": bank_size} if bank_size else {})
    model, info = PatchCore.fit(
        train,
        extractor,
        tiles=s["tiles"],
        bank_size=s["bank_size"],
        max_patches=s["max_patches"],
        seed=s["seed"],
    )
    rows, val = load_split(dataset, "validation")
    scores = [model.score(i)[0] for i in val]
    policy = Policy.calibrate(
        [x for x, r in zip(scores, rows, strict=True) if not r["defect"]],
        [x for x, r in zip(scores, rows, strict=True) if r["defect"]],
        s["target_recall"],
    )
    sharp = [sharpness(i) for i in train]
    limits = QualityLimits(min_sharpness=round(0.5 * float(np.percentile(sharp, 1)), 6))
    manifest = json.loads((dataset / "manifest.json").read_text())
    dataset_hash = hashlib.sha256(json.dumps(manifest["sha256"], sort_keys=True).encode()).hexdigest()
    # The version names everything that changes a decision: the bank, the thresholds and the image limits.
    fingerprint = hashlib.sha256(model.bank.tobytes())
    fingerprint.update(json.dumps([policy.to_dict(), limits.__dict__, s], sort_keys=True).encode())
    version = "patchcore-r18-" + fingerprint.hexdigest()[:10]
    meta = {
        "version": version,
        "algorithm": "PatchCore (Roth et al. 2022), layers 2 and 3, 3x3 neighbourhood, greedy coreset",
        "backbone": BACKBONE,
        "settings": s,
        "fit": info,
        "policy": policy.to_dict(),
        "quality": limits.__dict__,
        "dataset": {
            "path": str(dataset),
            "generator": manifest["generator"],
            "generator_version": manifest["version"],
            "seed": manifest["seed"],
            "synthetic": True,
            "images_sha256": dataset_hash,
            "train_images": len(train),
            "validation_images": len(val),
        },
        "fitted_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    model.save(models_dir / version, meta)
    (models_dir / "current").write_text(version + "\n", encoding="utf-8")
    return meta


@dataclass
class Result:
    status: str  # SCORED or UNUSABLE
    problems: list[str] = field(default_factory=list)
    score: float | None = None
    decision: str | None = None
    heatmap_png: bytes | None = None
    width: int = 0
    height: int = 0
    latency_ms: float = 0.0


class Inspector:
    def __init__(self, models_dir: Path, version: str | None = None):
        current = models_dir / "current"
        version = version or (current.read_text().strip() if current.exists() else None)
        if not version:
            raise ModelMissing("No model has been fitted. Run `make fit-vision`")
        folder = models_dir / version
        self.meta = json.loads((folder / "model.json").read_text())
        extractor = models_dir / f"features-{self.meta['backbone']['sha256'][:12]}.onnx"
        self.model = PatchCore.load(folder, extractor, self.meta["settings"]["tiles"])
        self.policy = Policy(**self.meta["policy"])
        self.limits = QualityLimits(**self.meta["quality"])
        self.version = version

    def inspect(self, data: bytes) -> Result:
        started = time.perf_counter()
        img = decode(data)
        h, w = img.shape
        problems = quality_problems(img, self.limits)
        if problems:
            return Result(
                "UNUSABLE", problems, width=w, height=h, latency_ms=(time.perf_counter() - started) * 1000
            )
        score, amap = self.model.score(img)
        return Result(
            "SCORED",
            score=round(score, 6),
            decision=self.policy.decide(score),
            heatmap_png=heatmap(amap, self.policy),
            width=w,
            height=h,
            latency_ms=(time.perf_counter() - started) * 1000,
        )


def heatmap(amap: np.ndarray, policy: Policy) -> bytes:
    """Colour where the score nears or passes the review threshold; elsewhere fully transparent."""
    scale = np.clip(amap / policy.reject_from, 0, 1)
    colour = cv2.applyColorMap((scale * 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
    start = 0.8 * policy.review_from / policy.reject_from  # nothing shows below 80% of the review line
    alpha = (np.clip((scale - start) / (1 - start), 0, 1) * 190).astype(np.uint8)
    ok, png = cv2.imencode(".png", np.dstack([colour, alpha]))
    if not ok:
        raise RuntimeError("Could not encode the heat map")
    return png.tobytes()
