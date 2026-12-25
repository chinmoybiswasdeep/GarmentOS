"""Reinspection, station health from heartbeats, and switching the fitted model (rolling back)."""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import httpx
import pytest

BACKBONE = Path(__file__).resolve().parents[3] / ".tools/models/vision"


def png(fabric, name="images/test/jersey-r17-003.png") -> bytes:
    return cv2.imencode(".png", cv2.imread(str(fabric / name)))[1].tobytes()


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
        q = select(OutboxEvent).where(OutboxEvent.event_type == event_type).order_by(OutboxEvent.id)
        return [e.envelope for e in db.scalars(q)]


def flagged(as_user, fabric, labels, batch_ref="ROLL-9"):
    """A hole image the model did not accept, submitted for a batch."""
    c = as_user("inspector")
    for row in [r for r in labels if r["split"] == "test" and r["defect"] == "hole"]:
        d = submit(c, png(fabric, row["image"]), batch_ref=batch_ref, order_ref="SO-9").json()
        if d["decision"] != "ACCEPT":
            return d | {"image": row["image"]}
    raise AssertionError("no hole was flagged")


def review(as_user, inspection_id, disposition, who="reviewer"):
    return as_user(who).post(
        f"/api/v1/inspections/{inspection_id}/review",
        json={"disposition": disposition, "comment": "Checked it"},
    )


def test_asking_to_look_again_decides_nothing_and_sends_no_event(as_user, fabric, labels, app):
    d = flagged(as_user, fabric, labels)
    r = review(as_user, d["id"], "REINSPECT")
    assert r.status_code == 200, r.text
    assert r.json()["disposition"] == "REINSPECT" and r.json()["can_reinspect"] is True
    assert outbox(app, "quality.review.completed") == []


def test_a_reinspection_links_to_the_earlier_one_and_leaves_it_unchanged(as_user, fabric, labels, app):
    d = flagged(as_user, fabric, labels)
    review(as_user, d["id"], "REJECT")
    before = as_user("reviewer").get(f"/api/v1/inspections/{d['id']}").json()
    # The same roll photographed again: the model flags it again, so a person must decide.
    again = submit(as_user("inspector"), png(fabric, d["image"]), reinspection_of=str(d["id"]))
    assert again.status_code == 201, again.text
    n = again.json()
    # Batch and order come from the earlier inspection when not given.
    assert (n["reinspection_of"], n["batch_ref"], n["order_ref"]) == (d["id"], "ROLL-9", "SO-9")
    after = as_user("reviewer").get(f"/api/v1/inspections/{d['id']}").json()
    assert after["review"] == before["review"] and after["disposition"] == "REJECT"
    assert [x["id"] for x in after["reinspections"]] == [n["id"]]
    assert n["needs_review"]
    assert review(as_user, n["id"], "ACCEPT").status_code == 200
    events = [e["payload"] for e in outbox(app, "quality.review.completed")]
    assert [(e["inspection_id"], e["reinspection_of"], e["disposition"]) for e in events] == [
        (d["id"], None, "REJECT"),
        (n["id"], d["id"], "ACCEPT"),
    ]


def test_only_a_rejected_or_reopened_item_can_be_reinspected(as_user, fabric, labels):
    d = flagged(as_user, fabric, labels)
    c = as_user("inspector")
    r = submit(c, png(fabric), reinspection_of=str(d["id"]))
    assert (r.status_code, r.json()["code"]) == (409, "not_reinspectable")  # still waiting for review
    review(as_user, d["id"], "REINSPECT")
    r = submit(c, png(fabric), reinspection_of=str(d["id"]), batch_ref="ROLL-OTHER")
    assert (r.status_code, r.json()["code"]) == (422, "other_batch")
    r = submit(c, png(fabric), reinspection_of="999999")
    assert r.status_code == 404


def test_recapture_stays_for_unusable_images(as_user, fabric, labels):
    d = flagged(as_user, fabric, labels)
    r = review(as_user, d["id"], "RECAPTURE")
    assert r.status_code == 422 and "look again" in r.json()["message"]


def test_station_health_follows_heartbeats(as_user, app):
    from sqlalchemy import text
    from visionqc.db import get_engine

    def replay_health():
        [st] = [s for s in as_user("auditor").get("/api/v1/stations").json() if s["code"] == "FAB-IN-1"]
        return {d["kind"]: d["health"] for d in st["devices"]}

    assert replay_health()["REPLAY"] == "NEVER_SEEN"
    assert replay_health().get("UPLOAD", None) is None  # a browser upload has no health
    r = as_user("inspector").post("/api/v1/stations/FAB-IN-1/heartbeat", json={"source": "REPLAY"})
    assert r.status_code == 200 and r.json()["health"] == "ONLINE"
    assert replay_health()["REPLAY"] == "ONLINE"
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE device SET last_seen_at = now() - interval '10 minutes' WHERE kind = 'REPLAY'")
        )
    assert replay_health()["REPLAY"] == "OFFLINE"
    assert as_user("auditor").post("/api/v1/stations/FAB-IN-1/heartbeat", json={}).status_code == 403
    r = as_user("inspector").post("/api/v1/stations/FAB-IN-1/heartbeat", json={"source": "UPLOAD"})
    assert (r.status_code, r.json()["code"]) == (422, "bad_source")
    assert as_user("inspector").post("/api/v1/stations/NOPE/heartbeat", json={}).status_code == 404


def test_the_replay_client_sends_heartbeats():
    from visionqc.replay import heartbeat

    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.read()))
        return httpx.Response(200, json={})

    assert heartbeat(httpx.Client(transport=httpx.MockTransport(handle)), "http://api", "FAB-IN-1") is True
    assert seen == [("/api/v1/stations/FAB-IN-1/heartbeat", b'{"source":"REPLAY"}')]

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert heartbeat(httpx.Client(transport=httpx.MockTransport(down)), "http://api", "FAB-IN-1") is False


@pytest.fixture
def two_models(app, models_dir, fabric, tmp_path, monkeypatch):
    """A copy of the session's model folder with a second fitted version, which becomes current."""
    from visionqc import config, services
    from visionqc.vision.inspector import fit

    folder = tmp_path / "models"
    shutil.copytree(models_dir, folder)
    first = (folder / "current").read_text().strip()
    fit(fabric, BACKBONE, folder, train_limit=24, bank_size=200)
    second = (folder / "current").read_text().strip()
    assert first != second
    monkeypatch.setenv("VISIONQC_MODEL_DIR", str(folder))
    config.get_settings.cache_clear()
    services._inspector = None
    return folder, first, second


def test_an_administrator_rolls_back_the_model_and_old_inspections_keep_theirs(
    two_models, as_user, fabric, sql_audit
):
    folder, first, second = two_models
    c = as_user("inspector")
    scored_new = submit(c, png(fabric)).json()
    assert scored_new["model_version"] == second
    listed = as_user("auditor").get("/api/v1/models").json()
    assert listed["current"] == second and {v["version"] for v in listed["versions"]} == {first, second}
    body = {"version": first, "reason": "Second fit sends too many good rolls to review"}
    assert (
        as_user("reviewer").post("/api/v1/models/current", json=body).status_code == 403
    )  # owner, not admin
    r = as_user("admin").post("/api/v1/models/current", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["current"] == first and (folder / "current").read_text().strip() == first
    assert submit(c, png(fabric, "images/test/plain-r20-001.png")).json()["model_version"] == first
    assert c.get(f"/api/v1/inspections/{scored_new['id']}").json()["model_version"] == second
    counts = {
        v["version"]: v["inspections"] for v in as_user("auditor").get("/api/v1/models").json()["versions"]
    }
    assert counts == {first: 1, second: 1}
    assert sql_audit("model.switched") == [{"previous": second, "reason": body["reason"]}]


def test_a_missing_broken_or_current_version_is_refused_and_nothing_changes(two_models, as_user):
    folder, first, second = two_models
    admin = as_user("admin")
    r = admin.post("/api/v1/models/current", json={"version": second, "reason": "Just checking"})
    assert (r.status_code, r.json()["code"]) == (409, "already_current")
    r = admin.post(
        "/api/v1/models/current", json={"version": "patchcore-r18-0000000000", "reason": "Old one"}
    )
    assert r.status_code == 404
    (folder / first / "bank.npy").unlink(missing_ok=True)
    for f in (folder / first).glob("*.np*"):
        f.unlink()
    r = admin.post("/api/v1/models/current", json={"version": first, "reason": "Roll back"})
    assert (r.status_code, r.json()["code"]) == (422, "model_broken")
    r = admin.post("/api/v1/models/current", json={"version": "../etc", "reason": "Roll back"})
    assert r.status_code == 422
    assert (folder / "current").read_text().strip() == second


def test_the_reconciliation_source_lists_every_persons_decision(as_user, fabric, labels):
    d = flagged(as_user, fabric, labels)
    assert review(as_user, d["id"], "REJECT").status_code == 200
    src = as_user("auditor").get("/api/v1/reconciliation/source")
    assert src.status_code == 200, src.text
    [row] = [r for r in src.json()["reviews"] if r["inspection_id"] == d["id"]]
    assert (row["disposition"], row["batch_ref"], row["reinspection_of"]) == ("REJECT", d["batch_ref"], None)
    for who in ("inspector", "merchandiser", "finance"):
        assert as_user(who).get("/api/v1/reconciliation/source").status_code == 403
