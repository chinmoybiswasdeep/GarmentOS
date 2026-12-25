"""Receive an event: check the signature, validate it against its contract, record its id, apply it once.

The inbox row and the handler's changes share one transaction, so an event is either applied and recorded
or neither. A repeated event id changes nothing. A handler may report that an event is older than what it
already applied (out of order); the event is then recorded as STALE and changes nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from garmentos_contracts.events import EventEnvelope, Payload, UnknownEventError
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .routes import PUBLISHERS
from .signing import verify

Handler = Callable[[Session, EventEnvelope, Any], str | None]  # returns "STALE" to mean nothing changed


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def receive(
    db: Session,
    inbox: Any,
    *,
    body: bytes,
    producer: str,
    signature: str,
    secret: str,
    expected_factory: int | None,
    handlers: dict[str, Handler],
) -> dict[str, Any]:
    if not verify(secret, producer, body, signature):
        raise Refused(401, "bad_signature", "The event is not signed with the shared event secret")
    try:
        envelope = EventEnvelope.model_validate_json(body)
        payload: Payload = envelope.typed_payload()
    except (ValidationError, UnknownEventError) as e:
        raise Refused(422, "bad_event", f"The event does not match its contract: {e}") from e
    if envelope.producer != producer:
        raise Refused(422, "bad_event", "The envelope names a different producer from the signature")
    if PUBLISHERS.get(envelope.event_type) != producer:
        raise Refused(422, "wrong_producer", f"{producer} does not publish {envelope.event_type}")
    if expected_factory is not None and envelope.factory_id != expected_factory:
        raise Refused(422, "wrong_factory", "This service does not hold that factory's data")
    event_id = str(envelope.event_id)
    stored = db.execute(
        insert(inbox)
        .values(
            event_id=event_id,
            factory_id=envelope.factory_id,
            event_type=envelope.event_type,
            producer=producer,
            outcome="RECEIVED",
            correlation_id=envelope.correlation_id,
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(inbox.event_id)
    ).first()
    if stored is None:  # a repeat: counted, applied never again
        previous = db.scalar(
            update(inbox)
            .where(inbox.event_id == event_id)
            .values(repeats=inbox.repeats + 1)
            .returning(inbox.outcome)
        )
        return {"event_id": event_id, "duplicate": True, "outcome": previous}
    handler = handlers.get(envelope.event_type)
    outcome = "IGNORED" if handler is None else (handler(db, envelope, payload) or "APPLIED")
    db.execute(update(inbox).where(inbox.event_id == event_id).values(outcome=outcome))
    return {"event_id": event_id, "duplicate": False, "outcome": outcome}
