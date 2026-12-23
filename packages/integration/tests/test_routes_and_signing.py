"""The routing table and signatures, without a database."""

from __future__ import annotations

from garmentos_contracts.events import EVENT_SCHEMAS
from garmentos_integration.routes import PUBLISHERS, SUBSCRIPTIONS, consumer_url
from garmentos_integration.signing import sign, verify


def test_every_routed_event_has_a_contract_and_one_publisher():
    contracts = {event_type for event_type, _ in EVENT_SCHEMAS}
    assert set(SUBSCRIPTIONS) <= contracts
    assert set(PUBLISHERS) == contracts


def test_no_application_is_sent_its_own_events():
    for event_type, consumers in SUBSCRIPTIONS.items():
        assert PUBLISHERS[event_type] not in consumers, event_type


def test_a_signature_binds_the_producer_and_the_exact_body():
    body = b'{"event_type":"order.created"}'
    s = sign("k", "textileflow", body)
    assert verify("k", "textileflow", body, s)
    assert not verify("k", "visionqc", body, s)  # same body, another producer
    assert not verify("k", "textileflow", body + b" ", s)
    assert not verify("other", "textileflow", body, s)
    assert not verify("k", "textileflow", body, "")


def test_nothing_verifies_without_a_secret():
    body = b"{}"
    assert not verify("", "textileflow", body, sign("", "textileflow", body))


def test_consumer_addresses_can_be_overridden(monkeypatch):
    assert consumer_url("factorytrack") == "http://127.0.0.1:8030"
    monkeypatch.setenv("GARMENTOS_FACTORYTRACK_URL", "http://127.0.0.1:8031/")
    assert consumer_url("factorytrack") == "http://127.0.0.1:8031"
