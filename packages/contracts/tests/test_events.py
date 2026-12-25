import pytest
from garmentos_contracts.events import (
    EVENT_SCHEMAS,
    PLANNED_EVENTS,
    EventEnvelope,
    OrderApproved,
    OrderCancelled,
    UnknownEventError,
    build_event,
)
from pydantic import ValidationError

BASE = dict(producer="textileflow", factory_id=1, correlation_id="c", entity_type="order", entity_id="PO-1")


def test_round_trip_keeps_typed_payload():
    env = build_event(OrderApproved(order_no="PO-1", order_version=2), event_type="order.approved", **BASE)
    again = EventEnvelope.model_validate_json(env.model_dump_json())
    assert again == env
    assert again.typed_payload() == OrderApproved(order_no="PO-1", order_version=2)


def test_wrong_payload_class_is_refused():
    with pytest.raises(TypeError):
        build_event(OrderCancelled(order_no="PO-1", reason="x"), event_type="order.approved", **BASE)


def test_planned_event_cannot_be_emitted_before_its_contract_exists():
    assert not PLANNED_EVENTS & {name for name, _ in EVENT_SCHEMAS}
    assert "shipment.completed" in PLANNED_EVENTS
    with pytest.raises(UnknownEventError):
        build_event(OrderApproved(order_no="a", order_version=1), event_type="shipment.completed", **BASE)


def test_unknown_payload_field_is_tolerated_but_unknown_envelope_field_is_not():
    env = build_event(OrderApproved(order_no="PO-1", order_version=2), event_type="order.approved", **BASE)
    raw = env.model_dump(mode="json")
    raw["payload"]["added_later"] = 1
    assert EventEnvelope.model_validate(raw).typed_payload().order_no == "PO-1"
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(raw | {"surprise": 1})


def test_naive_timestamp_is_rejected():
    env = build_event(OrderApproved(order_no="a", order_version=1), event_type="order.approved", **BASE)
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(env.model_dump(mode="json") | {"occurred_at": "2026-01-01T00:00:00"})
