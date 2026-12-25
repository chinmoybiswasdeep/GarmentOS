"""VisionQC's own tables. Users live in TextileFlow; here they are referred to by id and name only."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


Json = JSON().with_variant(JSONB(), "postgresql")
When = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


class Station(Base):
    __tablename__ = "station"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    location: Mapped[str] = mapped_column(String(120))
    __table_args__ = (UniqueConstraint("factory_id", "code"),)


class Device(Base):
    """A source of images. Only UPLOAD and REPLAY exist; nothing here drives a real camera."""

    __tablename__ = "device"
    id: Mapped[int] = mapped_column(primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    code: Mapped[str] = mapped_column(String(40), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(160))
    last_seen_at: Mapped[datetime | None] = mapped_column(When)
    __table_args__ = (CheckConstraint("kind IN ('UPLOAD','REPLAY','SIMULATED')", name="device_kind"),)


class ModelVersion(Base):
    __tablename__ = "model_version"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(60), unique=True)
    algorithm: Mapped[str] = mapped_column(String(200))
    meta: Mapped[dict] = mapped_column(Json)
    registered_at: Mapped[datetime] = mapped_column(When, default=now)


class Inspection(Base):
    __tablename__ = "inspection"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    device_id: Mapped[int] = mapped_column(ForeignKey("device.id"))
    source: Mapped[str] = mapped_column(String(20))
    batch_ref: Mapped[str | None] = mapped_column(String(60))
    order_ref: Mapped[str | None] = mapped_column(String(60))
    # A client may resend the same capture after a lost reply; the key makes the second send a no-op.
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    image_sha256: Mapped[str] = mapped_column(String(64))
    image_path: Mapped[str] = mapped_column(String(300))
    heatmap_path: Mapped[str | None] = mapped_column(String(300))
    filename: Mapped[str | None] = mapped_column(String(200))
    width: Mapped[int]
    height: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    problems: Mapped[list] = mapped_column(Json, default=list)
    score: Mapped[float | None] = mapped_column(Float)
    decision: Mapped[str | None] = mapped_column(String(20))
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_version.id"))
    policy: Mapped[dict] = mapped_column(Json)
    latency_ms: Mapped[float] = mapped_column(Float)
    # Set when the model accepts, or when a person reviews; until then the item has no final disposition.
    disposition: Mapped[str | None] = mapped_column(String(30))
    # A new image of the same item, taken after a rejection or a request to look again. The earlier
    # inspection and its review stay as they were.
    reinspection_of: Mapped[int | None] = mapped_column(ForeignKey("inspection.id"), index=True)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_by_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        UniqueConstraint("factory_id", "idempotency_key"),
        Index("ix_inspection_factory_id", "factory_id", "id"),
        Index("ix_inspection_open", "factory_id", "id", postgresql_where="disposition IS NULL"),
        CheckConstraint("source IN ('UPLOAD','REPLAY','SIMULATED')", name="inspection_source"),
        CheckConstraint("status IN ('SCORED','UNUSABLE')", name="inspection_status"),
        CheckConstraint(
            "decision IS NULL OR decision IN ('ACCEPT','MANUAL_REVIEW','REJECT')", name="inspection_decision"
        ),
        CheckConstraint(
            "disposition IS NULL OR disposition IN ('ACCEPT','REJECT','REPAIR_RECOMMENDED','RECAPTURE','REINSPECT')",
            name="inspection_disposition",
        ),
    )


class Review(Base):
    """A person's decision on an inspection, kept beside the model's original recommendation."""

    __tablename__ = "review"
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int] = mapped_column(ForeignKey("inspection.id"), unique=True)
    model_decision: Mapped[str | None] = mapped_column(String(20))
    disposition: Mapped[str] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(Text)
    reviewer_id: Mapped[int] = mapped_column(BigInteger)
    reviewer_name: Mapped[str] = mapped_column(String(120))
    reviewed_at: Mapped[datetime] = mapped_column(When, default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int]
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(60))
    detail: Mapped[dict] = mapped_column(Json, default=dict)
    correlation_id: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(When, default=now)


class OutboxEvent(Base):
    """Written in the same transaction as the change it reports; a relay publishes it later."""

    __tablename__ = "outbox_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    event_type: Mapped[str] = mapped_column(String(80))
    envelope: Mapped[dict] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(When, default=now)
    published_at: Mapped[datetime | None] = mapped_column(When)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(When)
    last_error: Mapped[str | None] = mapped_column(Text)
    dead_at: Mapped[datetime | None] = mapped_column(When)  # given up after repeated failures; needs a person
    __table_args__ = (Index("ix_outbox_unpublished", "id", postgresql_where="published_at IS NULL"),)
