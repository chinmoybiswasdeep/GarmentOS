"""A person of another factory sees none of this factory's inspections: lists are empty, guessed ids are not
found (images included), and figures count nothing."""

from __future__ import annotations

import cv2


def test_another_factory_sees_no_inspection(as_user, fabric):
    image = cv2.imencode(".png", cv2.imread(str(fabric / "images/test/jersey-r17-003.png")))[1].tobytes()
    r = as_user("inspector").post(
        "/api/v1/inspections",
        files={"image": ("roll.png", image, "image/png")},
        data={"station": "FAB-IN-1", "batch_ref": "ROLL-1", "order_ref": "SO-1"},
    )
    assert r.status_code in (200, 201), r.text
    inspection = r.json()["id"]
    other = as_user("reviewer", factory=2)
    assert other.get("/api/v1/inspections").json()["items"] == []
    for path in (
        f"inspections/{inspection}",
        f"inspections/{inspection}/image",
        f"inspections/{inspection}/heatmap",
    ):
        assert other.get(f"/api/v1/{path}").status_code == 404, path
    decided = other.post(
        f"/api/v1/inspections/{inspection}/review",
        json={"disposition": "ACCEPT", "comment": "Guessing an id"},
    )
    assert decided.status_code == 404
    figures = {m["key"]: m["value"] for m in other.get("/api/v1/kpis").json()["metrics"]}
    assert figures == {"qc_rejection_rate": None, "qc_waiting": 0, "qc_stations_down": 0}
    assert other.get("/api/v1/timeline", params={"order": "SO-1", "batches": "ROLL-1"}).json()["events"] == []
    assert other.get("/api/v1/stations").json() == []
