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
    # Set when this image was taken again after an earlier rejection or request to look again. Accepting it
    # does not release a hold: a person with the right to release does that, with a reason.
    reinspection_of: int | None = None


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
    # Added 24 Dec 2026 (optional, so v1 consumers are unaffected): the observation's id in FactoryTrack, for
    # the stock owner's reply, and the station's kind, from which the stock owner derives the ledger location.
    movement_id: int | None = None
    station_kind: str | None = None


class MaterialMoved(Payload):
    """A batch was seen at a new station, by a device scan or recorded by a person."""

    batch_code: str
    order_ref: str | None = None
    from_station: str | None = None
    to_station: str
    moved_at: AwareDatetime
    source: Literal["SCAN", "MANUAL"]
    # Added 24 Dec 2026, optional: see MaterialReceived.
    movement_id: int | None = None
    material_ref: str | None = None
    from_kind: str | None = None
    to_kind: str | None = None


class LotPart(Payload):
    batch_code: str
    quantity: Decimal = Field(gt=0)


class MaterialSplit(Payload):
    """A labelled batch was divided on the floor into new batches of the same material and unit.

    The parent keeps `remaining`; when that is zero the parent no longer exists physically. Nothing left the
    station: the total of the parts and the remainder equals what the parent held before."""

    lineage_id: int
    batch_code: str
    material_ref: str | None = None
    order_ref: str | None = None
    uom: str
    parts: list[LotPart] = Field(min_length=1)
    remaining: Decimal = Field(ge=0)
    station_code: str
    station_kind: str
    at: AwareDatetime


class MaterialMerged(Payload):
    """Quantities of several batches of the same material and unit were put under one new label."""

    lineage_id: int
    batch_code: str
    material_ref: str | None = None
    order_ref: str | None = None
    uom: str
    quantity: Decimal = Field(gt=0)
    inputs: list[LotPart] = Field(min_length=2)
    station_code: str
    station_kind: str
    at: AwareDatetime


class ConsumedInput(Payload):
    batch_code: str
    material_ref: str | None = None
    quantity: Decimal = Field(gt=0)
    uom: str


class MaterialConsumed(Payload):
    """Batches were used up, wholly or in part, at a production station. `output_batch` names the batch
    made from them, if any; that batch is announced separately as `material.received`."""

    lineage_id: int
    inputs: list[ConsumedInput] = Field(min_length=1)
    output_batch: str | None = None
    order_ref: str | None = None
    station_code: str
    station_kind: str
    at: AwareDatetime


class InventoryObservationDecided(Payload):
    """TextileFlow's decision on one FactoryTrack movement observation, sent back to FactoryTrack.

    POSTED: a ledger movement was written for it (`ledger_ref`). NO_EFFECT: valid, and the ledger needs no
    new movement (same ledger location, or another TextileFlow record books it; `ledger_ref` names that
    record). REJECTED: not posted; `reason` says why and what a person can do.
    A decision on a hold or a release has no `movement_id`; `affected_orders` lists the orders whose reserved
    material the hold leaves short. A decision on a split, merge or consumption carries its `lineage_id`."""

    source_event_id: UUID
    source_event_type: Literal[
        "material.received",
        "material.moved",
        "quality.batch.quarantined",
        "quality.batch.released",
        "material.split",
        "material.merged",
        "material.consumed",
    ]
    batch_code: str
    movement_id: int | None = None
    decision: Literal["POSTED", "NO_EFFECT", "REJECTED"]
    reason: str
    ledger_ref: str | None = None
    affected_orders: list[str] = Field(default_factory=list)
    lineage_id: int | None = None  # added 24 Dec 2026, optional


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
    # Added 24 Dec 2026, optional: what the stock owner needs to hold the stock in its ledger.
    material_ref: str | None = None
    quantity: Decimal | None = Field(default=None, gt=0)
    uom: str | None = None
    station_kind: str | None = None


class QualityBatchQuarantined(QualityBatchHold):
    pass


class QualityBatchReleased(QualityBatchHold):
    pass


class ProcurementRequested(Payload):
    """Someone proposed buying material from a supplier. A proposal only: nothing is ordered yet."""

    requisition_no: str
    material_code: str
    quantity: Decimal = Field(gt=0)
    uom: str
    supplier_code: str
    unit_price: Decimal = Field(ge=0)
    currency: str
    needed_by: date


class ProcurementApproved(Payload):
    """A second person approved the requisition and an internal supplier order exists. GarmentOS does not
    send it to the supplier; a person does."""

    requisition_no: str
    supplier_po_no: str
    material_code: str
    quantity: Decimal = Field(gt=0)
    uom: str
    approved_by: str


class ProductionScheduleCreated(Payload):
    """A production plan was proposed. A proposal only: nothing is released until approved."""

    schedule_no: str
    method: Literal["CP_SAT", "FIFO", "EDD"]
    orders: int
    late_orders: int
    total_tardiness_days: float
    solver_status: str


class ProductionOrderReleased(Payload):
    """An approved plan was released: this order's work may start on the named line."""

    order_no: str
    schedule_no: str
    line_code: str
    planned_start: date
    planned_finish: date
    due: date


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
    ("material.split", 1): MaterialSplit,
    ("material.merged", 1): MaterialMerged,
    ("material.consumed", 1): MaterialConsumed,
    ("inventory.observation.decided", 1): InventoryObservationDecided,
    ("quality.batch.quarantined", 1): QualityBatchQuarantined,
    ("quality.batch.released", 1): QualityBatchReleased,
    ("procurement.requested", 1): ProcurementRequested,
    ("procurement.approved", 1): ProcurementApproved,
    ("production.schedule.created", 1): ProductionScheduleCreated,
    ("production.order.released", 1): ProductionOrderReleased,
}

PLANNED_EVENTS = frozenset(
    """quality.inspection.requested
    quality.review.required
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
