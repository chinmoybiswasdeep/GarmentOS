"""Material genealogy: what each batch was made from and what became of it.

Every change in what a batch is goes through `record`, which writes one append-only lineage event and its
entries: quantities into (IN) or out of (OUT) named batches. A batch's quantity is always its IN total less
its OUT total, so the quantities can be checked from the entries alone (`check`).

| Operation | Entries | Rule |
|---|---|---|
| RECEIVE | IN to the new batch | registration (`services.register_batch`) |
| SPLIT | OUT of the parent, IN to each new part | same unit; the parts and what stays equal what was there |
| MERGE | OUT of each input, IN to the new batch | same material, unit and station; the new batch holds the total |
| CONSUME | OUT of each input | at a production station; nothing is made under a new label |
| PRODUCE | OUT of each input, IN to the new batch | at a production station; the new batch has its own unit |
| REWORK | OUT of the batch for the scrap, if any | what is left is what passed the rework |
| SHIP | OUT of the batch, all of it | at dispatch |

New batches always get new labels, so no batch can become its own ancestor; `check` verifies that too.
A batch on hold, or already gone, cannot be split, merged, used or shipped.

Splits, merges and consumption are announced to TextileFlow (`material.split`, `.merged`, `.consumed`),
which keeps the stock ledger and answers with its decision. The batch a production step makes is announced
as `material.received`, like any new batch. Rework scrap and shipping are recorded here only: TextileFlow
books finished goods and shipments by order.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from garmentos_contracts.events import (
    ConsumedInput,
    LotPart,
    MaterialConsumed,
    MaterialMerged,
    MaterialReceived,
    MaterialSplit,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import services
from .context import Context
from .errors import Conflict, DomainError
from .identity import Perm
from .models import (
    Batch,
    LineageEntry,
    LineageEvent,
    LineagePosting,
    Movement,
    MovementPosting,
    Station,
    now,
)

PRODUCTION = {"CUTTING", "SEWING", "FINISHING", "PACKAGING"}
GONE = services.GONE
CREATES = {"RECEIVE", "SPLIT", "MERGE", "PRODUCE"}  # operations that bring a new batch into being
MAX_PARTS = 50
CLOSES = {
    "SPLIT": "SPLIT",
    "MERGE": "MERGED",
    "CONSUME": "CONSUMED",
    "PRODUCE": "CONSUMED",
    "SHIP": "SHIPPED",
}


@dataclass(frozen=True)
class Entry:
    batch: Batch
    direction: str
    quantity: Decimal


def record(
    db: Session,
    factory_id: int,
    op: str,
    station_id: int,
    user_id: int | None,
    user_name: str,
    entries: list[Entry],
    note: str | None = None,
    at: datetime | None = None,
    *,
    apply: bool = True,
) -> LineageEvent:
    """Write one lineage event and its entries, and apply them to the batches' quantities (`apply=False`
    when the batch was just registered with its quantity)."""
    event = LineageEvent(
        factory_id=factory_id,
        op=op,
        station_id=station_id,
        user_id=user_id,
        user_name=user_name,
        note=note,
        at=at or now(),
    )
    db.add(event)
    db.flush()
    for e in entries:
        db.add(
            LineageEntry(
                event_id=event.id,
                factory_id=factory_id,
                batch_id=e.batch.id,
                direction=e.direction,
                quantity=e.quantity,
                uom=e.batch.uom,
            )
        )
        if apply:
            e.batch.quantity += e.quantity if e.direction == "IN" else -e.quantity
            if e.batch.quantity == 0:  # gone, in the same write, so the batch is never empty and available
                e.batch.status = CLOSES[op]
    db.flush()
    return event


# --- checks on input ---------------------------------------------------------------------------------------
def _qty(value: Decimal | str | int, what: str) -> Decimal:
    q = Decimal(str(value))
    if not q.is_finite() or q <= 0:
        raise DomainError("bad_quantity", f"{what}: the quantity must be above zero")
    if q.as_tuple().exponent < -3:  # type: ignore[operator]
        raise DomainError("bad_quantity", f"{what}: at most three decimal places")
    return q.quantize(Decimal("0.001"))


def _usable(b: Batch) -> None:
    if b.status == "QUARANTINED":
        raise Conflict(
            "on_hold", f"{b.code} is on hold after a rejected inspection; release it before changing it"
        )
    if b.status in GONE:
        raise Conflict("gone", f"{b.code} no longer exists on the floor ({b.status.lower()})")


def _new_code(ctx: Context, code: str, taken: set[str]) -> str:
    code = code.strip().upper()
    if not services.CODE.fullmatch(code):
        raise DomainError("bad_code", f"{code or 'A new label'}: 3 to 40 capital letters, digits or hyphens")
    if code in taken or ctx.db.scalar(
        select(Batch.id).where(Batch.factory_id == ctx.factory_id, Batch.code == code)
    ):
        raise Conflict("duplicate_code", f"A batch {code} already exists")
    taken.add(code)
    return code


def _note(note: str) -> str:
    if len(note.strip()) < 3:
        raise DomainError("note_required", "Say in a few words what was done")
    return note.strip()[:500]


def _create(
    ctx: Context,
    code: str,
    *,
    description: str,
    station: Station,
    uom: str,
    material_ref: str | None,
    order_ref: str | None,
    at: datetime,
    lineage: str,
) -> Batch:
    """A batch that a split, merge or production step brings into being, with zero quantity until its IN
    entry is recorded, and a LINEAGE movement so its history starts where it was made."""
    batch = Batch(
        factory_id=ctx.factory_id,
        code=code,
        description=description[:200],
        material_ref=material_ref,
        order_ref=order_ref,
        quantity=Decimal(0),
        uom=uom,
        status="SPLIT",  # placeholder while the quantity is zero; set to AVAILABLE once it holds something
        station_id=station.id,
        last_moved_at=at,
        registered_by=ctx.user.id,
        registered_by_name=ctx.user.name,
    )
    ctx.db.add(batch)
    ctx.db.flush()
    m = Movement(
        factory_id=ctx.factory_id,
        batch_id=batch.id,
        to_station_id=station.id,
        moved_at=at,
        source="LINEAGE",
        user_id=ctx.user.id,
        note=lineage,
    )
    ctx.db.add(m)
    ctx.db.flush()
    return batch


def _not_sent(ctx: Context, batch: Batch, why: str) -> None:
    """The new batch's first movement is not an observation of its own: TextileFlow decides the lineage event."""
    m = ctx.db.scalars(
        select(Movement).where(Movement.batch_id == batch.id, Movement.source == "LINEAGE")
    ).one()
    ctx.db.add(MovementPosting(movement_id=m.id, factory_id=ctx.factory_id, decision="NOT_SENT", reason=why))


# --- operations ----------------------------------------------------------------------------------------
def split(ctx: Context, code: str, parts: list[tuple[str, Decimal]], note: str) -> dict:
    """Divide a batch into new labelled batches at the same station. What is not given to a part stays."""
    ctx.require(Perm.MOVE)
    note = _note(note)
    if not parts or len(parts) > MAX_PARTS:
        raise DomainError("bad_parts", f"Give between 1 and {MAX_PARTS} new batches")
    parent = services._batch(ctx, code, lock=True)
    _usable(parent)
    taken: set[str] = set()
    named = [(_new_code(ctx, c, taken), _qty(q, c)) for c, q in parts]
    total = sum((q for _, q in named), Decimal(0))
    if total > parent.quantity:
        raise DomainError(
            "more_than_there",
            f"The parts add up to {total} {parent.uom}; {parent.code} holds {parent.quantity} {parent.uom}",
        )
    station = ctx.db.get_one(Station, parent.station_id)
    at = max(now(), parent.last_moved_at)
    children = [
        _create(
            ctx,
            c,
            description=parent.description,
            station=station,
            uom=parent.uom,
            material_ref=parent.material_ref,
            order_ref=parent.order_ref,
            at=at,
            lineage=f"Split from {parent.code}",
        )
        for c, _ in named
    ]
    entries = [Entry(parent, "OUT", total)] + [
        Entry(child, "IN", q) for child, (_, q) in zip(children, named, strict=True)
    ]
    event = record(ctx.db, ctx.factory_id, "SPLIT", station.id, ctx.user.id, ctx.user.name, entries, note, at)
    for child in children:
        child.status = "AVAILABLE"
        _not_sent(ctx, child, f"Made by split {event.id}; TextileFlow decides the split itself.")
    ctx.audit(
        "batch.split",
        "batch",
        parent.code,
        lineage_id=event.id,
        parts={c: str(q) for c, q in named},
        remaining=str(parent.quantity),
        note=note,
    )
    ctx.emit(
        "material.split",
        MaterialSplit(
            lineage_id=event.id,
            batch_code=parent.code,
            material_ref=parent.material_ref,
            order_ref=parent.order_ref,
            uom=parent.uom,
            parts=[LotPart(batch_code=c, quantity=q) for c, q in named],
            remaining=parent.quantity,
            station_code=station.code,
            station_kind=station.kind,
            at=at,
        ),
        "batch",
        parent.code,
    )
    return lineage_view(ctx, parent.code)


def merge(
    ctx: Context, inputs: list[tuple[str, Decimal]], code: str, note: str, description: str = ""
) -> dict:
    """Put quantities of several batches of one material, unit and station under one new label."""
    ctx.require(Perm.MOVE)
    note = _note(note)
    if len(inputs) < 2 or len(inputs) > MAX_PARTS:
        raise DomainError("bad_parts", f"Merge between 2 and {MAX_PARTS} batches")
    if len({c.strip().upper() for c, _ in inputs}) != len(inputs):
        raise DomainError("repeated_input", "Name each batch once")
    # Lock in a fixed order, so two merges of the same batches cannot wait on each other.
    rows = sorted(
        ((services._batch(ctx, c, lock=True), _qty(q, c)) for c, q in inputs), key=lambda r: r[0].id
    )
    for b, q in rows:
        _usable(b)
        if q > b.quantity:
            raise DomainError("more_than_there", f"{b.code} holds {b.quantity} {b.uom}, not {q}")
    first = rows[0][0]
    for key, what in (
        (lambda b: b.material_ref, "material"),
        (lambda b: b.uom, "unit"),
        (lambda b: b.station_id, "station"),
    ):
        if len({key(b) for b, _ in rows}) != 1:
            raise DomainError("not_alike", f"Only batches of the same {what} can be merged")
    new_code = _new_code(ctx, code, set())
    station = ctx.db.get_one(Station, first.station_id)
    orders = {b.order_ref for b, _ in rows}
    at = max([now()] + [b.last_moved_at for b, _ in rows])
    child = _create(
        ctx,
        new_code,
        description=description.strip() or f"{first.description} (merged)",
        station=station,
        uom=first.uom,
        material_ref=first.material_ref,
        order_ref=orders.pop() if len(orders) == 1 else None,
        at=at,
        lineage="Merged from " + ", ".join(b.code for b, _ in rows),
    )
    total = sum((q for _, q in rows), Decimal(0))
    entries = [Entry(b, "OUT", q) for b, q in rows] + [Entry(child, "IN", total)]
    event = record(ctx.db, ctx.factory_id, "MERGE", station.id, ctx.user.id, ctx.user.name, entries, note, at)
    child.status = "AVAILABLE"
    _not_sent(ctx, child, f"Made by merge {event.id}; TextileFlow decides the merge itself.")
    ctx.audit(
        "batch.merged",
        "batch",
        new_code,
        lineage_id=event.id,
        inputs={b.code: str(q) for b, q in rows},
        note=note,
    )
    ctx.emit(
        "material.merged",
        MaterialMerged(
            lineage_id=event.id,
            batch_code=new_code,
            material_ref=child.material_ref,
            order_ref=child.order_ref,
            uom=child.uom,
            quantity=total,
            inputs=[LotPart(batch_code=b.code, quantity=q) for b, q in rows],
            station_code=station.code,
            station_kind=station.kind,
            at=at,
        ),
        "batch",
        new_code,
    )
    return lineage_view(ctx, new_code)


@dataclass(frozen=True)
class Output:
    code: str
    description: str
    quantity: Decimal
    uom: str
    order_ref: str | None = None


def produce(
    ctx: Context,
    station_code: str,
    inputs: list[tuple[str, Decimal]],
    note: str,
    output: Output | None = None,
) -> dict:
    """Use batches at a production station, wholly or in part, and optionally label what was made from them.
    The output has its own unit: metres of fabric become pieces, so only the inputs are checked against
    what they held."""
    ctx.require(Perm.MOVE)
    note = _note(note)
    if not inputs or len(inputs) > MAX_PARTS:
        raise DomainError("bad_parts", f"Use between 1 and {MAX_PARTS} batches")
    if len({c.strip().upper() for c, _ in inputs}) != len(inputs):
        raise DomainError("repeated_input", "Name each batch once")
    station = services._station(ctx, station_code)
    if station.kind not in PRODUCTION:
        raise DomainError("not_production", f"{station.code} is not a production station")
    rows = sorted(
        ((services._batch(ctx, c, lock=True), _qty(q, c)) for c, q in inputs), key=lambda r: r[0].id
    )
    for b, q in rows:
        _usable(b)
        if b.station_id != station.id:
            raise Conflict("elsewhere", f"{b.code} is not at {station.code}; move it there first")
        if q > b.quantity:
            raise DomainError("more_than_there", f"{b.code} holds {b.quantity} {b.uom}, not {q}")
    at = max([now()] + [b.last_moved_at for b, _ in rows])
    entries = [Entry(b, "OUT", q) for b, q in rows]
    child = None
    if output is not None:
        if output.uom not in services.UNITS:
            raise DomainError("bad_unit", f"Unit must be one of {', '.join(sorted(services.UNITS))}")
        if not output.description.strip():
            raise DomainError("description_required", "Describe what was made")
        made = _qty(output.quantity, output.code)
        orders = {b.order_ref for b, _ in rows} - {None}
        order_ref = (output.order_ref or "").strip() or (orders.pop() if len(orders) == 1 else None)
        child = _create(
            ctx,
            _new_code(ctx, output.code, set()),
            description=output.description.strip(),
            station=station,
            uom=output.uom,
            material_ref=None,  # what a production step makes is not raw material in TextileFlow's ledger
            order_ref=order_ref,
            at=at,
            lineage="Made from " + ", ".join(b.code for b, _ in rows),
        )
        entries.append(Entry(child, "IN", made))
    op = "PRODUCE" if child else "CONSUME"
    event = record(ctx.db, ctx.factory_id, op, station.id, ctx.user.id, ctx.user.name, entries, note, at)
    order_refs = {b.order_ref for b, _ in rows} - {None}
    ctx.emit(
        "material.consumed",
        MaterialConsumed(
            lineage_id=event.id,
            inputs=[
                ConsumedInput(batch_code=b.code, material_ref=b.material_ref, quantity=q, uom=b.uom)
                for b, q in rows
            ],
            output_batch=child.code if child else None,
            order_ref=child.order_ref if child else (order_refs.pop() if len(order_refs) == 1 else None),
            station_code=station.code,
            station_kind=station.kind,
            at=at,
        ),
        "batch",
        rows[0][0].code,
    )
    if child is not None:
        child.status = "AVAILABLE"
        m = ctx.db.scalars(select(Movement).where(Movement.batch_id == child.id)).one()
        ctx.emit(
            "material.received",
            MaterialReceived(
                batch_code=child.code,
                description=child.description,
                material_ref=None,
                order_ref=child.order_ref,
                quantity=child.quantity,
                uom=child.uom,
                station_code=station.code,
                received_at=at,
                movement_id=m.id,
                station_kind=station.kind,
            ),
            "batch",
            child.code,
        )
    ctx.audit(
        "batch.produced" if child else "batch.consumed",
        "batch",
        child.code if child else rows[0][0].code,
        lineage_id=event.id,
        inputs={b.code: str(q) for b, q in rows},
        output=child.code if child else None,
        note=note,
    )
    return lineage_view(ctx, child.code if child else rows[0][0].code)


def rework(ctx: Context, code: str, passed: Decimal, note: str) -> dict:
    """A batch was reworked; `passed` is what is left after it. The difference is recorded as scrap."""
    ctx.require(Perm.MOVE)
    note = _note(note)
    b = services._batch(ctx, code, lock=True)
    _usable(b)
    station = ctx.db.get_one(Station, b.station_id)
    if station.kind not in PRODUCTION | {"QC"}:
        raise DomainError("not_production", f"{b.code} is at {station.code}, where nothing is reworked")
    good = _qty(passed, b.code)
    if good > b.quantity:
        raise DomainError("more_than_there", f"{b.code} holds {b.quantity} {b.uom}; {good} cannot pass")
    scrap = b.quantity - good
    entries = [Entry(b, "OUT", scrap)] if scrap else []
    event = record(ctx.db, ctx.factory_id, "REWORK", station.id, ctx.user.id, ctx.user.name, entries, note)
    ctx.audit(
        "batch.reworked", "batch", b.code, lineage_id=event.id, passed=str(good), scrap=str(scrap), note=note
    )
    return lineage_view(ctx, b.code)


def ship(ctx: Context, code: str, note: str) -> dict:
    """The whole batch left the factory from dispatch. Split it first to ship part of it."""
    ctx.require(Perm.MOVE)
    note = _note(note)
    b = services._batch(ctx, code, lock=True)
    _usable(b)
    station = ctx.db.get_one(Station, b.station_id)
    if station.kind != "DISPATCH":
        raise Conflict("not_at_dispatch", f"{b.code} is at {station.code}; it ships from dispatch")
    event = record(
        ctx.db,
        ctx.factory_id,
        "SHIP",
        station.id,
        ctx.user.id,
        ctx.user.name,
        [Entry(b, "OUT", b.quantity)],
        note,
    )
    ctx.audit("batch.shipped", "batch", b.code, lineage_id=event.id, note=note)
    return lineage_view(ctx, b.code)


# --- reading -------------------------------------------------------------------------------------------
def _posting(p: LineagePosting | None, op: str) -> dict | None:
    if op not in ("SPLIT", "MERGE", "CONSUME", "PRODUCE"):
        return None  # not announced to TextileFlow
    if p is None:
        return {"status": "PENDING", "reason": None, "ledger_ref": None, "decided_at": None}
    return {"status": p.decision, "reason": p.reason, "ledger_ref": p.ledger_ref, "decided_at": p.decided_at}


def lineage_view(ctx: Context, code: str, depth: int = 6) -> dict:
    """A batch's own quantity history, and the batches it came from and went into, `depth` steps each way."""
    ctx.require(Perm.READ)
    b = services._batch(ctx, code)
    codes = services._codes(ctx)
    by_id: dict[int, Batch] = {b.id: b}

    def load(ids: set[int]) -> None:
        missing = ids - by_id.keys()
        if missing:
            by_id.update({x.id: x for x in ctx.db.scalars(select(Batch).where(Batch.id.in_(missing)))})

    def edges(ids: set[int], towards: str) -> list[tuple[int, int, int]]:
        """(from batch, to batch, event) for events in which the given batches were OUT (towards children)
        or IN (towards parents)."""
        mine, other = ("OUT", "IN") if towards == "children" else ("IN", "OUT")
        a, z = LineageEntry.__table__.alias("a"), LineageEntry.__table__.alias("z")
        rows = ctx.db.execute(
            select(a.c.batch_id, z.c.batch_id, a.c.event_id)
            .join(z, (z.c.event_id == a.c.event_id) & (z.c.direction == other))
            .where(a.c.batch_id.in_(ids), a.c.direction == mine)
        ).all()
        return [(x, y, e) if towards == "children" else (y, x, e) for x, y, e in rows]

    found: dict[str, list[tuple[int, int, int]]] = {"parents": [], "children": []}
    for towards in ("parents", "children"):
        frontier = {b.id}
        seen = {b.id}
        for _ in range(depth):
            step = edges(frontier, towards)
            found[towards] += step
            nxt = {(p if towards == "parents" else c) for p, c, _ in step} - seen
            seen |= nxt
            frontier = nxt
            if not frontier:
                break
        load(seen)

    events = ctx.db.execute(
        select(LineageEvent, LineagePosting)
        .outerjoin(LineagePosting, LineagePosting.lineage_id == LineageEvent.id)
        .where(LineageEvent.id.in_(select(LineageEntry.event_id).where(LineageEntry.batch_id == b.id)))
        .order_by(LineageEvent.at, LineageEvent.id)
    ).all()
    mine = {
        (e.event_id, e.direction): e
        for e in ctx.db.scalars(select(LineageEntry).where(LineageEntry.batch_id == b.id))
    }
    # Every entry of these events, so each line can name the other batches involved.
    others: dict[int, list[LineageEntry]] = {}
    for e in ctx.db.scalars(
        select(LineageEntry).where(LineageEntry.event_id.in_([ev.id for ev, _ in events]))
    ):
        others.setdefault(e.event_id, []).append(e)
    load({e.batch_id for es in others.values() for e in es})

    def node(x: Batch) -> dict:
        return {
            "code": x.code,
            "description": x.description,
            "material_ref": x.material_ref,
            "quantity": str(x.quantity),
            "uom": x.uom,
            "status": x.status,
            "station": codes[x.station_id],
        }

    def link(p: int, c: int, e: int) -> dict:
        return {"from": by_id[p].code, "to": by_id[c].code, "event": e}

    balance = Decimal(0)
    history = []
    for ev, posting in events:
        into, out = mine.get((ev.id, "IN")), mine.get((ev.id, "OUT"))
        change = (into.quantity if into else Decimal(0)) - (out.quantity if out else Decimal(0))
        balance += change
        history.append(
            {
                "id": ev.id,
                "op": ev.op,
                "at": ev.at,
                "station": codes[ev.station_id],
                "by": ev.user_name,
                "note": ev.note,
                "change": str(change),
                "balance": str(balance),
                "with": [
                    {
                        "code": by_id[o.batch_id].code,
                        "direction": o.direction,
                        "quantity": str(o.quantity),
                        "uom": o.uom,
                    }
                    for o in others.get(ev.id, [])
                    if o.batch_id != b.id
                ],
                "posting": _posting(posting, ev.op),
            }
        )
    return {
        "batch": node(b),
        "history": history,
        "balanced": balance == b.quantity,
        "parents": [link(*x) for x in sorted(set(found["parents"]), key=lambda t: t[2])],
        "children": [link(*x) for x in sorted(set(found["children"]), key=lambda t: t[2])],
        "batches": {x.code: node(x) for x in by_id.values()},
    }


def check(ctx: Context) -> dict:
    """Verify, from the entries alone, that quantities are conserved and lineage has no cycles.

    1. Each batch's quantity equals its IN total less its OUT total, and is never below zero.
    2. Each batch was brought into being exactly once (RECEIVE, SPLIT, MERGE or PRODUCE), first.
    3. In a split or merge, what went out equals what came in, in one unit.
    4. Each operation has the entries its kind allows.
    5. A batch at zero has gone (split, merged, consumed or shipped); one above zero has not.
    6. Following lineage from any batch never comes back to it.
    """
    ctx.require(Perm.READ)
    problems: list[str] = []
    batches = {b.id: b for b in ctx.db.scalars(select(Batch).where(Batch.factory_id == ctx.factory_id))}
    events = {
        e.id: e for e in ctx.db.scalars(select(LineageEvent).where(LineageEvent.factory_id == ctx.factory_id))
    }
    entries = list(
        ctx.db.scalars(
            select(LineageEntry).where(LineageEntry.factory_id == ctx.factory_id).order_by(LineageEntry.id)
        )
    )
    by_event: dict[int, list[LineageEntry]] = {}
    totals: dict[int, Decimal] = {}
    for e in entries:
        by_event.setdefault(e.event_id, []).append(e)
        totals[e.batch_id] = totals.get(e.batch_id, Decimal(0)) + (
            e.quantity if e.direction == "IN" else -e.quantity
        )
        if e.uom != batches[e.batch_id].uom:
            problems.append(
                f"Event {e.event_id}: entry for {batches[e.batch_id].code} in {e.uom}, batch in {batches[e.batch_id].uom}"
            )

    for b in batches.values():
        t = totals.get(b.id, Decimal(0))
        if t != b.quantity:
            problems.append(f"{b.code}: holds {b.quantity} {b.uom}, its entries add up to {t}")
        if b.quantity < 0:
            problems.append(f"{b.code}: below zero")
        if (b.quantity == 0) != (b.status in GONE):
            problems.append(f"{b.code}: {b.quantity} {b.uom} but status {b.status}")

    created: dict[int, list[int]] = {}
    first_event: dict[int, int] = {}
    for eid in sorted(events):
        for e in by_event.get(eid, []):
            first_event.setdefault(e.batch_id, eid)
            if e.direction == "IN" and events[eid].op in CREATES:
                created.setdefault(e.batch_id, []).append(eid)
    for bid, b in batches.items():
        made = created.get(bid, [])
        if len(made) != 1:
            problems.append(f"{b.code}: brought into being {len(made)} times")
        elif first_event.get(bid) != made[0]:
            problems.append(f"{b.code}: has entries before the event that made it")

    rules = {  # op: (OUT entries allowed, IN entries allowed)
        "RECEIVE": ((0, 0), (1, 1)),
        "SPLIT": ((1, 1), (1, MAX_PARTS)),
        "MERGE": ((2, MAX_PARTS), (1, 1)),
        "CONSUME": ((1, MAX_PARTS), (0, 0)),
        "PRODUCE": ((1, MAX_PARTS), (1, 1)),
        "REWORK": ((0, 1), (0, 0)),
        "SHIP": ((1, 1), (0, 0)),
    }
    for eid, ev in events.items():
        es = by_event.get(eid, [])
        outs = [e for e in es if e.direction == "OUT"]
        ins = [e for e in es if e.direction == "IN"]
        (olo, ohi), (ilo, ihi) = rules[ev.op]
        if not (olo <= len(outs) <= ohi and ilo <= len(ins) <= ihi):
            problems.append(f"Event {eid} ({ev.op}): {len(outs)} out and {len(ins)} in")
        if ev.op in ("SPLIT", "MERGE"):
            if len({e.uom for e in es}) > 1:
                problems.append(f"Event {eid} ({ev.op}): more than one unit")
            if sum((e.quantity for e in outs), Decimal(0)) != sum((e.quantity for e in ins), Decimal(0)):
                problems.append(f"Event {eid} ({ev.op}): out and in differ")

    children: dict[int, set[int]] = {}
    for es in by_event.values():
        for o in (e for e in es if e.direction == "OUT"):
            for i in (e for e in es if e.direction == "IN"):
                children.setdefault(o.batch_id, set()).add(i.batch_id)
    state: dict[int, int] = {}  # 1 on the current path, 2 done

    def visit(start: int) -> bool:
        stack = [(start, iter(children.get(start, ())))]
        state[start] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
            elif state.get(nxt) == 1:
                return True
            elif nxt not in state:
                state[nxt] = 1
                stack.append((nxt, iter(children.get(nxt, ()))))
        return False

    for bid in list(children):
        if bid not in state and visit(bid):
            problems.append(f"Lineage through {batches[bid].code} comes back to itself")
            break

    return {
        "batches": len(batches),
        "events": len(events),
        "entries": len(entries),
        "edges": sum(len(v) for v in children.values()),
        "problems": problems,
        "ok": not problems,
        "checked_at": now(),
    }


def postings(ctx: Context) -> dict:
    """How many announced lineage events TextileFlow has answered, by decision."""
    ctx.require(Perm.READ)
    announced = ctx.db.scalar(
        select(func.count(LineageEvent.id)).where(
            LineageEvent.factory_id == ctx.factory_id,
            LineageEvent.op.in_(("SPLIT", "MERGE", "CONSUME", "PRODUCE")),
        )
    )
    by = dict(
        ctx.db.execute(
            select(LineagePosting.decision, func.count())
            .where(LineagePosting.factory_id == ctx.factory_id)
            .group_by(LineagePosting.decision)
        ).all()
    )
    return {"announced": announced, "decided": by, "pending": (announced or 0) - sum(by.values())}


def recent(ctx: Context, limit: int = 50) -> list[dict]:
    """The latest lineage events in the factory, newest first, with the batches each touched."""
    ctx.require(Perm.READ)
    codes = services._codes(ctx)
    rows = ctx.db.execute(
        select(LineageEvent, LineagePosting)
        .outerjoin(LineagePosting, LineagePosting.lineage_id == LineageEvent.id)
        .where(LineageEvent.factory_id == ctx.factory_id, LineageEvent.op != "RECEIVE")
        .order_by(LineageEvent.id.desc())
        .limit(min(max(limit, 1), 200))
    ).all()
    ids = [ev.id for ev, _ in rows]
    entries = ctx.db.execute(
        select(LineageEntry, Batch.code)
        .join(Batch, Batch.id == LineageEntry.batch_id)
        .where(LineageEntry.event_id.in_(ids))
        .order_by(LineageEntry.id)
    ).all()
    by: dict[int, list[dict]] = {}
    for e, code in entries:
        by.setdefault(e.event_id, []).append(
            {"code": code, "direction": e.direction, "quantity": str(e.quantity), "uom": e.uom}
        )
    return [
        {
            "id": ev.id,
            "op": ev.op,
            "at": ev.at,
            "station": codes[ev.station_id],
            "by": ev.user_name,
            "note": ev.note,
            "entries": by.get(ev.id, []),
            "posting": _posting(p, ev.op),
        }
        for ev, p in rows
    ]
