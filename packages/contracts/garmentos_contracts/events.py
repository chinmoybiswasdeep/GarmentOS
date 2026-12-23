"""Common event envelope and versioned payload schemas (Parts 12.2 and 12.3).

Only events that a running producer emits have a payload schema. The other names in Part 12.3 are
reserved in ``PLANNED_EVENTS`` so a producer cannot emit one before its contract is written.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Payload(BaseModel):
    # Consumers ignore unknown fields, so adding an optional field is backward compatible.
    model_config = ConfigDict(extra="ignore")


class OrderLinePayload(Payload):
    sku_code: str
    quantity: int = Field(gt=0)


class OrderCreated(Payload):
    order_no: str
    buyer_code: str
    delivery_date: date
    lines: list[OrderLinePayload] = Field(min_length=1)


class OrderApproved(Payload):
    order_no: str
    order_version: int


class OrderUpdated(Payload):
    order_no: str
    order_version: int
    status: str


class OrderCancelled(Payload):
    order_no: str
    reason: str


class MaterialRequirement(Payload):
    material_code: str
    required: Decimal
    shortage: Decimal
    uom: str


class MaterialRequirementCreated(Payload):
    order_no: str
    requirements: list[MaterialRequirement]


class InventoryUpdated(Payload):
    item_code: str
    location: str
    movement_type: str
    quantity: Decimal
    uom: str


class InvoiceReconciliationCompleted(Payload):
    """A supplier invoice reached a final match state: matched by the rules, or accepted or disputed by finance."""

    invoice_no: str
    supplier_po_no: str
    outcome: Literal["MATCHED", "ACCEPTED", "DISPUTED"]
    issue_codes: list[str]
    amount_at_risk: Decimal
    currency: str
    rules_version: str


class QualityInspectionCompleted(Payload):
    """VisionQC scored an image, or refused it as unusable. The decision is the model's recommendation."""

    inspection_id: int
    station_code: str
    source: Literal["UPLOAD", "REPLAY", "SIMULATED"]
    batch_ref: str | None = None
    order_ref: str | None = None
    status: Literal["SCORED", "UNUSABLE"]
    score: float | None = None
    decision: Literal["ACCEPT", "MANUAL_REVIEW", "REJECT"] | None = None
    model_version: str
    image_sha256: str


class QualityReviewCompleted(Payload):
    """A person decided what happens to an inspected item. Only this, never the model alone, may reject."""

    inspection_id: int
    batch_ref: str | None = None
    order_ref: str | None = None
    model_decision: Literal["ACCEPT", "MANUAL_REVIEW", "REJECT"]
    disposition: Literal["ACCEPT", "REJECT", "REPAIR_RECOMMENDED"]
    reviewer_id: int
    model_version: str


class MaterialReceived(Payload):
    """FactoryTrack registered a labelled batch at a station: it now exists physically on the floor."""

    batch_code: str
    description: str
    material_ref: str | None = None
    order_ref: str | None = None
    quantity: Decimal = Field(gt=0)
    uom: str
    station_code: str
    received_at: AwareDatetime


class MaterialMoved(Payload):
    """A batch was seen at a new station, by a device scan or recorded by a person."""

    batch_code: str
    order_ref: str | None = None
    from_station: str | None = None
    to_station: str
    moved_at: AwareDatetime
    source: Literal["SCAN", "MANUAL"]


class QualityBatchHold(Payload):
    """FactoryTrack put a batch on hold because a person rejected its inspection, or a person released it.

    For a hold, `inspection_id` is the rejected inspection. For a release, it is the newest inspection the
    hold covered, `disposition` is ACCEPT, and `reason` and `released_by` say who lifted it and why."""

    batch_code: str
    order_ref: str | None = None
    inspection_id: int
    disposition: Literal["ACCEPT", "REJECT", "REPAIR_RECOMMENDED"]
    station_code: str
    reason: str | None = None
    released_by: str | None = None


class QualityBatchQuarantined(QualityBatchHold):
    pass


class QualityBatchReleased(QualityBatchHold):
    pass


EVENT_SCHEMAS: dict[tuple[str, int], type[Payload]] = {
    ("order.created", 1): OrderCreated,
    ("order.approved", 1): OrderApproved,
    ("order.updated", 1): OrderUpdated,
    ("order.cancelled", 1): OrderCancelled,
    ("material.requirement.created", 1): MaterialRequirementCreated,
    ("inventory.updated", 1): InventoryUpdated,
    ("invoice.reconciliation.completed", 1): InvoiceReconciliationCompleted,
    ("quality.inspection.completed", 1): QualityInspectionCompleted,
    ("quality.review.completed", 1): QualityReviewCompleted,
    ("material.received", 1): MaterialReceived,
    ("material.moved", 1): MaterialMoved,
    ("quality.batch.quarantined", 1): QualityBatchQuarantined,
    ("quality.batch.released", 1): QualityBatchReleased,
}

PLANNED_EVENTS = frozenset(
    """procurement.requested procurement.approved production.schedule.created production.order.released
    quality.inspection.requested
    quality.review.required
    material.consumed material.split material.merged
    transport.task.created transport.task.completed production.stage.completed device.health.updated
    shipment.completed""".split()
)


class UnknownEventError(ValueError):
    """The event type or schema version has no registered contract."""


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID = Field(default_factory=uuid4)
    event_type: str
    schema_version: int = 1
    occurred_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    producer: str
    factory_id: int
    correlation_id: str
    causation_id: UUID | None = None
    entity_type: str
    entity_id: str
    payload: dict

    def typed_payload(self) -> Payload:
        schema = EVENT_SCHEMAS.get((self.event_type, self.schema_version))
        if schema is None:
            raise UnknownEventError(f"no contract for {self.event_type} v{self.schema_version}")
        return schema.model_validate(self.payload)


def build_event(
    payload: Payload,
    *,
    event_type: str,
    producer: str,
    factory_id: int,
    correlation_id: str,
    entity_type: str,
    entity_id: str,
    schema_version: int = 1,
    causation_id: UUID | None = None,
) -> EventEnvelope:
    """Build an envelope, refusing any payload that does not match the registered contract."""
    expected = EVENT_SCHEMAS.get((event_type, schema_version))
    if expected is None:
        raise UnknownEventError(f"no contract for {event_type} v{schema_version}")
    if not isinstance(payload, expected):
        raise TypeError(f"{event_type} expects {expected.__name__}, got {type(payload).__name__}")
    return EventEnvelope(
        event_type=event_type,
        schema_version=schema_version,
        producer=producer,
        factory_id=factory_id,
        correlation_id=correlation_id,
        causation_id=causation_id,
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload.model_dump(mode="json"),
    )
