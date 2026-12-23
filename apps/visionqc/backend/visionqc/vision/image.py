"""Read an image and check that it is fit to inspect, before any model sees it."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

MIN_SIDE = 128
MAX_BYTES = 10 * 1024 * 1024


class BadImage(ValueError):
    """The file is not an image we can read."""


def decode(data: bytes) -> np.ndarray:
    """Grayscale, 0 to 1. Colour is dropped: the fabric checks here look at structure, not shade."""
    if len(data) > MAX_BYTES:
        raise BadImage(f"The image is larger than {MAX_BYTES // 1024 // 1024} MB")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise BadImage("The file is not a PNG, JPEG or other image that can be read")
    return img.astype(np.float32) / 255


def sharpness(img: np.ndarray) -> float:
    """Variance of the Laplacian: low when the image is out of focus or smeared by motion."""
    return float(cv2.Laplacian(img, cv2.CV_32F).var())


@dataclass(frozen=True)
class QualityLimits:
    """Set when a model is fitted, from its training images, so they describe that camera and fabric."""

    min_sharpness: float
    min_brightness: float = 0.12
    max_brightness: float = 0.88
    min_contrast: float = 0.03


def quality_problems(img: np.ndarray, limits: QualityLimits) -> list[str]:
    problems = []
    if min(img.shape) < MIN_SIDE:
        problems.append(f"Smaller than {MIN_SIDE} pixels on a side")
    mean, std = float(img.mean()), float(img.std())
    if mean < limits.min_brightness:
        problems.append("Too dark")
    if mean > limits.max_brightness:
        problems.append("Too bright")
    if std < limits.min_contrast:
        problems.append("No visible texture (blank or covered lens)")
    if sharpness(img) < limits.min_sharpness:
        problems.append("Out of focus or blurred")
    return problems
