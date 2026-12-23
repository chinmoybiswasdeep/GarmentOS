"""PatchCore anomaly detection (Roth et al., "Towards Total Recall in Industrial Anomaly Detection", 2022).

Fitting: features from layers 2 and 3 of an ImageNet ResNet-18 (not retrained) are averaged over
3x3 neighbourhoods and joined, one 384-number vector per 8x8-pixel patch of a 224x224 image. All
patches from good training images go into a memory bank, thinned by greedy coreset selection.

Scoring: each patch of a new image is compared with its nearest neighbour in the bank. The anomaly
map is that distance per patch, enlarged to the image and smoothed; the image score is its maximum.
The paper's re-weighting of the image score is left out.

The backbone runs in ONNX Runtime on the CPU. Nothing here is a stand-in: if the backbone file is
missing, loading fails and inspection says so.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

LAYERS = ("resnetv15_stage2_activation1", "resnetv15_stage3_activation1")
INPUT = 224
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


class ModelMissing(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def feature_extractor(backbone: Path, out: Path) -> Path:
    """Cut the classifier off the backbone so it returns the two feature maps PatchCore uses."""
    import onnx.utils

    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        # The checker rejects this older format (weights listed as inputs); ONNX Runtime loads it, and
        # tests compare the cut graph with the full one.
        onnx.utils.extract_model(str(backbone), str(out), ["data"], list(LAYERS), check_model=False)
    return out


class Features:
    """Patch features. With tiles=2 the image is enlarged to 448 pixels and cut into 2x2 tiles of 224,
    so each patch covers half as many original pixels: finer, at four times the work."""

    def __init__(self, extractor: Path, tiles: int = 1):
        import onnxruntime as ort

        if not extractor.exists():
            raise ModelMissing(f"Backbone features file {extractor} is missing. Fit the model first")
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(extractor), options, providers=["CPUExecutionProvider"])
        self.tiles = tiles

    def prepare(self, img: np.ndarray) -> list[np.ndarray]:
        side = INPUT * self.tiles
        x = cv2.resize(
            img, (side, side), interpolation=cv2.INTER_AREA if img.shape[0] > side else cv2.INTER_LINEAR
        )
        x = ((np.repeat(x[..., None], 3, axis=2) - MEAN) / STD).transpose(2, 0, 1).astype(np.float32)
        return [
            x[:, r * INPUT : (r + 1) * INPUT, c * INPUT : (c + 1) * INPUT]
            for r in range(self.tiles)
            for c in range(self.tiles)
        ]

    def __call__(self, images: list[np.ndarray]) -> np.ndarray:
        """(images, 28 * tiles, 28 * tiles, 384) patch features."""
        batch = np.stack([t for i in images for t in self.prepare(i)])
        l2, l3 = self.session.run(list(LAYERS), {"data": batch})
        side = l2.shape[-1]
        maps = []
        for f in (l2, l3):
            f = np.stack([np.stack([cv2.blur(c, (3, 3)) for c in img]) for img in f])  # 3x3 neighbourhood
            if f.shape[-1] != side:
                f = np.stack([np.stack([cv2.resize(c, (side, side)) for c in img]) for img in f])
            maps.append(f)
        per_tile = np.concatenate(maps, axis=1).transpose(0, 2, 3, 1)  # (images * tiles^2, side, side, 384)
        t = self.tiles
        grid = per_tile.reshape(len(images), t, t, side, side, -1)
        return grid.transpose(0, 1, 3, 2, 4, 5).reshape(len(images), t * side, t * side, -1)


def coreset(features: np.ndarray, n: int, seed: int = 0) -> np.ndarray:
    """Greedy k-centre selection on a random 128-dimension projection, as in the paper."""
    rng = np.random.default_rng(seed)
    projected = features @ rng.normal(size=(features.shape[1], 128)).astype(np.float32)
    chosen = [int(rng.integers(len(features)))]
    nearest = np.linalg.norm(projected - projected[chosen[0]], axis=1)
    for _ in range(n - 1):
        i = int(nearest.argmax())
        chosen.append(i)
        nearest = np.minimum(nearest, np.linalg.norm(projected - projected[i], axis=1))
    return np.array(chosen)


@dataclass
class PatchCore:
    bank: np.ndarray
    features: Features

    @classmethod
    def fit(
        cls,
        images: list[np.ndarray],
        extractor: Path,
        *,
        tiles: int = 1,
        bank_size: int = 2000,
        max_patches: int = 100_000,
        batch: int = 8,
        seed: int = 0,
    ) -> tuple[PatchCore, dict]:
        started = time.perf_counter()
        feats = Features(extractor, tiles)
        patches = np.concatenate(
            [feats(images[i : i + batch]).reshape(-1, 384) for i in range(0, len(images), batch)]
        )
        total = len(patches)
        if total > max_patches:  # a random sample first, to bound memory and fitting time
            patches = patches[np.random.default_rng(seed).choice(total, max_patches, replace=False)]
        bank = patches[coreset(patches, min(bank_size, len(patches)), seed)]
        info = {
            "tiles": tiles,
            "patches": total,
            "sampled": len(patches),
            "bank": len(bank),
            "fit_seconds": round(time.perf_counter() - started, 1),
        }
        return cls(bank, feats), info

    def anomaly_maps(self, images: list[np.ndarray]) -> np.ndarray:
        f = self.features(images)
        n, side = f.shape[0], f.shape[1]
        flat = f.reshape(-1, 384)
        # squared distances via |a|^2 - 2ab + |b|^2, in blocks to bound memory
        b2 = (self.bank**2).sum(1)
        out = np.empty(len(flat), np.float32)
        for s in range(0, len(flat), 4096):
            a = flat[s : s + 4096]
            d = (a**2).sum(1)[:, None] - 2 * a @ self.bank.T + b2[None, :]
            out[s : s + 4096] = np.sqrt(np.maximum(d.min(1), 0))
        return out.reshape(n, side, side)

    def score(self, img: np.ndarray) -> tuple[float, np.ndarray]:
        patch_map = self.anomaly_maps([img])[0]
        amap = cv2.GaussianBlur(cv2.resize(patch_map, img.shape[::-1]), (0, 0), 4)
        return float(patch_map.max()), amap

    def save(self, folder: Path, meta: dict) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        np.save(folder / "memory_bank.npy", self.bank)
        (folder / "model.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, folder: Path, extractor: Path, tiles: int) -> PatchCore:
        if not (folder / "memory_bank.npy").exists():
            raise ModelMissing(f"No fitted model in {folder}. Run `make fit-vision`")
        return cls(np.load(folder / "memory_bank.npy"), Features(extractor, tiles))
