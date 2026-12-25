"""Material leaves quarantine only through a disposition that a second person with quality rights approves.

Putting material into quarantine is a plain transfer: holding stock back is always safe. Taking it out
is not: released material becomes available to orders, and a return or write-off removes it for good.
So a request records what should happen and why; the ledger changes only when the approval is granted,
and the approval is bound to the request's version (see services/approvals.py).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ..context import Context
from ..errors import DomainError
from ..models import Disposition, Location, Material, MovementType, QuarantineDisposition, Supplier
from ..security import Perm
from . import approvals, stock

ENTITY = "quarantine_disposition"
TITLES = {
    Disposition.RELEASE: "Release {qty} {uom} of {code} from quarantine to the raw store",
    Disposition.RETURN: "Return {qty} {uom} of {code} from quarantine to {supplier}",
    Disposition.WRITE_OFF: "Write off {qty} {uom} of {code} held in quarantine",
}


def _pending_quantity(ctx: Context, material_id: int) -> Decimal:
    """Quantity already asked for by requests that are not yet decided, so two cannot claim the same stock."""
    rows = ctx.db.scalars(
        select(QuarantineDisposition).where(
            QuarantineDisposition.factory_id == ctx.factory_id,
            QuarantineDisposition.material_id == material_id,
            QuarantineDisposition.posted.is_(False),
        )
    )
    return sum(
        (r.quantity for r in rows if approvals.open_request(ctx, ENTITY, r.id)),
        Decimal(0),
    )


def propose(
    ctx: Context,
    material: Material,
    action: Disposition,
    quantity: Decimal,
    reason: str,
    supplier_id: int | None = None,
    evidence: str | None = None,
) -> QuarantineDisposition:
    if quantity <= 0:
        raise DomainError("bad_quantity", "Quantity must be greater than zero")
    supplier = None
    if action == Disposition.RETURN:
        if supplier_id is None:
            raise DomainError("supplier_required", "Say which supplier the material goes back to")
        supplier = ctx.load(Supplier, supplier_id)
    elif supplier_id is not None:
        raise DomainError("supplier_not_expected", "Only a return names a supplier")
    stock.lock_items(ctx, [material])
    held = stock.on_hand(ctx, material, Location.QUARANTINE)
    claimed = _pending_quantity(ctx, material.id)
    if held - claimed < quantity:
        raise DomainError(
            "insufficient_quarantine",
            f"{material.code}: {held:f} {material.uom} in quarantine, {claimed:f} already requested",
            held=str(held),
            claimed=str(claimed),
        )
    row = QuarantineDisposition(
        factory_id=ctx.factory_id,
        material_id=material.id,
        action=action,
        quantity=quantity,
        supplier_id=supplier.id if supplier else None,
        reason=reason,
        evidence=evidence,
        requested_by=ctx.user.id,
        requested_at=datetime.now(UTC),
    )
    ctx.db.add(row)
    ctx.db.flush()
    ctx.audit(
        "quarantine.disposition_requested",
        ENTITY,
        row.id,
        disposition=action,
        quantity=str(quantity),
        material=material.code,
        reason=reason,
    )
    title = TITLES[action].format(
        qty=f"{quantity:f}", uom=material.uom, code=material.code, supplier=supplier.name if supplier else ""
    )
    approvals.request(ctx, ENTITY, row.id, row.version, title)
    return row


def _post(ctx: Context, row: Any, comment: str) -> None:
    material = ctx.db.get_one(Material, row.material_id)
    common: dict[str, Any] = {
        "ref_type": ENTITY,
        "ref_id": row.id,
        "unit_cost": material.standard_cost_usd,
        "reason": row.reason,
    }
    key = f"{ENTITY}:{row.id}"
    if row.action == Disposition.RELEASE:
        stock.transfer(ctx, material, Location.QUARANTINE, Location.RAW, row.quantity, key=key, **common)
    else:
        kind = MovementType.RETURN if row.action == Disposition.RETURN else MovementType.SCRAP
        stock.post(ctx, material, Location.QUARANTINE, kind, -row.quantity, key=key, **common)
    row.posted = True
    ctx.audit("quarantine.disposition_posted", ENTITY, row.id, disposition=row.action, comment=comment)


def _decline(ctx: Context, row: Any, comment: str) -> None:
    ctx.audit("quarantine.disposition_declined", ENTITY, row.id, comment=comment)


approvals.HANDLERS[ENTITY] = approvals.Handler(QuarantineDisposition, Perm.QUARANTINE_DECIDE, _post, _decline)
