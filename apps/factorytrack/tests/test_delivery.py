"""Event delivery: jittered retries, dead letters, an administrator's replay, and the delivery metrics.

The relay and the database are real; only the consumer's HTTP replies are replaced.
"""

from __future__ import annotations

import httpx
import pytest
from garmentos_integration.relay import JITTER, MAX_ATTEMPTS, backoff_s, relay_once

WHY = {"reason": "TextileFlow is back after maintenance"}

EVENT_SECRET = "test-event-secret"
ROLL = {"code": "ROLL-88001", "description": "Rib", "quantity": "4", "uom": "KG", "station": "WH-RAW"}


@pytest.fixture
def relay(app, monkeypatch):
    """relay(status) -> one relay pass in which TextileFlow answers with that HTTP status."""
    from factorytrack.db import get_engine
    from factorytrack.models import OutboxEvent

    monkeypatch.setenv("GARMENTOS_TEXTILEFLOW_URL", "http://textileflow.test")

    def run(status: int) -> dict:
        def answer(request: httpx.Request) -> httpx.Response:
            return httpx.Response(status, text="down" if status >= 400 else "{}")

        with httpx.Client(transport=httpx.MockTransport(answer)) as client:
            return relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)

    return run


@pytest.fixture
def dead(as_user, sql, relay):
    """A registration event the relay gave up on; returns its event id."""
    assert as_user("logistics").post("/api/v1/batches", json=ROLL).status_code == 201
    sql(
        "UPDATE outbox_event SET published_at = now() WHERE envelope->'payload'->>'batch_code' <> 'ROLL-88001'"
    )
    relay(503)
    sql(
        "UPDATE outbox_event SET attempts = :n, last_attempt_at = now() - interval '1 day'",
        n=MAX_ATTEMPTS - 1,
    )
    assert relay(503)["dead"] == 1
    [(event_id,)] = sql("SELECT event_id FROM outbox_event WHERE dead_at IS NOT NULL")
    return event_id


def test_each_event_waits_a_little_longer_than_the_backoff_and_always_the_same_amount():
    waits = [backoff_s(1, row_id) for row_id in range(1, 201)]
    assert all(2 <= w <= 2 * (1 + JITTER) for w in waits)
    assert len({round(w, 6) for w in waits}) > 150  # spread, not bunched
    assert backoff_s(1, 42) == backoff_s(1, 42)
    assert backoff_s(20, 42) == pytest.approx(300 * (1 + (42 * 7919 % 1000) * JITTER / 1000))


def test_the_relay_waits_the_jittered_backoff_before_trying_again(as_user, sql, relay):
    assert as_user("logistics").post("/api/v1/batches", json=ROLL).status_code == 201
    sql(
        "UPDATE outbox_event SET published_at = now() WHERE envelope->'payload'->>'batch_code' <> 'ROLL-88001'"
    )
    assert relay(503)["failed"] == 1
    [(row_id,)] = sql("SELECT id FROM outbox_event WHERE published_at IS NULL")
    wait = backoff_s(1, row_id)
    sql(
        "UPDATE outbox_event SET last_attempt_at = now() - make_interval(secs => :s) WHERE id = :i",
        s=wait - 0.3,
        i=row_id,
    )
    assert relay(503) == {"published": 0, "failed": 0, "dead": 0}
    sql(
        "UPDATE outbox_event SET last_attempt_at = now() - make_interval(secs => :s) WHERE id = :i",
        s=wait + 0.3,
        i=row_id,
    )
    assert relay(503)["failed"] == 1


def test_a_dead_event_is_listed_with_its_error_and_counted(as_user, dead):
    view = as_user("auditor").get("/api/v1/integration/delivery").json()
    assert view["application"] == "factorytrack"
    assert view["metrics"]["dead"] == 1 and view["metrics"]["pending"] == 0
    [problem] = view["problems"]
    assert problem["event_id"] == dead and problem["event_type"] == "material.received"
    assert problem["last_error"] == "textileflow: HTTP 503 down" and problem["attempts"] == MAX_ATTEMPTS


def test_only_an_administrator_replays_and_the_replay_is_audited(as_user, sql, relay, dead):
    for who in ("auditor", "owner", "logistics"):
        assert as_user(who).post(f"/api/v1/integration/delivery/{dead}/replay", json=WHY).status_code == 403
    assert as_user("logistics").get("/api/v1/integration/delivery").status_code == 403
    r = as_user("admin").post(f"/api/v1/integration/delivery/{dead}/replay", json=WHY)
    assert r.status_code == 200 and r.json() == {"event_id": dead, "queued": True}
    [(action, user_id, detail)] = sql(
        "SELECT action, user_id, detail FROM audit_log WHERE action = 'event.replayed' AND entity_id = :e",
        e=dead,
    )
    assert user_id == 2 and detail["attempts"] == MAX_ATTEMPTS and "503" in detail["last_error"]
    assert detail["reason"] == WHY["reason"]
    # Back in the queue with a fresh budget; delivered under the same event id once TextileFlow answers.
    assert relay(202)["published"] == 1
    [(published, attempts)] = sql(
        "SELECT published_at IS NOT NULL, attempts FROM outbox_event WHERE event_id = :e", e=dead
    )
    assert published and attempts == 0
    metrics = as_user("admin").get("/api/v1/integration/delivery").json()["metrics"]
    assert metrics["dead"] == 0 and metrics["lag_sample"] >= 1 and metrics["lag_max_s"] >= 0


def test_a_replay_needs_a_reason(as_user, dead):
    r = as_user("admin").post(f"/api/v1/integration/delivery/{dead}/replay", json={"reason": "ok"})
    assert r.status_code == 422


def test_only_a_dead_event_can_be_replayed(as_user, sql, relay):
    assert as_user("logistics").post("/api/v1/batches", json=ROLL).status_code == 201
    relay(503)
    [(retrying,)] = sql(
        "SELECT event_id FROM outbox_event WHERE envelope->'payload'->>'batch_code' = 'ROLL-88001'"
    )
    assert (
        as_user("admin").post(f"/api/v1/integration/delivery/{retrying}/replay", json=WHY).json()["code"]
        == "not_dead"
    )
    unknown = "00000000-0000-0000-0000-000000000000"
    assert (
        as_user("admin").post(f"/api/v1/integration/delivery/{unknown}/replay", json=WHY).status_code == 404
    )


def test_another_factorys_events_are_neither_counted_nor_replayed(as_user, sql, dead):
    sql(
        "UPDATE outbox_event SET envelope = jsonb_set(envelope, '{factory_id}', '2') WHERE event_id = :e",
        e=dead,
    )
    view = as_user("admin").get("/api/v1/integration/delivery").json()
    assert view["metrics"]["dead"] == 0 and view["problems"] == []
    assert as_user("admin").post(f"/api/v1/integration/delivery/{dead}/replay", json=WHY).status_code == 404
