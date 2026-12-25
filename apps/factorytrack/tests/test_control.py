"""What the Control Tower reads from FactoryTrack: key figures that say what they count, and the floor history
of an order's or a batch's labels."""

from __future__ import annotations

from garmentos_contracts.events import QualityReviewCompleted


def register(as_user, code, order_ref):
    r = as_user("logistics").post(
        "/api/v1/batches",
        json={
            "code": code,
            "description": "Single jersey, black",
            "quantity": "20",
            "uom": "KG",
            "station": "QC",
            "order_ref": order_ref,
        },
    )
    assert r.status_code == 201, r.text


def reject(deliver, inspection_id, batch_ref, order_ref):
    review = QualityReviewCompleted(
        inspection_id=inspection_id,
        batch_ref=batch_ref,
        order_ref=order_ref,
        model_decision="MANUAL_REVIEW",
        disposition="REJECT",
        reviewer_id=7,
        model_version="patchcore-test",
    )
    assert deliver("visionqc", "quality.review.completed", review).json()["outcome"] == "APPLIED"


def figures(client) -> dict:
    body = client.get("/api/v1/kpis").json()
    assert body["application"] == "factorytrack" and body["as_of"] and body["mode"]
    for m in body["metrics"]:
        assert m["definition"] and m["calculation"] and m["source"] and m["time_range"] and m["drilldown"]
    return {m["key"]: m for m in body["metrics"]}


def test_a_rejection_shows_in_the_batches_on_hold(as_user, deliver):
    before = figures(as_user("auditor"))
    register(as_user, "ROLL-78001", "SO-7800")
    reject(deliver, 61, "ROLL-78001", "SO-7800")
    after = figures(as_user("auditor"))
    assert after["batches_on_hold"]["value"] == before["batches_on_hold"]["value"] + 1
    assert after["floor_alerts"]["value"] >= before["floor_alerts"]["value"]
    assert after["readers_down"]["detail"].startswith("of ")


def test_the_timeline_of_an_order_and_of_a_batch(as_user, deliver):
    register(as_user, "ROLL-78002", "SO-7801")
    register(as_user, "ROLL-78003", "SO-7801")
    reject(deliver, 62, "ROLL-78002", "SO-7801")
    by_order = as_user("merchandiser").get("/api/v1/timeline", params={"order": "SO-7801"}).json()
    assert sorted(b["code"] for b in by_order["batches"]) == ["ROLL-78002", "ROLL-78003"]
    kinds = [(e["entity"], e["kind"]) for e in by_order["events"]]
    assert ("ROLL-78002", "registered") in kinds and ("ROLL-78002", "quarantined") in kinds
    assert ("ROLL-78003", "registered") in kinds and ("ROLL-78003", "quarantined") not in kinds
    one = as_user("merchandiser").get("/api/v1/timeline", params={"batch": "roll-78002"}).json()
    assert [b["code"] for b in one["batches"]] == ["ROLL-78002"]
    assert {e["entity"] for e in one["events"]} == {"ROLL-78002"}
    nothing = as_user("merchandiser").get("/api/v1/timeline", params={"batch": "ROLL-NONE"}).json()
    assert nothing["batches"] == [] and nothing["events"] == []
