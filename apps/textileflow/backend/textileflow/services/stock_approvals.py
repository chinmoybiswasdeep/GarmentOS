from typing import Any

from ..context import Context
from ..models import StockAdjustment
from ..security import Perm
from . import approvals, inventory


def _post(ctx: Context, row: Any, _comment: str) -> None:
    inventory.post_adjustment(ctx, row)


def _decline(ctx: Context, row: Any, comment: str) -> None:
    ctx.audit("stock.adjustment_declined", "stock_adjustment", row.id, comment=comment)


approvals.HANDLERS["stock_adjustment"] = approvals.Handler(
    StockAdjustment, Perm.STOCK_APPROVE, _post, _decline
)


def request(ctx: Context, row: StockAdjustment, item_code: str) -> None:
    approvals.request(
        ctx,
        "stock_adjustment",
        row.id,
        row.version,
        f"Adjust {item_code} in {row.location} by {row.quantity:f}",
    )
