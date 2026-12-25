"""FactoryTrack's own tables. Users live in TextileFlow; here they are referred to by id and name only.

Operational records (batches, scans, movements, transport tasks and the virtual fleet) and simulation runs are
kept apart: a simulation reads the layout and writes only `sim_run`. Movements are append-only; the migration adds a trigger that refuses
UPDATE and DELETE on them.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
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


class Layout(Base):
    """A floor layout as loaded from its file; the stations below are copied from it."""

    __tablename__ = "layout"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    version: Mapped[int]
    spec: Mapped[dict] = mapped_column(Json)
    loaded_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (UniqueConstraint("factory_id", "code", "version"),)


class Station(Base):
    __tablename__ = "station"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))
    x_m: Mapped[float] = mapped_column(Float)
    y_m: Mapped[float] = mapped_column(Float)
    capacity: Mapped[int]
    __table_args__ = (UniqueConstraint("factory_id", "code"),)


class Device(Base):
    """A virtual reader. Nothing here talks to real hardware; `simulated` is always true in this demo."""

    __tablename__ = "device"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(When)
    __table_args__ = (
        UniqueConstraint("factory_id", "code"),
        CheckConstraint("kind IN ('QR_SCANNER','RFID_GATE')", name="device_kind"),
    )


class Batch(Base):
    """A labelled lot of material or work in progress. The label carries the code."""

    __tablename__ = "batch"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(200))
    material_ref: Mapped[str | None] = mapped_column(String(60))
    order_ref: Mapped[str | None] = mapped_column(String(60))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    uom: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="AVAILABLE")
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    last_moved_at: Mapped[datetime] = mapped_column(When)
    # The newest VisionQC inspection reviewed for this batch, for display.
    review_inspection_id: Mapped[int | None]
    # Inspections a person rejected since the last release. Any one holds the batch; only a release clears them.
    held_inspections: Mapped[list] = mapped_column(Json, default=list, server_default="[]")
    registered_by: Mapped[int] = mapped_column(BigInteger)
    registered_by_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        UniqueConstraint("factory_id", "code"),
        # What is physically under this label now. Zero only once it is gone: split, merged, used up or shipped.
        CheckConstraint(
            "quantity > 0 OR (quantity = 0 AND status IN ('CONSUMED','SHIPPED','SPLIT','MERGED'))",
            name="batch_quantity_positive",
        ),
        CheckConstraint(
            "status IN ('AVAILABLE','QUARANTINED','CONSUMED','SHIPPED','SPLIT','MERGED')", name="batch_status"
        ),
    )


class Scan(Base):
    """Every read a device reported, kept whatever its outcome, so missing, late and unknown reads show."""

    __tablename__ = "scan"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int]
    event_id: Mapped[str] = mapped_column(String(36))
    device_id: Mapped[int] = mapped_column(ForeignKey("device.id"))
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    label: Mapped[str] = mapped_column(String(80))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batch.id"))
    scanned_at: Mapped[datetime] = mapped_column(When)
    received_at: Mapped[datetime] = mapped_column(When, default=now)
    outcome: Mapped[str] = mapped_column(String(20))
    __table_args__ = (
        UniqueConstraint("factory_id", "event_id"),
        Index("ix_scan_recent", "factory_id", "id"),
        CheckConstraint(
            # GONE: the label of a batch that was split, merged, used up or shipped; kept, moves nothing.
            "outcome IN ('MOVED','SAME_PLACE','LATE','UNKNOWN_LABEL','HELD','GONE')",
            name="scan_outcome",
        ),
    )


class Movement(Base):
    """Where a batch went. Append-only: corrections are new rows, never edits."""

    __tablename__ = "movement"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int]
    batch_id: Mapped[int] = mapped_column(ForeignKey("batch.id"))
    from_station_id: Mapped[int | None] = mapped_column(ForeignKey("station.id"))
    to_station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    moved_at: Mapped[datetime] = mapped_column(When)
    source: Mapped[str] = mapped_column(String(20))
    scan_id: Mapped[int | None] = mapped_column(ForeignKey("scan.id"))
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        Index("ix_movement_batch", "batch_id", "moved_at"),
        Index("ix_movement_recent", "factory_id", "id"),
        # LINEAGE: the batch was created at that station by a split, merge or production step.
        CheckConstraint("source IN ('REGISTERED','SCAN','MANUAL','LINEAGE')", name="movement_source"),
    )


class MovementPosting(Base):
    """TextileFlow's decision on posting a movement to its stock ledger, one row per movement, never edited.

    A movement without a row is waiting for the decision. NOT_SENT marks movements observed before
    decisions were made (24 December 2026): their events carried no movement id to answer."""

    __tablename__ = "movement_posting"
    movement_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("movement.id"), primary_key=True)
    factory_id: Mapped[int]
    decision: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    ledger_ref: Mapped[str | None] = mapped_column(String(60))
    event_id: Mapped[str | None] = mapped_column(String(36))  # the decision event from TextileFlow
    decided_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        CheckConstraint(
            "decision IN ('POSTED','NO_EFFECT','REJECTED','NOT_SENT')", name="movement_posting_decision"
        ),
    )


class DeviceMessageRefused(Base):
    """A message on the device topics that changed nothing: unknown device, malformed, too fast, or refused.
    Kept with the reason, so a person can see what a reader is sending; never retried by the server."""

    __tablename__ = "device_message_refused"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int | None] = mapped_column(index=True)
    topic: Mapped[str] = mapped_column(String(200))
    device_code: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(500))
    payload: Mapped[str] = mapped_column(Text)  # the first 2,000 characters as received
    received_at: Mapped[datetime] = mapped_column(When, default=now, index=True)


class FleetVehicle(Base):
    """A virtual vehicle. Nothing here drives hardware: where it is and how much charge it has change only
    when a person (or the demo driver) reports a step of its task, or sends it to charge."""

    __tablename__ = "fleet_vehicle"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    code: Mapped[str] = mapped_column(String(20))
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    battery_pct: Mapped[Decimal] = mapped_column(Numeric(5, 1))
    state: Mapped[str] = mapped_column(String(20), default="IDLE")
    note: Mapped[str | None] = mapped_column(String(500))  # why it is out of service
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        UniqueConstraint("factory_id", "code"),
        CheckConstraint("battery_pct >= 0 AND battery_pct <= 100", name="fleet_vehicle_battery"),
        CheckConstraint(
            "state IN ('IDLE','ON_TASK','CHARGING','OUT_OF_SERVICE')", name="fleet_vehicle_state"
        ),
    )


class TransportTask(Base):
    """A request to carry something from one station to another, and how far it has got. The batch, if
    named, moves in FactoryTrack's records only when a reader at the destination sees it."""

    __tablename__ = "transport_task"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int]
    origin_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    dest_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batch.id"))
    state: Mapped[str] = mapped_column(String(20), default="QUEUED")
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("fleet_vehicle.id"))
    dispatch: Mapped[str | None] = mapped_column(String(10))  # MANUAL: a person chose the vehicle
    note: Mapped[str | None] = mapped_column(String(500))
    due_at: Mapped[datetime] = mapped_column(When)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_by_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(When, default=now)
    updated_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        Index("ix_transport_task_open", "factory_id", "state", "id"),
        CheckConstraint("origin_id <> dest_id", name="transport_task_route"),
        CheckConstraint(
            "state IN ('QUEUED','ASSIGNED','PICKUP','IN_TRANSIT','DELIVERED','COMPLETED','CANCELLED')",
            name="transport_task_state",
        ),
        CheckConstraint(
            "dispatch IS NULL OR dispatch IN ('MANUAL','NEAREST')", name="transport_task_dispatch"
        ),
        # Waiting means no vehicle; every later step has one. A cancelled task keeps the vehicle it had, if any.
        CheckConstraint(
            "state = 'CANCELLED' OR (state = 'QUEUED') = (vehicle_id IS NULL)", name="transport_task_vehicle"
        ),
    )


class TransportTaskEvent(Base):
    """Each change of a task's state, who made it and why. Append-only."""

    __tablename__ = "transport_task_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("transport_task.id"), index=True)
    factory_id: Mapped[int]
    from_state: Mapped[str | None] = mapped_column(String(20))
    to_state: Mapped[str] = mapped_column(String(20))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("fleet_vehicle.id"))
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    user_name: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str | None] = mapped_column(String(500))
    at: Mapped[datetime] = mapped_column(When, default=now)


class LineageEvent(Base):
    """One change in what a batch is: received, split, merged, consumed, produced from others, reworked with
    scrap, or shipped. Append-only. Its entries say which quantities went in and out of which batches."""

    __tablename__ = "lineage_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[int]
    op: Mapped[str] = mapped_column(String(10))
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    user_name: Mapped[str] = mapped_column(String(120))
    note: Mapped[str | None] = mapped_column(String(500))
    at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        Index("ix_lineage_event_factory", "factory_id", "id"),
        CheckConstraint(
            "op IN ('RECEIVE','SPLIT','MERGE','CONSUME','PRODUCE','REWORK','SHIP')", name="lineage_event_op"
        ),
    )


class LineageEntry(Base):
    """A quantity that came into (IN) or left (OUT) one batch in one lineage event. Append-only. A batch's
    quantity is always its IN total less its OUT total; `genealogy.check` verifies it."""

    __tablename__ = "lineage_entry"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("lineage_event.id"), index=True)
    factory_id: Mapped[int]
    batch_id: Mapped[int] = mapped_column(ForeignKey("batch.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    uom: Mapped[str] = mapped_column(String(10))
    __table_args__ = (
        CheckConstraint("direction IN ('IN','OUT')", name="lineage_entry_direction"),
        CheckConstraint("quantity > 0", name="lineage_entry_quantity"),
    )


class LineagePosting(Base):
    """TextileFlow's answer to a split, merge or consumption we announced. One per event, append-only."""

    __tablename__ = "lineage_posting"
    lineage_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("lineage_event.id"), primary_key=True)
    factory_id: Mapped[int]
    decision: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    ledger_ref: Mapped[str | None] = mapped_column(String(60))
    event_id: Mapped[str | None] = mapped_column(String(36))
    decided_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (
        CheckConstraint("decision IN ('POSTED','NO_EFFECT','REJECTED')", name="lineage_posting_decision"),
    )


class SimRun(Base):
    """A saved simulation: the scenario as given and the results as computed. Not operational data."""

    __tablename__ = "sim_run"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    name: Mapped[str] = mapped_column(String(120))
    engine: Mapped[str] = mapped_column(String(40))
    scenario: Mapped[dict] = mapped_column(Json)
    results: Mapped[dict] = mapped_column(Json)
    seconds: Mapped[float] = mapped_column(Float)
    created_by: Mapped[int] = mapped_column(BigInteger)
    created_by_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(When, default=now)
    __table_args__ = (Index("ix_sim_run_factory", "factory_id", "id"),)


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


class InboxEvent(Base):
    """Every event received from another application, by id, so a repeat is applied once at most."""

    __tablename__ = "inbox_event"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    factory_id: Mapped[int]
    event_type: Mapped[str] = mapped_column(String(80))
    producer: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(20))
    received_at: Mapped[datetime] = mapped_column(When, default=now)
    correlation_id: Mapped[str | None] = mapped_column(String(64), index=True)
    repeats: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class KnownOrder(Base):
    """TextileFlow's orders as its events describe them. TextileFlow owns orders; this is a read-only copy."""

    __tablename__ = "known_order"
    id: Mapped[int] = mapped_column(primary_key=True)
    factory_id: Mapped[int]
    order_no: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30))
    buyer_code: Mapped[str | None] = mapped_column(String(40))
    delivery_date: Mapped[date | None]
    last_event_at: Mapped[datetime] = mapped_column(When)
    __table_args__ = (UniqueConstraint("factory_id", "order_no"),)
