"""Events from TextileFlow and VisionQC, received over HTTP as their relays send them, and FactoryTrack's own
relay. The database and the API are real; the relay tests replace only the consumers' HTTP replies."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
from garmentos_contracts.events import (
    OrderCancelled,
    OrderCreated,
    OrderLinePayload,
    OrderUpdated,
    QualityReviewCompleted,
)
from garmentos_integration.relay import MAX_ATTEMPTS, relay_once
from garmentos_integration.signing import PRODUCER, SIGNATURE, verify

EVENT_SECRET = "test-event-secret"
T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def created(order_no="SO-9001"):
    return OrderCreated(
        order_no=order_no,
        buyer_code="BUY-01",
        delivery_date=date(2027, 2, 1),
        lines=[OrderLinePayload(sku_code="TS-BLK-M", quantity=100)],
    )


def review(inspection_id, disposition, batch_ref="ROLL-66001"):
    return QualityReviewCompleted(
        inspection_id=inspection_id,
        batch_ref=batch_ref,
        order_ref="SO-9001",
        model_decision="MANUAL_REVIEW",
        disposition=disposition,
        reviewer_id=7,
        model_version="patchcore-test",
    )


def register(as_user, code="ROLL-66001", order_ref="SO-9001"):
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


def outbox(sql, kind):
    return sql(
        "SELECT envelope, published_at, attempts, last_error, dead_at FROM outbox_event "
        "WHERE event_type = :k ORDER BY id",
        k=kind,
    )


def test_an_order_event_is_applied_once_and_shown_on_its_batch(deliver, as_user, sql):
    register(as_user)
    first = deliver("textileflow", "order.created", created(), at=T0)
    assert first.status_code == 202 and first.json()["outcome"] == "APPLIED"
    again = deliver("textileflow", "order.created", None, envelope=first.envelope)
    assert again.status_code == 200 and again.json() == {
        "event_id": str(first.envelope.event_id),
        "duplicate": True,
        "outcome": "APPLIED",
    }
    assert sql("SELECT count(*) FROM known_order")[0][0] == 1
    order = as_user("logistics").get("/api/v1/batches/ROLL-66001").json()["order"]
    assert order["known"] is True and order["status"] == "CREATED" and order["delivery_date"] == "2027-02-01"


def test_an_older_order_event_arriving_late_changes_nothing(deliver, sql):
    deliver("textileflow", "order.created", created(), at=T0)
    newer = OrderUpdated(order_no="SO-9001", order_version=3, status="IN_PRODUCTION")
    assert (
        deliver("textileflow", "order.updated", newer, at=T0 + timedelta(hours=2)).json()["outcome"]
        == "APPLIED"
    )
    older = OrderUpdated(order_no="SO-9001", order_version=2, status="APPROVED")
    late = deliver("textileflow", "order.updated", older, at=T0 + timedelta(hours=1))
    assert late.status_code == 202 and late.json()["outcome"] == "STALE"
    assert sql("SELECT status FROM known_order WHERE order_no = 'SO-9001'") == [("IN_PRODUCTION",)]
    assert sql("SELECT outcome FROM inbox_event ORDER BY received_at") == [
        ("APPLIED",),
        ("APPLIED",),
        ("STALE",),
    ]


def test_a_batch_for_a_cancelled_order_is_flagged_on_the_floor(deliver, as_user):
    register(as_user)
    deliver("textileflow", "order.created", created(), at=T0)
    deliver("textileflow", "order.cancelled", OrderCancelled(order_no="SO-9001", reason="buyer"), at=T0)
    alerts = as_user("logistics").get("/api/v1/floor").json()["alerts"]
    assert [(a["kind"], a["subject"]) for a in alerts if a["kind"] == "ORDER_CANCELLED"] == [
        ("ORDER_CANCELLED", "ROLL-66001")
    ]


def test_events_that_are_unsigned_forged_or_off_contract_are_refused(deliver, sql):
    wrong_key = deliver("textileflow", "order.created", created(), secret="not-the-secret")
    assert wrong_key.status_code == 401 and wrong_key.json()["code"] == "bad_signature"
    # VisionQC holds the shared secret too, but order events are TextileFlow's to publish.
    impostor = deliver("visionqc", "order.created", created())
    assert impostor.status_code == 422 and impostor.json()["code"] == "wrong_producer"
    from garmentos_contracts.events import EventEnvelope

    bad = EventEnvelope(
        event_type="order.created",
        producer="textileflow",
        factory_id=1,
        correlation_id="c",
        entity_type="order",
        entity_id="1",
        payload={"order_no": "SO-1"},  # no buyer, date or lines
    )
    off_contract = deliver("textileflow", "order.created", None, envelope=bad)
    assert off_contract.status_code == 422 and off_contract.json()["code"] == "bad_event"
    assert sql("SELECT count(*) FROM inbox_event")[0][0] == 0


def test_a_persons_reject_quarantines_the_batch_and_tells_textileflow(deliver, as_user, sql):
    register(as_user)
    r = deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    assert r.status_code == 202 and r.json()["outcome"] == "APPLIED"
    batch = as_user("logistics").get("/api/v1/batches/ROLL-66001").json()
    assert batch["status"] == "QUARANTINED" and batch["review_inspection_id"] == 41
    [(envelope, published, *_)] = outbox(sql, "quality.batch.quarantined")
    assert published is None  # the relay sends it later
    assert envelope["causation_id"] == str(r.envelope.event_id)
    assert envelope["correlation_id"] == "test-correlation"
    assert envelope["payload"] == {
        "batch_code": "ROLL-66001",
        "order_ref": "SO-9001",
        "inspection_id": 41,
        "disposition": "REJECT",
        "station_code": "QC",
        "reason": None,
        "released_by": None,
        # Since 24 Dec 2026 a hold also says what is held, for the stock owner's ledger.
        "material_ref": None,
        "quantity": "20.000",
        "uom": "KG",
        "station_kind": "QC",
    }
    assert sql(
        "SELECT action, user_id, detail->>'inspection_id' FROM audit_log WHERE entity_id = 'ROLL-66001' "
        "AND action LIKE 'batch.%' AND action <> 'batch.registered'"
    ) == [("batch.quarantined", None, "41")]
    alerts = as_user("logistics").get("/api/v1/floor").json()["alerts"]
    assert ("QUARANTINED", "ROLL-66001") in [(a["kind"], a["subject"]) for a in alerts]


def test_a_rejection_holds_the_batch_whatever_order_the_reviews_arrive_in(deliver, as_user, sql):
    # The audit's case: inspection 49 accepted first, then 48 rejected. The rejection still counts.
    register(as_user)
    assert (
        deliver("visionqc", "quality.review.completed", review(49, "ACCEPT")).json()["outcome"] == "APPLIED"
    )
    assert as_user("logistics").get("/api/v1/batches/ROLL-66001").json()["status"] == "AVAILABLE"
    assert (
        deliver("visionqc", "quality.review.completed", review(48, "REJECT")).json()["outcome"] == "APPLIED"
    )
    batch = as_user("logistics").get("/api/v1/batches/ROLL-66001").json()
    assert batch["status"] == "QUARANTINED" and batch["held_inspections"] == [48]
    assert batch["review_inspection_id"] == 49
    [(held, *_)] = outbox(sql, "quality.batch.quarantined")
    assert held["payload"]["inspection_id"] == 48


def test_accepting_another_image_does_not_release_a_hold(deliver, as_user, sql):
    register(as_user)
    deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    deliver("visionqc", "quality.review.completed", review(42, "ACCEPT"))
    deliver("visionqc", "quality.review.completed", review(43, "REJECT"))
    batch = as_user("logistics").get("/api/v1/batches/ROLL-66001").json()
    assert batch["status"] == "QUARANTINED" and batch["held_inspections"] == [41, 43]
    assert len(outbox(sql, "quality.batch.quarantined")) == 1  # one hold, two reasons
    assert outbox(sql, "quality.batch.released") == []


def test_an_accepted_reinspection_does_not_release_a_hold_either(deliver, as_user, sql):
    register(as_user)
    deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    again = review(44, "ACCEPT").model_copy(update={"reinspection_of": 41})
    assert deliver("visionqc", "quality.review.completed", again).json()["outcome"] == "APPLIED"
    batch = as_user("logistics").get("/api/v1/batches/ROLL-66001").json()
    assert batch["status"] == "QUARANTINED" and batch["held_inspections"] == [41]
    assert batch["review_inspection_id"] == 44  # the newest look is shown; the release stays with a person
    assert outbox(sql, "quality.batch.released") == []


def test_a_person_with_quality_rights_releases_a_hold_with_a_reason(deliver, as_user, sql):
    register(as_user)
    deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    url = "/api/v1/batches/ROLL-66001/release"
    assert as_user("logistics").post(url, json={"reason": "Looks fine"}).status_code == 403
    assert as_user("quality").post(url, json={"reason": "ok"}).json()["code"] == "reason_required"
    r = as_user("quality").post(url, json={"reason": "Hole cut out; rest of the roll checked"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "AVAILABLE" and r.json()["held_inspections"] == []
    [(released, *_)] = outbox(sql, "quality.batch.released")
    assert released["payload"] | {"released_by": None} == {
        "batch_code": "ROLL-66001",
        "order_ref": "SO-9001",
        "inspection_id": 41,
        "disposition": "ACCEPT",
        "station_code": "QC",
        "reason": "Hole cut out; rest of the roll checked",
        "released_by": None,
        # Since 24 Dec 2026 a hold also says what is held, for the stock owner's ledger.
        "material_ref": None,
        "quantity": "20.000",
        "uom": "KG",
        "station_kind": "QC",
    }
    assert released["payload"]["released_by"]
    assert sql("SELECT action, detail->>'reason' FROM audit_log WHERE action = 'batch.released'") == [
        ("batch.released", "Hole cut out; rest of the roll checked")
    ]
    assert as_user("quality").post(url, json={"reason": "Again please"}).json()["code"] == "not_on_hold"


def test_a_batch_on_hold_goes_only_to_inspection(deliver, as_user, device):
    import uuid
    from datetime import UTC, datetime

    register(as_user)  # at QC
    deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    to_cut = as_user("logistics").post(
        "/api/v1/batches/ROLL-66001/move", json={"station": "CUT", "note": "needed for cutting"}
    )
    assert to_cut.status_code == 409 and to_cut.json()["code"] == "on_hold"
    to_inspection = as_user("logistics").post(
        "/api/v1/batches/ROLL-66001/move", json={"station": "FAB-IN", "note": "back for a second look"}
    )
    assert to_inspection.status_code == 200 and to_inspection.json()["station"] == "FAB-IN"
    seen = device("QR-CUT").post(
        "/api/v1/device/scans",
        json={
            "event_id": str(uuid.uuid4()),
            "label": "ROLL-66001",
            "scanned_at": datetime.now(UTC).isoformat(),
        },
    )
    assert seen.status_code == 201 and seen.json()["outcome"] == "HELD"
    assert as_user("logistics").get("/api/v1/batches/ROLL-66001").json()["station"] == "FAB-IN"
    alerts = as_user("logistics").get("/api/v1/floor").json()["alerts"]
    assert ("HELD", "ROLL-66001") in [(a["kind"], a["subject"]) for a in alerts]


def test_a_review_of_an_unknown_batch_is_recorded_but_changes_nothing(deliver, sql):
    r = deliver("visionqc", "quality.review.completed", review(41, "REJECT", batch_ref="ROLL-00000"))
    assert r.status_code == 202 and r.json()["outcome"] == "NO_MATCH"
    assert outbox(sql, "quality.batch.quarantined") == []


# --- FactoryTrack's relay ----------------------------------------------------------------------------------
def test_the_relay_sends_each_event_signed_to_its_subscribers_and_marks_it_published(
    app, deliver, as_user, sql, monkeypatch
):
    from factorytrack.db import get_engine
    from factorytrack.models import OutboxEvent

    monkeypatch.setenv("GARMENTOS_TEXTILEFLOW_URL", "http://textileflow.test")
    register(as_user)
    deliver("visionqc", "quality.review.completed", review(41, "REJECT"))
    sent = []

    def consumer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(202, json={"outcome": "APPLIED"})

    with httpx.Client(transport=httpx.MockTransport(consumer)) as client:
        counts = relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)
        again = relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)
    # material.received (registration) and quality.batch.quarantined, both for TextileFlow
    assert counts == {"published": 2, "failed": 0, "dead": 0}
    assert again == {"published": 0, "failed": 0, "dead": 0}
    assert {str(r.url) for r in sent} == {"http://textileflow.test/api/v1/events"}
    assert all(verify(EVENT_SECRET, "factorytrack", r.content, r.headers[SIGNATURE]) for r in sent)
    assert {r.headers[PRODUCER] for r in sent} == {"factorytrack"}
    [(_, published, attempts, error, dead)] = outbox(sql, "quality.batch.quarantined")
    assert published is not None and attempts == 0 and error is None and dead is None


def test_a_failed_delivery_is_retried_later_and_given_up_after_repeated_failures(
    app, as_user, sql, monkeypatch
):
    from factorytrack.db import get_engine
    from factorytrack.models import OutboxEvent

    monkeypatch.setenv("GARMENTOS_TEXTILEFLOW_URL", "http://textileflow.test")
    register(as_user)

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="maintenance")

    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        assert relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)["failed"] == 1
        # Not due yet: the next try waits 2^attempts seconds after the last one.
        assert relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)["failed"] == 0
        [(_, published, attempts, error, dead)] = outbox(sql, "material.received")
        assert published is None and attempts == 1 and dead is None
        assert error == "textileflow: HTTP 503 maintenance"
        # Make it due again, and fail it until it is set aside.
        for _ in range(MAX_ATTEMPTS - 1):
            sql("UPDATE outbox_event SET last_attempt_at = now() - interval '1 day'")
            relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)
    [(_, published, attempts, _, dead)] = outbox(sql, "material.received")
    assert published is None and attempts == MAX_ATTEMPTS and dead is not None
    sql("UPDATE outbox_event SET last_attempt_at = now() - interval '1 day'")
    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        assert relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client) == {
            "published": 0,
            "failed": 0,
            "dead": 0,
        }


def test_an_unreachable_consumer_counts_as_a_failure(app, as_user, sql, monkeypatch):
    from factorytrack.db import get_engine
    from factorytrack.models import OutboxEvent

    monkeypatch.setenv("GARMENTOS_TEXTILEFLOW_URL", "http://textileflow.test")
    register(as_user)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with httpx.Client(transport=httpx.MockTransport(refuse)) as client:
        assert relay_once(get_engine(), OutboxEvent, "factorytrack", EVENT_SECRET, client)["failed"] == 1
    [(_, _, attempts, error, _)] = outbox(sql, "material.received")
    assert attempts == 1 and error == "textileflow: ConnectError: connection refused"


def test_a_person_with_quality_rights_holds_a_batch_for_a_missed_rejection(as_user, sql):
    """The compensating step the reconciliation report points to: no event is rewritten, a person holds the
    batch, naming the inspection, and the hold is audited and announced like any other."""
    register(as_user)
    url = "/api/v1/batches/ROLL-66001/hold"
    body = {"inspection_id": 48, "reason": "Rejected in inspection 48; the floor never held it"}
    assert as_user("logistics").post(url, json=body).status_code == 403
    assert as_user("quality").post(url, json=body | {"reason": "no"}).json()["code"] == "reason_required"
    r = as_user("quality").post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "QUARANTINED" and r.json()["held_inspections"] == [48]
    [(held, *_)] = outbox(sql, "quality.batch.quarantined")
    assert held["payload"]["inspection_id"] == 48 and held["payload"]["disposition"] == "REJECT"
    assert sql(
        "SELECT detail->>'inspection_id', detail->>'reason' FROM audit_log WHERE action = 'batch.held'"
    ) == [("48", "Rejected in inspection 48; the floor never held it")]
    assert as_user("quality").post(url, json=body).json()["code"] == "already_held"
    r = as_user("quality").post(url, json=body | {"inspection_id": 50})  # a second missed rejection
    assert r.json()["held_inspections"] == [48, 50] and len(outbox(sql, "quality.batch.quarantined")) == 1


def test_a_trace_follows_one_correlation_id_and_counts_a_repeated_delivery(app, deliver, as_user):
    """The event is delivered twice, as at-least-once delivery may: the hold happens once, the repeat is
    counted, and the trace shows what arrived, what it caused and what was audited under its correlation id."""
    from garmentos_contracts.events import build_event

    register(as_user)
    env = build_event(
        review(41, "REJECT"),
        event_type="quality.review.completed",
        producer="visionqc",
        factory_id=1,
        correlation_id="journey-b-0001",
        entity_type="inspection",
        entity_id="41",
    )
    first = deliver("visionqc", "quality.review.completed", None, envelope=env).json()
    again = deliver("visionqc", "quality.review.completed", None, envelope=env).json()
    assert (first["outcome"], first["duplicate"]) == ("APPLIED", False)
    assert (again["outcome"], again["duplicate"]) == ("APPLIED", True)

    url = "/api/v1/integration/trace/journey-b-0001"
    assert as_user("logistics").get(url).status_code == 403
    assert as_user("owner").get("/api/v1/integration/trace/x").status_code == 422  # not a correlation id
    t = as_user("auditor").get(url).json()
    assert [(r["event_type"], r["outcome"], r["repeats"]) for r in t["received"]] == [
        ("quality.review.completed", "APPLIED", 1)
    ]
    assert [(s["event_type"], s["causation_id"]) for s in t["sent"]] == [
        ("quality.batch.quarantined", str(env.event_id))
    ]
    assert [a["action"] for a in t["audit"]] == ["batch.quarantined"]
    assert as_user("auditor").get("/api/v1/integration/trace/journey-b-9999").json()["sent"] == []
