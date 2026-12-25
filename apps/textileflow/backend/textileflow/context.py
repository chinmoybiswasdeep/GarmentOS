"""Everything a service needs to act: who, for which factory, in which transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cached_property

from garmentos_contracts.events import EventEnvelope, Payload, build_event
from sqlalchemy.orm import Session

from .errors import Forbidden, NotFound
from .models import AuditLog, Factory, OutboxEvent, User
from .security import Perm, allowed


@dataclass
class Context:
    db: Session
    user: User
    correlation_id: str
    source: str = "textileflow"  # the system that caused the change, as stock movements record it

    @classmethod
    def for_event(cls, db: Session, env: EventEnvelope) -> Context:
        """Act on another application's event. No person is behind it, so the change is attributed to the
        producer: ledger movements and audit entries carry no user, and every permission check refuses."""
        actor = User(id=None, factory_id=env.factory_id, email="", full_name=env.producer, role="EVENT")
        return cls(db=db, user=actor, correlation_id=env.correlation_id, source=env.producer)

    @cached_property
    def factory(self) -> Factory:
        return self.db.get_one(Factory, self.user.factory_id)

    @property
    def factory_id(self) -> int:
        return self.user.factory_id

    @property
    def today(self) -> date:
        return self.factory.business_date or datetime.now(UTC).date()

    def require(self, permission: Perm) -> None:
        if not allowed(self.user.role, permission):
            raise Forbidden("forbidden", f"Your role cannot do this ({permission})")

    def load[T](self, model: type[T], entity_id: int, *, lock: bool = False) -> T:
        """Fetch by id. A row from another factory looks exactly like a missing one."""
        row = self.db.get(model, entity_id, with_for_update=lock or None, populate_existing=lock)
        if row is None or row.factory_id != self.factory_id:  # type: ignore[attr-defined]
            raise NotFound(f"{model.__name__} {entity_id}")
        return row

    def audit(self, action: str, entity_type: str, entity_id: object, **detail: object) -> None:
        self.db.add(
            AuditLog(
                factory_id=self.factory_id,
                actor_id=self.user.id,
                action=action,
                entity_type=entity_type,
                entity_id=str(entity_id),
                detail=detail,
                correlation_id=self.correlation_id,
            )
        )

    def emit(self, event_type: str, payload: Payload, entity_type: str, entity_id: str) -> None:
        """Queue an event in this transaction. If the change rolls back, so does the event."""
        event = build_event(
            payload,
            event_type=event_type,
            producer="textileflow",
            factory_id=self.factory_id,
            correlation_id=self.correlation_id,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        self.db.add(
            OutboxEvent(
                factory_id=self.factory_id,
                event_id=str(event.event_id),
                event_type=event_type,
                envelope=event.model_dump(mode="json"),
            )
        )
