"""TextileFlow's delivery view and replay. The relay itself is tested in apps/factorytrack/tests/test_delivery.py."""

from __future__ import annotations

from sqlalchemy import text

WHY = {"reason": "TextileFlow is back after maintenance"}


def test_delivery_is_shown_to_those_who_may_read_it(as_role, new_order):
    new_order()
    view = as_role("read.only.auditor").get("/api/v1/integration/delivery").json()
    assert view["application"] == "textileflow" and view["metrics"]["pending"] >= 1
    assert as_role("warehouse.operator").get("/api/v1/integration/delivery").status_code == 403


def test_an_administrator_replays_a_dead_event_and_it_is_audited(as_role, new_order, engine):
    new_order()
    with engine.begin() as c:
        event_id = c.execute(text("SELECT event_id FROM outbox_event ORDER BY id DESC LIMIT 1")).scalar()
        c.execute(
            text(
                "UPDATE outbox_event SET attempts = 296, dead_at = now(), last_error = 'visionqc: HTTP 503' WHERE event_id = :e"
            ),
            {"e": event_id},
        )
    [problem] = [
        p
        for p in as_role("factory.owner").get("/api/v1/integration/delivery").json()["problems"]
        if p["event_id"] == event_id
    ]
    assert problem["dead_at"] and problem["last_error"] == "visionqc: HTTP 503"
    assert (
        as_role("factory.owner").post(f"/api/v1/integration/delivery/{event_id}/replay", json=WHY).status_code
        == 403
    )
    r = as_role("administrator").post(f"/api/v1/integration/delivery/{event_id}/replay", json=WHY)
    assert r.status_code == 200, r.text
    again = as_role("administrator").post(f"/api/v1/integration/delivery/{event_id}/replay", json=WHY)
    assert again.status_code == 409 and again.json()["code"] == "not_dead"
    with engine.connect() as c:
        row = c.execute(
            text("SELECT dead_at, attempts FROM outbox_event WHERE event_id = :e"), {"e": event_id}
        ).one()
        audited = c.execute(
            text(
                "SELECT detail->>'last_error' FROM audit_log WHERE action = 'event.replayed' AND entity_id = :e"
            ),
            {"e": event_id},
        ).scalar()
    assert row == (None, 0) and audited == "visionqc: HTTP 503"
