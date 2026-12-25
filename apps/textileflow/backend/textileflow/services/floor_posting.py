"""TextileFlow's decision on each movement FactoryTrack observes: post it to the ledger once, or say why not.

FactoryTrack owns where things physically are; TextileFlow's ledger is the only stock record. Most floor
movements are already booked in the ledger by another TextileFlow record, and posting them again would
count stock twice:

| Observation (material batch) | Decision |
|---|---|
| Registered in a raw store, matching a goods receipt (batch, material, quantity, unit) | NO_EFFECT: booked by the receipt |
| Registered with no matching receipt, another quantity or unit, an unknown material, or outside the raw stores | REJECTED, with the reason |
| Moved within the raw stores (warehouse, fabric inspection) or within production | NO_EFFECT |
| Moved from a raw store into production, for an order already in production | NO_EFFECT: booked when the order started |
| Moved into production with no order, or for an order not yet in production | REJECTED: an exception for a person |
| Moved back from production, or to dispatch | REJECTED: no such movement is recorded here |
| Split or merged in the raw stores or in production | NO_EFFECT: the ledger keeps material by location, not by label |
| Used at a production station for an order already in production | NO_EFFECT: issued when the order started |
| Used with no order, or for an order not yet in production | REJECTED: an exception for a person |

Batches that are not material (cut bundles, garments) are NO_EFFECT: the ledger books finished goods when the
order's production finishes.

Physical quarantine (`quality.batch.quarantined`, after a person rejected an inspection) is the one observation
that posts: the batch's quantity moves from RAW or WIP to QUARANTINE, once per batch, attributed to
FactoryTrack. It is refused, with the reason, when no goods receipt carries the batch or the ledger holds less
than the batch at that location (no negative stock). A release on the floor (`quality.batch.released`) moves
nothing: stock leaves quarantine only by a disposition a second person approves (services/quarantine.py).

Every decision is stored (`floor_observation`, append-only) and sent back as `inventory.observation.decided`,
so FactoryTrack shows the posting status of each movement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from garmentos_contracts.events import (
    EventEnvelope,
    InventoryObservationDecided,
    MaterialConsumed,
    MaterialMerged,
    MaterialMoved,
    MaterialReceived,
    MaterialSplit,
    QualityBatchQuarantined,
    QualityBatchReleased,
    build_event,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..context import Context
from ..models import (
    FloorBatch,
    FloorObservation,
    GoodsReceipt,
    InventoryMovement,
    Location,
    Material,
    MaterialReservation,
    MovementType,
    OutboxEvent,
    SalesOrder,
    SupplierPOLine,
)
from ..models import OrderStatus as S
from . import stock

RAW_KINDS = {"WAREHOUSE", "INSPECTION"}  # for a material batch: the raw stores
WIP_KINDS = {"CUTTING", "SEWING", "FINISHING", "QC", "PACKAGING"}
STARTED = {S.IN_PRODUCTION, S.QUALITY_CONTROL, S.PACKAGING, S.READY_TO_SHIP, S.SHIPPED, S.COMPLETED}


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str
    ledger_ref: str | None = None
    ledger_movement_id: int | None = None
    affected_orders: tuple[str, ...] = ()


def ledger_class(kind: str | None) -> str | None:
    """Where a material batch at a station of this kind sits in the ledger; None when it cannot be there."""
    if kind in RAW_KINDS:
        return "RAW"
    if kind in WIP_KINDS:
        return "WIP"
    return None


def _material(db: Session, factory_id: int, code: str) -> Material | None:
    return db.scalar(select(Material).where(Material.factory_id == factory_id, Material.code == code))


def _receipt(db: Session, factory_id: int, batch_code: str, material: Material) -> GoodsReceipt | None:
    return db.scalar(
        select(GoodsReceipt)
        .join(SupplierPOLine, SupplierPOLine.id == GoodsReceipt.supplier_po_line_id)
        .where(
            GoodsReceipt.factory_id == factory_id,
            GoodsReceipt.batch_no == batch_code,
            SupplierPOLine.material_id == material.id,
        )
        .order_by(GoodsReceipt.id.desc())
    )


def decide_received(db: Session, factory_id: int, p: MaterialReceived) -> Decision:
    if not p.material_ref:
        return Decision(
            "NO_EFFECT", "Not a material batch: the ledger books goods by the order's production steps."
        )
    m = _material(db, factory_id, p.material_ref)
    if m is None:
        return Decision("REJECTED", f"Material {p.material_ref} is not in TextileFlow's catalogue.")
    if p.uom != m.uom:
        return Decision(
            "REJECTED", f"Unit {p.uom} differs from {m.code}'s unit {m.uom}; units are never converted."
        )
    if p.station_kind is not None and ledger_class(p.station_kind) != "RAW":
        return Decision(
            "REJECTED", f"A material batch was registered at {p.station_code}, outside the raw stores."
        )
    receipt = _receipt(db, factory_id, p.batch_code, m)
    if receipt is None:
        return Decision(
            "REJECTED",
            f"No goods receipt of {m.code} carries batch number {p.batch_code}. Record the receipt in "
            "Procurement with this batch number; the floor registration does not create stock.",
        )
    if Decimal(p.quantity) != receipt.qty_received:
        return Decision(
            "REJECTED",
            f"The floor registered {p.quantity} {p.uom}; receipt {receipt.grn_no} has {receipt.qty_received}. "
            "Check the roll and correct the receipt or the label.",
            receipt.grn_no,
        )
    return Decision("NO_EFFECT", f"Booked by goods receipt {receipt.grn_no}.", receipt.grn_no)


def decide_moved(db: Session, factory_id: int, p: MaterialMoved) -> Decision:
    if not p.material_ref:
        return Decision(
            "NO_EFFECT", "Not a material batch: the ledger books goods by the order's production steps."
        )
    if _material(db, factory_id, p.material_ref) is None:
        return Decision("REJECTED", f"Material {p.material_ref} is not in TextileFlow's catalogue.")
    if p.to_kind is None:
        return Decision("REJECTED", "The observation does not say what kind of station the batch went to.")
    source, target = ledger_class(p.from_kind), ledger_class(p.to_kind)
    if target is None:
        return Decision("REJECTED", f"A material batch is not expected at {p.to_station} ({p.to_kind}).")
    if source == target:
        where = "the raw stores" if target == "RAW" else "production"
        return Decision("NO_EFFECT", f"Within {where}: same ledger location.")
    if source == "WIP" and target == "RAW":
        return Decision(
            "REJECTED",
            "Material came back from production. No return from production is recorded in TextileFlow: "
            "count the material and post the difference as a stock adjustment.",
        )
    # RAW -> WIP
    if not p.order_ref:
        return Decision(
            "REJECTED",
            "Material went into production without an order; the ledger issues material per order.",
        )
    order = db.scalar(
        select(SalesOrder).where(SalesOrder.factory_id == factory_id, SalesOrder.order_no == p.order_ref)
    )
    if order is None:
        return Decision("REJECTED", f"Order {p.order_ref} is not in TextileFlow.")
    if S(order.status) not in STARTED:
        return Decision(
            "REJECTED",
            f"Order {order.order_no} is {order.status}: material reached {p.to_station} before production started. "
            "Start production in TextileFlow, which issues the order's material, or bring the batch back.",
            order.order_no,
        )
    return Decision("NO_EFFECT", f"Issued to production when order {order.order_no} started.", order.order_no)


def _relabelled(db: Session, factory_id: int, p: MaterialSplit | MaterialMerged, what: str) -> Decision:
    if not p.material_ref:
        return Decision(
            "NO_EFFECT", "Not a material batch: the ledger books goods by the order's production steps."
        )
    m = _material(db, factory_id, p.material_ref)
    if m is None:
        return Decision("REJECTED", f"Material {p.material_ref} is not in TextileFlow's catalogue.")
    if p.uom != m.uom:
        return Decision(
            "REJECTED", f"Unit {p.uom} differs from {m.code}'s unit {m.uom}; units are never converted."
        )
    where = ledger_class(p.station_kind)
    if where is None:
        return Decision(
            "REJECTED", f"{m.code} was {what} at {p.station_code}, outside the raw stores and production."
        )
    return Decision(
        "NO_EFFECT",
        f"{what.capitalize()} at {p.station_code}: the ledger keeps {m.code} by location ({where}), not by label, "
        "so the quantity there is unchanged.",
    )


def decide_split(db: Session, factory_id: int, p: MaterialSplit) -> Decision:
    return _relabelled(db, factory_id, p, "split")


def decide_merged(db: Session, factory_id: int, p: MaterialMerged) -> Decision:
    return _relabelled(db, factory_id, p, "merged")


def decide_consumed(db: Session, factory_id: int, p: MaterialConsumed) -> Decision:
    """Using material at a production station is booked when the order's production starts, which issues
    its material to WIP. The floor's use of it changes nothing, if that order has started."""
    material = [i for i in p.inputs if i.material_ref]
    if not material:
        return Decision(
            "NO_EFFECT", "Not material batches: the ledger books goods by the order's production steps."
        )
    for i in material:
        m = _material(db, factory_id, i.material_ref or "")
        if m is None:
            return Decision("REJECTED", f"Material {i.material_ref} is not in TextileFlow's catalogue.")
        if i.uom != m.uom:
            return Decision("REJECTED", f"{i.batch_code}: unit {i.uom} differs from {m.code}'s unit {m.uom}.")
    if ledger_class(p.station_kind) != "WIP":
        return Decision("REJECTED", f"Material was used at {p.station_code}, which is not in production.")
    if not p.order_ref:
        return Decision(
            "REJECTED",
            "Material was used without an order. The ledger issues material per order, so this use is not "
            "covered: issue it to an order or post a stock adjustment.",
        )
    order = db.scalar(
        select(SalesOrder).where(SalesOrder.factory_id == factory_id, SalesOrder.order_no == p.order_ref)
    )
    if order is None:
        return Decision("REJECTED", f"Order {p.order_ref} is not in TextileFlow.")
    if S(order.status) not in STARTED:
        return Decision(
            "REJECTED",
            f"Order {order.order_no} is {order.status}: material was used before production started, so the "
            "ledger has not issued it. Start production in TextileFlow.",
            order.order_no,
        )
    return Decision("NO_EFFECT", f"Issued to production when order {order.order_no} started.", order.order_no)


def _held_before(db: Session, factory_id: int, batch_code: str) -> FloorObservation | None:
    return db.scalar(
        select(FloorObservation).where(
            FloorObservation.factory_id == factory_id,
            FloorObservation.batch_code == batch_code,
            FloorObservation.event_type == "quality.batch.quarantined",
            FloorObservation.decision == "POSTED",
        )
    )


def held_in_ledger(db: Session, factory_id: int, batch: FloorBatch | None) -> str | None:
    """The ledger reference of the hold that put this batch's material in quarantine, if any."""
    if batch is None:
        return None
    if batch.quarantined_by:
        return batch.quarantined_by
    earlier = _held_before(db, factory_id, batch.batch_code)
    return earlier.ledger_ref if earlier is not None else None


def _short_orders(ctx: Context, material: Material) -> tuple[str, ...]:
    """Orders whose reserved material is no longer all available, earliest delivery first."""
    if stock.available(ctx, material) >= 0:
        return ()
    rows = ctx.db.scalars(
        select(SalesOrder.order_no)
        .join(MaterialReservation, MaterialReservation.order_id == SalesOrder.id)
        .where(
            MaterialReservation.factory_id == ctx.factory_id, MaterialReservation.material_id == material.id
        )
        .group_by(SalesOrder.order_no, SalesOrder.delivery_date)
        .order_by(SalesOrder.delivery_date, SalesOrder.order_no)
    )
    return tuple(rows)


def decide_quarantined(ctx: Context, p: QualityBatchQuarantined) -> Decision:
    """Hold the batch's stock in the ledger, once. Called in the transaction that applies the event."""
    if not p.material_ref:
        return Decision("NO_EFFECT", "Not a material batch: the ledger holds no stock under this batch.")
    m = _material(ctx.db, ctx.factory_id, p.material_ref)
    if m is None:
        return Decision("REJECTED", f"Material {p.material_ref} is not in TextileFlow's catalogue.")
    if p.quantity is None or p.uom is None:
        return Decision(
            "REJECTED", "The hold does not say how much is held; quarantine it in Inventory by hand."
        )
    if p.uom != m.uom:
        return Decision(
            "REJECTED", f"Unit {p.uom} differs from {m.code}'s unit {m.uom}; units are never converted."
        )
    if (earlier := _held_before(ctx.db, ctx.factory_id, p.batch_code)) is not None:
        return Decision(
            "NO_EFFECT",
            f"Already moved to quarantine when the floor first held it ({earlier.ledger_ref}); held once.",
            earlier.ledger_ref,
        )
    copy = ctx.db.scalar(
        select(FloorBatch).where(
            FloorBatch.factory_id == ctx.factory_id, FloorBatch.batch_code == p.batch_code
        )
    )
    if copy is not None and copy.quarantined_by:
        return Decision(
            "NO_EFFECT",
            f"Its material is already in quarantine: it came from a batch held earlier ({copy.quarantined_by}), "
            "and the ledger holds material once.",
            copy.quarantined_by,
        )
    received_as = copy.received_as if copy is not None and copy.received_as else p.batch_code
    if _receipt(ctx.db, ctx.factory_id, received_as, m) is None:
        source_note = f" (split from {received_as})" if received_as != p.batch_code else ""
        return Decision(
            "REJECTED",
            f"No goods receipt of {m.code} carries batch number {received_as}{source_note}, so the ledger cannot "
            "tell which stock to hold. Quarantine the quantity in Inventory by hand if it is in stock.",
        )
    source = {"RAW": Location.RAW, "WIP": Location.WIP}.get(ledger_class(p.station_kind) or "")
    if source is None:
        return Decision(
            "REJECTED", f"A material batch held at {p.station_code} is outside the raw stores and production."
        )
    stock.lock_items(ctx, [m])
    out_ref: tuple[str, int] = ("quality_hold", p.inspection_id)
    if source == Location.WIP:
        # Material in production was issued to one order; the hold takes it from that order's WIP, so its
        # finishing and cancelling count only what is left (audit F2).
        order_no = p.order_ref or (copy.order_ref if copy is not None else None)
        order = (
            ctx.db.scalar(
                select(SalesOrder).where(
                    SalesOrder.factory_id == ctx.factory_id, SalesOrder.order_no == order_no
                )
            )
            if order_no
            else None
        )
        if order is None:
            return Decision(
                "REJECTED",
                f"Material held at {p.station_code} is in production, but the hold does not say which order it "
                "was issued to. Quarantine it in Inventory by hand.",
            )
        issued = ctx.db.scalar(
            select(func.coalesce(func.sum(InventoryMovement.quantity), 0)).where(
                InventoryMovement.factory_id == ctx.factory_id,
                InventoryMovement.material_id == m.id,
                InventoryMovement.location == Location.WIP,
                InventoryMovement.ref_type == "sales_order",
                InventoryMovement.ref_id == order.id,
            )
        ) or Decimal(0)
        if issued < p.quantity:
            return Decision(
                "REJECTED",
                f"Order {order.order_no} has {issued:f} {m.uom} of {m.code} issued to it in WIP, less than the "
                f"{p.quantity:f} held. Count the material; the ledger never takes another order's WIP.",
                order.order_no,
            )
        out_ref = ("sales_order", order.id)
    if (have := stock.on_hand(ctx, m, source)) < p.quantity:
        return Decision(
            "REJECTED",
            f"The ledger has {have:f} {m.uom} of {m.code} in {source}, less than the {p.quantity:f} held. "
            "Count the material; the ledger never goes below zero.",
        )
    why = f"Held on the floor after inspection {p.inspection_id} was rejected"
    moves = [
        stock.post(
            ctx,
            m,
            where,
            MovementType.TRANSFER,
            qty,
            key=f"floor-hold:{ctx.factory_id}:{p.batch_code}:{end}",
            ref_type=out_ref[0] if end == "out" else "quality_hold",
            ref_id=out_ref[1] if end == "out" else p.inspection_id,
            unit_cost=m.standard_cost_usd,
            reason=why,
            batch_no=p.batch_code,
        )
        for where, qty, end in ((source, -p.quantity, "out"), (Location.QUARANTINE, p.quantity, "in"))
    ]
    ctx.db.flush()
    held = moves[1]
    affected = _short_orders(ctx, m)
    reason = f"Moved {p.quantity:f} {m.uom} of {m.code} from {source} to quarantine."
    if affected:
        reason += f" Reserved material is now short for {', '.join(affected)}."
    return Decision("POSTED", reason, f"ledger movement {held.id}", held.id, affected)


def decide_released(ctx: Context, p: QualityBatchReleased) -> Decision:
    earlier = _held_before(ctx.db, ctx.factory_id, p.batch_code)
    if earlier is None:
        return Decision("NO_EFFECT", "Nothing of this batch is held in the ledger.")
    return Decision(
        "NO_EFFECT",
        f"Released on the floor{f' by {p.released_by}' if p.released_by else ''}. The stock stays in quarantine "
        "until a release disposition is approved in TextileFlow (Inventory, Quarantine).",
        earlier.ledger_ref,
    )


def record(
    db: Session,
    env: EventEnvelope,
    *,
    batch_code: str,
    movement_id: int | None,
    material_ref: str | None,
    order_ref: str | None,
    from_station: str | None,
    to_station: str,
    observed_at: datetime,
    decision: Decision,
    lineage_id: int | None = None,
) -> FloorObservation:
    """Store the decision and queue the reply to FactoryTrack, in the transaction that applies the event."""
    row = FloorObservation(
        factory_id=env.factory_id,
        event_id=str(env.event_id),
        event_type=env.event_type,
        movement_id=movement_id,
        lineage_id=lineage_id,
        batch_code=batch_code,
        material_ref=material_ref,
        order_ref=order_ref,
        from_station=from_station,
        to_station=to_station,
        observed_at=observed_at,
        decision=decision.decision,
        reason=decision.reason,
        ledger_ref=decision.ledger_ref,
        ledger_movement_id=decision.ledger_movement_id,
    )
    db.add(row)
    reply = build_event(
        InventoryObservationDecided(
            source_event_id=env.event_id,
            source_event_type=env.event_type,  # type: ignore[arg-type]
            batch_code=batch_code,
            movement_id=movement_id,
            decision=decision.decision,  # type: ignore[arg-type]
            reason=decision.reason,
            ledger_ref=decision.ledger_ref,
            affected_orders=list(decision.affected_orders),
            lineage_id=lineage_id,
        ),
        event_type="inventory.observation.decided",
        producer="textileflow",
        factory_id=env.factory_id,
        correlation_id=env.correlation_id,
        causation_id=env.event_id,
        entity_type="batch",
        entity_id=batch_code,
    )
    db.add(
        OutboxEvent(
            factory_id=env.factory_id,
            event_id=str(reply.event_id),
            event_type=reply.event_type,
            envelope=reply.model_dump(mode="json"),
        )
    )
    return row
