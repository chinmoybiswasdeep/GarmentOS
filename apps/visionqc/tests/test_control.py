"""What the Control Tower reads from VisionQC: key figures that say what they count, and the inspections of an
order or batch in time order."""

from __future__ import annotations

import cv2


def png(fabric, name) -> bytes:
    return cv2.imencode(".png", cv2.imread(str(fabric / name)))[1].tobytes()


def flagged(as_user, fabric, labels, **form):
    """Submit hole images until the model flags one, as test_api does."""
    c = as_user("inspector")
    for row in [r for r in labels if r["split"] == "test" and r["defect"] == "hole"]:
        r = c.post(
            "/api/v1/inspections",
            files={"image": ("roll.png", png(fabric, row["image"]), "image/png")},
            data={"station": "FAB-IN-1", **form},
        )
        assert r.status_code in (200, 201), r.text
        if r.json()["decision"] != "ACCEPT":
            return r.json()
    raise AssertionError("no hole was flagged")


def figures(client) -> dict:
    body = client.get("/api/v1/kpis").json()
    assert body["application"] == "visionqc" and body["as_of"] and body["mode"]
    for m in body["metrics"]:
        assert m["definition"] and m["calculation"] and m["source"] and m["time_range"] and m["drilldown"]
    return {m["key"]: m for m in body["metrics"]}


def test_key_figures_count_waiting_inspections_and_rejections(as_user, fabric, labels):
    before = figures(as_user("auditor"))
    # With no review in the window there is no rate, not a rate of zero.
    assert before["qc_rejection_rate"]["value"] is None
    assert before["qc_rejection_rate"]["detail"] == "No review in 30 days"
    d = flagged(as_user, fabric, labels, batch_ref="ROLL-77001", order_ref="SO-7700")
    assert figures(as_user("auditor"))["qc_waiting"]["value"] == before["qc_waiting"]["value"] + 1
    r = as_user("reviewer").post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "REJECT", "comment": "Hole at 2 m"}
    )
    assert r.status_code == 200, r.text
    after = figures(as_user("auditor"))
    assert after["qc_waiting"]["value"] == before["qc_waiting"]["value"]
    assert after["qc_rejection_rate"]["value"] == 100.0 and after["qc_rejection_rate"]["detail"] == "1 judged"


def test_the_timeline_lists_inspections_and_reviews_of_an_order_or_its_batches(as_user, fabric, labels):
    d = flagged(as_user, fabric, labels, batch_ref="roll-77002", order_ref="SO-7701")
    as_user("reviewer").post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "REJECT", "comment": "Hole at 3 m"}
    )
    by_order = as_user("merchandiser").get("/api/v1/timeline", params={"order": "SO-7701"}).json()["events"]
    assert [e["kind"] for e in by_order] == ["inspection", "review"]
    assert by_order[1]["text"].endswith("decided reject on inspection " + str(d["id"]) + ": Hole at 3 m")
    assert all(e["link"] == f"/quality/{d['id']}" for e in by_order)
    # Batch codes match whatever case the camera station sent.
    by_batch = as_user("merchandiser").get("/api/v1/timeline", params={"batches": "ROLL-77002,ROLL-0"}).json()
    assert len(by_batch["events"]) == 2
    assert as_user("merchandiser").get("/api/v1/timeline").json()["events"] == []
