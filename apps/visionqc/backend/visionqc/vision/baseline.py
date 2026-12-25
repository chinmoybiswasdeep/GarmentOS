"""Image-processing baseline: flag places whose local brightness or texture strength is unusual.

No learning beyond means and spreads from good images. Light that falls unevenly is removed first
with a wide blur; then each pixel's neighbourhood mean and standard deviation are compared, as
z-scores, with the same statistics over the training images. The anomaly map is the larger of
the two z-scores, and the image score is its maximum.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

WINDOW = 15  # about one and a half yarn periods at the demo's scale


def _local(img: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    flat = img - cv2.GaussianBlur(img, (0, 0), 40) + img.mean()
    mean = cv2.blur(flat, (WINDOW, WINDOW))
    sq = cv2.blur(flat * flat, (WINDOW, WINDOW))
    return mean, np.sqrt(np.maximum(sq - mean * mean, 0))


@dataclass
class Baseline:
    mean_mu: float
    mean_sd: float
    std_mu: float
    std_sd: float

    @classmethod
    def fit(cls, images: list[np.ndarray]) -> Baseline:
        means, stds = zip(*(_local(i) for i in images), strict=True)
        m, s = np.stack(means), np.stack(stds)
        return cls(float(m.mean()), float(m.std()), float(s.mean()), float(s.std()))

    def anomaly_map(self, img: np.ndarray) -> np.ndarray:
        mean, std = _local(img)
        z = np.maximum(np.abs(mean - self.mean_mu) / self.mean_sd, np.abs(std - self.std_mu) / self.std_sd)
        return cv2.GaussianBlur(z, (0, 0), 2)

    def score(self, img: np.ndarray) -> tuple[float, np.ndarray]:
        amap = self.anomaly_map(img)
        return float(amap.max()), amap

    def to_dict(self) -> dict:
        return self.__dict__.copy()
