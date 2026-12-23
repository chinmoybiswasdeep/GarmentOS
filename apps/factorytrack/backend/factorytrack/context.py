from __future__ import annotations

import uuid
from dataclasses import dataclass
from uuid import UUID

from garmentos_contracts.events import Payload, build_event
from sqlalchemy.orm import Session

from .errors import Forbidden
from .identity import Perm, User
from .models import AuditLog, OutboxEvent


@dataclass
class Context:
    db: Session
    user: User
    correlation_id: str

    @property
    def factory_id(self) -> int:
        return self.user.factory_id

    def require(self, perm: Perm) -> None:
        if not self.user.can(perm):
            raise Forbidden("forbidden", "Your role may not do this")

    def audit(self, action: str, entity_type: str, entity_id: object, **detail: object) -> None:
        self.db.add(
            AuditLog(
                factory_id=self.factory_id,
                user_id=self.user.id,
                action=action,
                entity_type=entity_type,
                entity_id=str(entity_id),
                detail=detail,
                correlation_id=self.correlation_id,
            )
        )

    def emit(self, event_type: str, payload: Payload, entity_type: str, entity_id: object) -> None:
        outbox(self.db, self.factory_id, self.correlation_id, event_type, payload, entity_type, entity_id)


def outbox(
    db: Session,
    factory_id: int,
    correlation_id: str,
    event_type: str,
    payload: Payload,
    entity_type: str,
    entity_id: object,
    causation_id: UUID | None = None,
) -> None:
    """Add an event to the outbox in the caller's transaction. Devices use this directly: they have no user."""
    envelope = build_event(
        payload,
        event_type=event_type,
        producer="factorytrack",
        factory_id=factory_id,
        correlation_id=correlation_id,
        entity_type=entity_type,
        entity_id=str(entity_id),
        causation_id=causation_id,
    )
    db.add(
        OutboxEvent(
            event_id=str(envelope.event_id),
            event_type=event_type,
            envelope=envelope.model_dump(mode="json"),
        )
    )


def new_correlation_id() -> str:
    return str(uuid.uuid4())
