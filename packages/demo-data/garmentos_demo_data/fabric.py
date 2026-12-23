"""Synthetic fabric images with injected defects, for the VisionQC demo.

Every image is generated: none comes from a camera or from a public dataset, and results on them say
nothing about real fabric. Each texture is drawn from a periodic yarn pattern with per-roll variation
(yarn period, angle, shade, lighting) and per-image noise. Defects are painted with a pixel mask.

Splits follow rolls, so images of one roll never fall on both sides:
  train       good images only, for fitting
  validation  good and defective, for choosing thresholds
  test        good and defective, untouched until the evaluation
  unseen      a texture the model never saw (twill), to show what happens outside its training

Labels and masks are written to ground_truth/, apart from the images that the application reads.

    python -m garmentos_demo_data.fabric --out datasets/synthetic/fabric
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

VERSION = "1"
SIZE = 256
DEFECTS = ("hole", "stain", "broken_yarn", "slub", "oil_spot")
# (split, textures, rolls per texture, good images per roll, defective images per roll)
PLAN = (
    ("train", ("jersey", "plain"), 6, 10, 0),
    ("validation", ("jersey", "plain"), 2, 10, 10),
    ("test", ("jersey", "plain"), 3, 12, 12),
    ("unseen", ("twill",), 1, 12, 12),
)


@dataclass(frozen=True)
class Roll:
    texture: str
    name: str
    period: float
    angle: float
    shade: float
    contrast: float


def _smooth_noise(rng: np.random.Generator, sigma: float) -> np.ndarray:
    n = cv2.GaussianBlur(rng.normal(size=(SIZE, SIZE)).astype(np.float32), (0, 0), sigma)
    return n / (np.abs(n).max() + 1e-6)


def _base(roll: Roll, rng: np.random.Generator) -> np.ndarray:
    yy, xx = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    xx, yy = xx + rng.uniform(0, 64), yy + rng.uniform(0, 64)  # each image starts at a different place
    a = np.deg2rad(roll.angle)
    x, y = xx * np.cos(a) - yy * np.sin(a), xx * np.sin(a) + yy * np.cos(a)
    p = roll.period
    if roll.texture == "jersey":  # columns of stacked knit loops
        wale = np.abs(np.sin(np.pi * x / p)) ** 0.7
        course = 0.75 + 0.25 * np.cos(2 * np.pi * y / (0.8 * p) + np.pi * (np.floor(x / p) % 2))
        pattern = wale * course
    elif roll.texture == "plain":  # over-under woven yarns
        pattern = 0.5 + 0.5 * np.tanh(3 * np.sin(2 * np.pi * x / p) * np.sin(2 * np.pi * y / p))
    else:  # twill: diagonal ribs
        pattern = 0.5 + 0.5 * np.tanh(2.5 * np.sin(2 * np.pi * (x + 0.5 * y) / p)) * (
            0.8 + 0.2 * np.cos(2 * np.pi * y / p)
        )
    img = roll.shade + roll.contrast * (pattern - 0.5)
    img += 0.05 * _smooth_noise(rng, 8)  # uneven yarn
    gx, gy = rng.uniform(-1, 1, 2)
    img += 0.06 * (gx * (xx - xx.mean()) + gy * (yy - yy.mean())) / SIZE  # light falls unevenly
    img += rng.normal(0, 0.025, img.shape)  # sensor noise
    return img.astype(np.float32)


def _blob(rng: np.random.Generator, radius: float, roughness: float) -> np.ndarray:
    """An irregular blob mask (0 to 1) of about this radius, somewhere away from the border."""
    cy, cx = rng.uniform(radius + 8, SIZE - radius - 8, 2)
    yy, xx = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    ry, rx = radius * rng.uniform(0.6, 1.4, 2)
    d = ((yy - cy) / ry) ** 2 + ((xx - cx) / rx) ** 2
    edge = 1 + roughness * _smooth_noise(rng, 3)
    return np.clip((edge - d) * 3, 0, 1)


def _defect(img: np.ndarray, kind: str, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    out = img.copy()
    if kind == "hole":
        m = _blob(rng, rng.uniform(4, 13), 0.35)
        out = out * (1 - m) + m * rng.uniform(0.02, 0.1)
    elif kind == "stain":
        m = _blob(rng, rng.uniform(10, 28), 0.25)
        m = cv2.GaussianBlur(m, (0, 0), 3)
        out = out - m * rng.uniform(0.12, 0.25)
    elif kind == "oil_spot":
        m = _blob(rng, rng.uniform(7, 18), 0.4)
        out = out - m * rng.uniform(0.1, 0.18) + m * 0.03 * _smooth_noise(rng, 1)
    elif kind == "slub":
        m = np.zeros_like(img)
        cy, cx = rng.uniform(20, SIZE - 20, 2)
        axes = (int(rng.uniform(6, 14)), int(rng.uniform(2, 4)))
        cv2.ellipse(m, (int(cx), int(cy)), axes, float(rng.choice([0, 90])), 0, 360, 1.0, -1)
        m = cv2.GaussianBlur(m, (0, 0), 1.2)
        out = out + m * rng.uniform(0.2, 0.32)
    else:  # broken_yarn: a run of yarn missing, so the pattern goes flat along a line
        m = np.zeros_like(img)
        length, width = int(rng.uniform(40, 130)), int(rng.uniform(2, 4))
        if rng.random() < 0.5:
            y, x = int(rng.uniform(10, SIZE - 10)), int(rng.uniform(0, SIZE - length))
            m[y : y + width, x : x + length] = 1
        else:
            x, y = int(rng.uniform(10, SIZE - 10)), int(rng.uniform(0, SIZE - length))
            m[y : y + length, x : x + width] = 1
        flat = cv2.GaussianBlur(img, (0, 0), 6)
        out = out * (1 - m) + m * (flat - rng.uniform(0.05, 0.12))
    return out, (m > 0.3).astype(np.uint8)


def _to_png(img: np.ndarray) -> np.ndarray:
    return np.clip(img * 255, 0, 255).astype(np.uint8)


def write_fabric(out: Path, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    images, truth = out / "images", out / "ground_truth"
    (truth / "masks").mkdir(parents=True, exist_ok=True)
    labels, hashes = [], {}
    roll_no = 0
    for split, textures, rolls, good, bad in PLAN:
        (images / split).mkdir(parents=True, exist_ok=True)
        for texture in textures:
            for _ in range(rolls):
                roll_no += 1
                roll = Roll(
                    texture,
                    f"{texture}-r{roll_no:02d}",
                    period=float(rng.uniform(9, 12)),
                    angle=float(rng.uniform(-2, 2)),
                    shade=float(rng.uniform(0.45, 0.6)),
                    contrast=float(rng.uniform(0.35, 0.5)),
                )
                kinds = [None] * good + [DEFECTS[i % len(DEFECTS)] for i in range(bad)]
                rng.shuffle(kinds)  # so a file's number says nothing about its label
                for i, kind in enumerate(kinds, 1):
                    img = _base(roll, rng)
                    mask = np.zeros(img.shape, np.uint8)
                    if kind:
                        img, mask = _defect(img, kind, rng)
                    rel = f"images/{split}/{roll.name}-{i:03d}.png"
                    cv2.imwrite(str(out / rel), _to_png(img))
                    hashes[rel] = hashlib.sha256((out / rel).read_bytes()).hexdigest()
                    entry = {
                        "image": rel,
                        "split": split,
                        "roll": roll.name,
                        "texture": texture,
                        "defect": kind,
                    }
                    if kind:
                        mrel = f"ground_truth/masks/{roll.name}-{i:03d}.png"
                        cv2.imwrite(str(out / mrel), mask * 255)
                        entry |= {"mask": mrel, "defect_pixels": int(mask.sum())}
                    labels.append(entry)
    (truth / "fabric_labels.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in labels), encoding="utf-8"
    )
    counts: dict[str, dict[str, int]] = {}
    for e in labels:
        c = counts.setdefault(e["split"], {"good": 0, "defective": 0})
        c["defective" if e["defect"] else "good"] += 1
    manifest = {
        "generator": "garmentos_demo_data.fabric",
        "version": VERSION,
        "seed": seed,
        "image_size": SIZE,
        "synthetic": True,
        "note": "Generated textures, not photographs. Results on them do not predict results on real fabric.",
        "counts": counts,
        "sha256": hashes,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, default=Path("datasets/synthetic/fabric"))
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    manifest = write_fabric(args.out, args.seed)
    for split, c in manifest["counts"].items():
        print(f"{split:12}{c['good']:>5} good{c['defective']:>5} defective")


if __name__ == "__main__":
    main()
