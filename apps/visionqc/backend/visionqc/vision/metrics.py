"""Detection measures, in plain NumPy so their arithmetic can be read and tested."""

from __future__ import annotations

import numpy as np


def auroc(scores, labels) -> float:
    """Chance that a random defective image scores above a random good one (ties count half)."""
    s, y = np.asarray(scores, float), np.asarray(labels, int)
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return float("nan")
    order = np.argsort(np.concatenate([pos, neg]), kind="mergesort")
    ranks = np.empty(len(order))
    values = np.concatenate([pos, neg])[order]
    i = 0
    while i < len(values):  # average ranks over ties
        j = i
        while j + 1 < len(values) and values[j + 1] == values[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def average_precision(scores, labels) -> float:
    """Area under the precision-recall curve, as the mean precision at each defective image."""
    s, y = np.asarray(scores, float), np.asarray(labels, int)
    if not y.sum():
        return float("nan")
    y = y[np.argsort(-s, kind="mergesort")]
    hits = np.cumsum(y)
    return float((hits / np.arange(1, len(y) + 1))[y == 1].mean())


def percentile(values, q: float) -> float:
    return float(np.percentile(np.asarray(values, float), q)) if len(values) else float("nan")
