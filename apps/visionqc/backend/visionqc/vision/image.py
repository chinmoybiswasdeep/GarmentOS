"""Read an image and check that it is fit to inspect, before any model sees it."""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass

# OpenCV's own ceiling, in case a header lies: decoding stops above the same pixel count as the check below.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "40000000")

import cv2  # noqa: E402
import numpy as np

MIN_SIDE = 128
MAX_BYTES = 10 * 1024 * 1024
# A small file can claim a huge picture (a 10 MB PNG of one colour can be 100,000 pixels wide); the size is
# read from the header and refused before anything is decoded.
MAX_SIDE = 10_000
MAX_PIXELS = 40_000_000


class BadImage(ValueError):
    """The file is not an image we can read."""


def declared_size(data: bytes) -> tuple[int, int] | None:
    """Width and height as a PNG or JPEG header states them, without decoding; None if not found."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if data.startswith(b"\xff\xd8"):
        i = 2
        while i + 9 < len(data) and data[i] == 0xFF:
            if data[i + 1] == 0xFF:  # fill byte: any number may precede a marker
                i += 1
                continue
            marker = data[i + 1]
            if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # markers without a length
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">HH", data[i + 5 : i + 9])
                return width, height
            i += 2 + length
    return None


def decode(data: bytes) -> np.ndarray:
    """Grayscale, 0 to 1. Colour is dropped: the fabric checks here look at structure, not shade."""
    if len(data) > MAX_BYTES:
        raise BadImage(f"The image is larger than {MAX_BYTES // 1024 // 1024} MB")
    size = declared_size(data)
    if size is None:  # a size we cannot read first is a size we cannot limit
        raise BadImage("Only PNG and JPEG images whose header states their size can be inspected")
    if max(size) > MAX_SIDE or size[0] * size[1] > MAX_PIXELS:
        raise BadImage(
            f"The image says it is {size[0]} x {size[1]} pixels; the limit is {MAX_SIDE} on a side and "
            f"{MAX_PIXELS // 1_000_000} million in all"
        )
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
