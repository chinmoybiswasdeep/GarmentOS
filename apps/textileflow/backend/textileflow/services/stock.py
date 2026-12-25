"""Where TextileFlow reads and moves physical stock: the one authoritative ledger of GarmentOS.

TextileFlow owns the ledger (docs/DECISIONS.md, "TextileFlow keeps the stock ledger"). Every change goes
through this module into the append-only table of services/inventory.py. FactoryTrack observes material
on the floor and publishes what it saw; TextileFlow validates each observation and posts it here once.
VisionQC's rejections reach it the same way. No other application writes stock.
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
    "adapter": "TEXTILEFLOW_LEDGER",
    "label": "TextileFlow ledger, the only stock record in GarmentOS.",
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
