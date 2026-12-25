"""Turn an anomaly score into a recommended disposition. The score is the model's; the disposition is
the business's, and REJECT only proposes: a person confirms it before anything is quarantined.

Thresholds come from the validation split, never the test split:
  review_from  the score at which the target share of validation defects is caught (sent to review
               or proposed for rejection)
  reject_from  just above the highest score of any good validation image, so no good validation image
               is proposed for rejection

The model gives one number, not a defect type, so no defect type is ever reported from it.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

ACCEPT, REVIEW, REJECT = "ACCEPT", "MANUAL_REVIEW", "REJECT"


@dataclass(frozen=True)
class Policy:
    review_from: float
    reject_from: float
    target_recall: float

    def decide(self, score: float) -> str:
        if score >= self.reject_from:
            return REJECT
        return REVIEW if score >= self.review_from else ACCEPT

    @classmethod
    def calibrate(cls, good: list[float], defective: list[float], target_recall: float = 0.95) -> Policy:
        ranked = sorted(defective)
        may_miss = math.floor(len(ranked) * (1 - target_recall) + 1e-9)  # defects allowed below the line
        review_from = float(ranked[may_miss])
        reject_from = max(float(max(good)) * 1.0001, review_from)
        return cls(round(review_from, 6), round(reject_from, 6), target_recall)

    def to_dict(self) -> dict:
        return asdict(self)
