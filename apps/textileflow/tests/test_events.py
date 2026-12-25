"""Events from FactoryTrack and VisionQC, received over HTTP as their relays send them, shown on the order; and
TextileFlow's own relay. The database and API are real; the relay test replaces only the consumer's replies."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from garmentos_contracts.events import (
    MaterialMoved,
    MaterialReceived,
    QualityBatchQuarantined,
    QualityBatchReleased,
    QualityInspectionCompleted,
    QualityReviewCompleted,
)
from garmentos_integration.relay import relay_once
from garmentos_integration.signing import SIGNATURE, verify
from sqlalchemy import text

EVENT_SECRET = "test-event-secret"
T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def received(order_no, code="ROLL-66001", at=T0):
    return MaterialReceived(
        batch_code=code,
        description="Single jersey, black",
        order_ref=order_no,
        quantity=Decimal("20.000"),
        uom="KG",
        station_code="WH-RAW",
        received_at=at,
    )


def moved(order_no, to, at, code="ROLL-66001"):
    return MaterialMoved(batch_code=code, order_ref=order_no, to_station=to, moved_at=at, source="SCAN")


def hold(kind, order_no, inspection_id, disposition, **extra):
    return kind(
        batch_code="ROLL-66001",
        order_ref=order_no,
        inspection_id=inspection_id,
        disposition=disposition,
        station_code="QC",
        **extra,
    )


def test_batches_reported_by_factorytrack_appear_on_their_order(deliver, merch, new_order):
    order = new_order()
    no = order["order_no"]
    assert order["floor"] == [] and order["quality"] == []
    r = deliver("factorytrack", "material.received", received(no))
    assert r.status_code == 202 and r.json()["outcome"] == "APPLIED"
    assert (
        deliver("factorytrack", "material.moved", moved(no, "CUT", T0 + timedelta(hours=1))).status_code
        == 202
    )
    late = deliver("factorytrack", "material.moved", moved(no, "FAB-IN", T0 + timedelta(minutes=30)))
    assert late.json()["outcome"] == "STALE"  # an older sighting that arrived after the newer one
    [batch] = merch.get(f"/api/v1/orders/{order['id']}").json()["floor"]
    assert (
        batch["batch_code"] == "ROLL-66001" and batch["station"] == "CUT" and batch["status"] == "AVAILABLE"
    )
    assert Decimal(batch["quantity"]) == Decimal("20") and batch["uom"] == "KG"


def test_a_move_that_overtakes_the_registration_keeps_its_place(deliver, merch, new_order):
    order = new_order()
    no = order["order_no"]
    deliver("factorytrack", "material.moved", moved(no, "CUT", T0 + timedelta(hours=1)))
    deliver("factorytrack", "material.received", received(no))
    [batch] = merch.get(f"/api/v1/orders/{order['id']}").json()["floor"]
    assert batch["station"] == "CUT" and batch["description"] == "Single jersey, black"


def test_quality_results_and_holds_appear_on_the_order(deliver, merch, new_order):
    order = new_order()
    no = order["order_no"]
    deliver("factorytrack", "material.received", received(no))
    inspection = QualityInspectionCompleted(
        inspection_id=41,
        station_code="QC",
        source="UPLOAD",
        batch_ref=" roll-66001 ",  # as an operator typed it
        status="SCORED",
        score=0.91,
        decision="MANUAL_REVIEW",
        model_version="patchcore-test",
        image_sha256="0" * 64,
    )
    assert deliver("visionqc", "quality.inspection.completed", inspection).json()["outcome"] == "APPLIED"
    review = QualityReviewCompleted(
        inspection_id=41,
        batch_ref="ROLL-66001",
        model_decision="MANUAL_REVIEW",
        disposition="REJECT",
        reviewer_id=7,
        model_version="patchcore-test",
    )
    assert deliver("visionqc", "quality.review.completed", review).json()["outcome"] == "APPLIED"
    deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold(QualityBatchQuarantined, no, 41, "REJECT"),
        at=T0 + timedelta(hours=1),
    )
    page = merch.get(f"/api/v1/orders/{order['id']}").json()
    assert page["floor"][0]["status"] == "QUARANTINED" and page["floor"][0]["hold_inspection_id"] == 41
    [result] = page["quality"]
    assert result["batch_ref"] == "ROLL-66001"
    assert (result["decision"], result["disposition"], result["score"]) == ("MANUAL_REVIEW", "REJECT", 0.91)
    # FactoryTrack orders holds and releases in time: a release lifts the hold, and a hold event older than
    # the release that arrives late does not restore it.
    released = hold(
        QualityBatchReleased, no, 41, "ACCEPT", reason="Hole cut out", released_by="Quality Inspector"
    )
    deliver("factorytrack", "quality.batch.released", released, at=T0 + timedelta(hours=3))
    late = deliver(
        "factorytrack",
        "quality.batch.quarantined",
        hold(QualityBatchQuarantined, no, 43, "REJECT"),
        at=T0 + timedelta(hours=2),
    )
    assert late.json()["outcome"] == "STALE"
    assert merch.get(f"/api/v1/orders/{order['id']}").json()["floor"][0]["hold_reason"] == "Hole cut out"
    assert merch.get(f"/api/v1/orders/{order['id']}").json()["floor"][0]["status"] == "AVAILABLE"


def test_a_repeated_event_is_applied_once(deliver, engine, new_order):
    no = new_order()["order_no"]
    first = deliver("factorytrack", "material.received", received(no))
    again = deliver("factorytrack", "material.received", None, envelope=first.envelope)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM inbox_event")).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM floor_batch")).scalar() == 1


def test_forged_or_misattributed_events_are_refused(deliver, engine, new_order):
    no = new_order()["order_no"]
    forged = deliver("factorytrack", "material.received", received(no), secret="guess")
    assert forged.status_code == 401
    # VisionQC may not report batch movements, even with a valid signature.
    impostor = deliver("visionqc", "material.received", received(no))
    assert impostor.status_code == 422 and impostor.json()["code"] == "wrong_producer"
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM floor_batch")).scalar() == 0


def test_the_relay_sends_order_events_to_factorytrack(engine, new_order, monkeypatch):
    from textileflow.models import OutboxEvent

    monkeypatch.setenv("GARMENTOS_FACTORYTRACK_URL", "http://factorytrack.test")
    new_order()
    sent = []

    def consumer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(202, json={"outcome": "APPLIED"})

    with httpx.Client(transport=httpx.MockTransport(consumer)) as client:
        while relay_once(engine, OutboxEvent, "textileflow", EVENT_SECRET, client)["published"]:
            pass
    created = [r for r in sent if b'"event_type":"order.created"' in r.content]
    assert len(created) == 1 and str(created[0].url) == "http://factorytrack.test/api/v1/events"
    assert verify(EVENT_SECRET, "textileflow", created[0].content, created[0].headers[SIGNATURE])
    with engine.connect() as c:
        # Events no one subscribes to (the demo's invoice reconciliations) are published without a send.
        assert c.execute(text("SELECT count(*) FROM outbox_event WHERE published_at IS NULL")).scalar() == 0
