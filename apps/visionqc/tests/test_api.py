"""The inspection API on a real database and a real fitted model."""

from __future__ import annotations

import cv2
import numpy as np


def png(fabric, name="images/test/jersey-r17-003.png", blur=0.0) -> bytes:
    img = cv2.imread(str(fabric / name))
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    return cv2.imencode(".png", img)[1].tobytes()


def submit(client, data, **form):
    return client.post(
        "/api/v1/inspections",
        files={"image": ("roll.png", data, "image/png")},
        data={"station": "FAB-IN-1", **form},
    )


def outbox(app, event_type):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from visionqc.db import get_engine
    from visionqc.models import OutboxEvent

    with Session(get_engine()) as db:
        return [
            e.envelope for e in db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == event_type))
        ]


def test_inspect_store_and_read_back(as_user, fabric, app):
    c = as_user("inspector")
    r = submit(c, png(fabric), batch_ref="ROLL-1", order_ref="SO-1")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "SCORED" and d["score"] > 0 and d["model_version"].startswith("patchcore-r18-")
    assert d["decision"] in ("ACCEPT", "MANUAL_REVIEW", "REJECT")
    assert c.get(f"/api/v1/inspections/{d['id']}/image").content == png(fabric)
    assert c.get(f"/api/v1/inspections/{d['id']}/heatmap").headers["content-type"] == "image/png"
    listed = c.get("/api/v1/inspections?q=ROLL-1").json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == d["id"]
    [event] = outbox(app, "quality.inspection.completed")
    assert event["payload"]["inspection_id"] == d["id"] and event["payload"]["batch_ref"] == "ROLL-1"
    assert event["producer"] == "visionqc"


def test_resending_with_the_same_key_does_not_inspect_twice(as_user, fabric, app):
    c = as_user("inspector")
    first = submit(c, png(fabric), idempotency_key="cam-1-000042")
    again = submit(c, png(fabric), idempotency_key="cam-1-000042")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["id"] == first.json()["id"]
    assert c.get("/api/v1/inspections").json()["total"] == 1
    assert len(outbox(app, "quality.inspection.completed")) == 1


def test_a_blurred_capture_is_unusable_and_can_only_be_recaptured(as_user, fabric):
    c = as_user("inspector")
    d = submit(c, png(fabric, blur=3)).json()
    assert d["status"] == "UNUSABLE" and d["score"] is None and d["needs_review"]
    r = as_user("reviewer").post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "ACCEPT", "comment": "Looks fine"}
    )
    assert r.status_code == 422 and r.json()["code"] == "unusable"
    r = as_user("reviewer").post(
        f"/api/v1/inspections/{d['id']}/review",
        json={"disposition": "RECAPTURE", "comment": "Refocus the camera"},
    )
    assert r.status_code == 200 and r.json()["disposition"] == "RECAPTURE"


def _flagged(as_user, fabric, labels):
    """Submit defective test images until the model flags one (holes are flagged reliably)."""
    c = as_user("inspector")
    for row in [r for r in labels if r["split"] == "test" and r["defect"] == "hole"]:
        d = submit(c, png(fabric, row["image"])).json()
        if d["decision"] != "ACCEPT":
            return d
    raise AssertionError("no hole was flagged")


def test_review_records_the_person_beside_the_model(as_user, fabric, labels, app):
    d = _flagged(as_user, fabric, labels)
    reviewer = as_user("reviewer")
    r = reviewer.post(
        f"/api/v1/inspections/{d['id']}/review",
        json={"disposition": "REJECT", "comment": "Hole near the selvedge"},
    )
    assert r.status_code == 200, r.text
    review = r.json()["review"]
    assert review["model_decision"] == d["decision"] and review["disposition"] == "REJECT"
    assert review["reviewer"] == "Factory Owner" and review["comment"] == "Hole near the selvedge"
    again = reviewer.post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "ACCEPT", "comment": "Changed my mind"}
    )
    assert again.status_code == 409
    [event] = outbox(app, "quality.review.completed")
    assert event["payload"]["disposition"] == "REJECT" and event["payload"]["reviewer_id"] == 8
    s = reviewer.get("/api/v1/summary").json()
    assert s["reviewed"] == 1 and s["awaiting_review"] == s["inspections"] - 1 - s["by_decision"].get(
        "ACCEPT", 0
    )


def test_the_submitter_cannot_confirm_a_rejection(as_user, fabric, labels):
    d = _flagged(as_user, fabric, labels)
    r = as_user("inspector").post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "REJECT", "comment": "My own image"}
    )
    assert r.status_code == 403 and r.json()["code"] == "own_submission"
    r = as_user("inspector").post(
        f"/api/v1/inspections/{d['id']}/review",
        json={"disposition": "REPAIR_RECOMMENDED", "comment": "Darn the hole"},
    )
    if d["decision"] == "REJECT":  # the model proposed rejection: the submitter may not overturn it either
        assert r.status_code == 403 and r.json()["code"] == "own_submission"
    else:  # sent to a person: the submitter may accept or recommend repair, never reject
        assert r.status_code == 200


def test_the_submitter_cannot_overturn_a_proposed_rejection(as_user, fabric, labels):
    c = as_user("inspector")
    proposed = None
    for row in [r for r in labels if r["split"] == "test" and r["defect"] != "none"]:
        d = submit(c, png(fabric, row["image"])).json()
        if d["decision"] == "REJECT":
            proposed = d
            break
    assert proposed, "no test image was proposed for rejection"
    view = c.get(f"/api/v1/inspections/{proposed['id']}").json()
    assert view["can_review"] is False and "someone else must decide" in view["blocked_reason"]
    for disposition in ("ACCEPT", "REPAIR_RECOMMENDED"):
        r = c.post(
            f"/api/v1/inspections/{proposed['id']}/review",
            json={"disposition": disposition, "comment": "Looks fine to me"},
        )
        assert r.status_code == 403 and r.json()["code"] == "own_submission"
    r = as_user("reviewer").post(
        f"/api/v1/inspections/{proposed['id']}/review",
        json={"disposition": "ACCEPT", "comment": "Checked the roll: a crease, not a hole"},
    )
    assert r.status_code == 200


def test_roles(as_user, fabric):
    assert submit(as_user("merchandiser"), png(fabric)).status_code == 403
    assert as_user("merchandiser").get("/api/v1/inspections").status_code == 200
    assert as_user("finance").get("/api/v1/inspections").status_code == 403
    d = submit(as_user("inspector"), png(fabric)).json()
    r = as_user("merchandiser").post(
        f"/api/v1/inspections/{d['id']}/review", json={"disposition": "ACCEPT", "comment": "Fine by me"}
    )
    assert r.status_code == 403


def test_not_an_image_and_unknown_station(as_user):
    c = as_user("inspector")
    r = c.post(
        "/api/v1/inspections", files={"image": ("x.png", b"hello", "image/png")}, data={"station": "FAB-IN-1"}
    )
    assert r.status_code == 422 and r.json()["code"] == "bad_image"
    r = c.post(
        "/api/v1/inspections",
        files={"image": ("x.png", np.zeros(4).tobytes(), "image/png")},
        data={"station": "NOPE"},
    )
    assert r.status_code in (404, 422)


def test_model_page_data(as_user):
    m = as_user("merchandiser").get("/api/v1/model").json()
    assert m["algorithm"].startswith("PatchCore") and m["dataset"]["synthetic"] is True
    assert m["backbone"]["license"] == "Apache-2.0"


def test_no_model_says_so(as_user, monkeypatch, tmp_path, fabric):
    from visionqc import config, services

    monkeypatch.setenv("VISIONQC_MODEL_DIR", str(tmp_path / "empty"))
    config.get_settings.cache_clear()
    services._inspector = None
    r = submit(as_user("inspector"), png(fabric))
    assert r.status_code == 503 and r.json()["code"] == "model_missing"


def test_forms_from_other_sites_are_refused(app):
    from fastapi.testclient import TestClient

    r = TestClient(app).post("/api/v1/inspections", data={"station": "FAB-IN-1"})
    assert r.status_code == 403 and r.json()["code"] == "missing_header"
