"""Who receives which event. A producer's relay sends each event to every consumer listed for its type."""

from __future__ import annotations

import os

SUBSCRIPTIONS: dict[str, tuple[str, ...]] = {
    # TextileFlow's orders, so FactoryTrack can show what a batch is for and flag cancelled orders.
    "order.created": ("factorytrack",),
    "order.approved": ("factorytrack",),
    "order.updated": ("factorytrack",),
    "order.cancelled": ("factorytrack",),
    # FactoryTrack's batches, so TextileFlow can show where an order's material is.
    "material.received": ("textileflow",),
    "material.moved": ("textileflow",),
    "material.split": ("textileflow",),
    "material.merged": ("textileflow",),
    "material.consumed": ("textileflow",),
    # TextileFlow's decision on each observation, so FactoryTrack shows its posting status.
    "inventory.observation.decided": ("factorytrack",),
    "quality.batch.quarantined": ("textileflow",),
    "quality.batch.released": ("textileflow",),
    # VisionQC's results: TextileFlow shows them on the order; FactoryTrack holds a rejected batch.
    "quality.inspection.completed": ("textileflow",),
    "quality.review.completed": ("textileflow", "factorytrack"),
}

# Who may publish each event type. A consumer refuses an event that names any other producer, so one
# service that holds the shared secret still cannot pass off, say, a review decision as VisionQC's.
PUBLISHERS: dict[str, str] = {
    "order.created": "textileflow",
    "order.approved": "textileflow",
    "order.updated": "textileflow",
    "order.cancelled": "textileflow",
    "material.requirement.created": "textileflow",
    "inventory.updated": "textileflow",
    "invoice.reconciliation.completed": "textileflow",
    "procurement.requested": "textileflow",
    "procurement.approved": "textileflow",
    "production.schedule.created": "textileflow",
    "production.order.released": "textileflow",
    "inventory.observation.decided": "textileflow",
    "material.received": "factorytrack",
    "material.moved": "factorytrack",
    "material.split": "factorytrack",
    "material.merged": "factorytrack",
    "material.consumed": "factorytrack",
    "quality.batch.quarantined": "factorytrack",
    "quality.batch.released": "factorytrack",
    "quality.inspection.completed": "visionqc",
    "quality.review.completed": "visionqc",
}

DEFAULT_URLS = {
    "textileflow": "http://127.0.0.1:8010",
    "visionqc": "http://127.0.0.1:8020",
    "factorytrack": "http://127.0.0.1:8030",
}


def consumer_url(name: str) -> str:
    """Base URL of a consumer, overridable as GARMENTOS_<NAME>_URL (the browser tests use other ports)."""
    return os.environ.get(f"GARMENTOS_{name.upper()}_URL", DEFAULT_URLS[name]).rstrip("/")
