"""Where TextileFlow reads and moves physical stock.

FactoryTrack owns physical movements and the authoritative stock ledger (docs/MASTER_SPEC.md, section 4).
FactoryTrack is not built yet, so TextileFlow runs with the standalone local adapter: an append-only ledger
in TextileFlow's own database (services/inventory.py). The API and the web app say so wherever stock appears.

When FactoryTrack exists, a second adapter will read balances from its API or a projection and send it
movement requests; TextileFlow will then stop writing physical movements itself. Everything that touches
stock goes through this module, so that switch changes one import, not every caller.
"""

from __future__ import annotations

from .inventory import (
    available,
    lock_items,
    on_hand,
    post,
    post_adjustment,
    propose_adjustment,
    record_count,
    reserved,
    transfer,
)

SOURCE = {
    "adapter": "STANDALONE_LOCAL",
    "label": "Standalone local ledger in TextileFlow. FactoryTrack is not connected.",
}

__all__ = [
    "SOURCE",
    "available",
    "lock_items",
    "on_hand",
    "post",
    "post_adjustment",
    "propose_adjustment",
    "record_count",
    "reserved",
    "transfer",
]
