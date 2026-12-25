"""VisionQC's delivery view and replay routes. The shared logic is tested in apps/factorytrack/tests/test_delivery.py."""

from __future__ import annotations

WHY = {"reason": "TextileFlow is back after maintenance"}


def test_delivery_view_and_replay_rights(as_user):
    view = as_user("auditor").get("/api/v1/integration/delivery")
    assert view.status_code == 200 and view.json()["application"] == "visionqc"
    assert set(view.json()["metrics"]) >= {
        "pending",
        "failing",
        "dead",
        "oldest_pending_age_s",
        "lag_median_s",
    }
    assert as_user("inspector").get("/api/v1/integration/delivery").status_code == 403
    unknown = "00000000-0000-0000-0000-000000000000"
    assert (
        as_user("reviewer").post(f"/api/v1/integration/delivery/{unknown}/replay", json=WHY).status_code
        == 403
    )
    assert (
        as_user("admin").post(f"/api/v1/integration/delivery/{unknown}/replay", json=WHY).status_code == 404
    )
