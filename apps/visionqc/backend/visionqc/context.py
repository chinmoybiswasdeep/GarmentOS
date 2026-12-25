from __future__ import annotations

import uuid
from dataclasses import dataclass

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
        envelope = build_event(
            payload,
            event_type=event_type,
            producer="visionqc",
            factory_id=self.factory_id,
            correlation_id=self.correlation_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
        )
        self.db.add(
            OutboxEvent(
                event_id=str(envelope.event_id),
                event_type=event_type,
                envelope=envelope.model_dump(mode="json"),
            )
        )


def new_correlation_id() -> str:
    return str(uuid.uuid4())
