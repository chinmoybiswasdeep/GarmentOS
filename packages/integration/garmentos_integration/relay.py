"""Publish one application's outbox: send each unpublished event to every subscriber, at least once.

An event is marked published only when every subscriber accepted it (2xx). A failure is retried with
exponential backoff (2, 4, 8 ... seconds after the last try, then every MAX_BACKOFF_S), each wait lengthened
by up to JITTER, fixed per event, so events that failed together do not all retry at the same moment when a
consumer comes back. After MAX_ATTEMPTS, about a day of failures, the event is set aside as dead with its last
error, for a person to look at and replay (delivery.replay). Consumers ignore repeats, so sending twice is safe.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import Engine, func, literal_column, or_, select
from sqlalchemy.orm import Session

from .routes import SUBSCRIPTIONS, consumer_url
from .signing import PRODUCER, REQUESTED_WITH, SIGNATURE, sign

MAX_BACKOFF_S = 300  # a consumer that comes back is reached within five minutes
MAX_ATTEMPTS = 296  # 2 + 4 + ... + 256 s, then 288 tries 300 s apart: about 24 hours before giving up
JITTER = 0.25  # up to a quarter more wait, the same for every retry of one event


def jitter_share(row_id: Any) -> Any:
    """The event's extra share of each wait, 0 to JITTER, spread evenly over consecutive ids."""
    return (row_id * 7919 % 1000) * (JITTER / 1000)


def backoff_s(attempts: int, row_id: int) -> float:
    """Seconds to wait after the last try (Python form of the relay's SQL, for tests and the docs)."""
    return min(2**attempts, MAX_BACKOFF_S) * (1 + jitter_share(row_id))


def relay_once(
    engine: Engine,
    outbox: Any,
    producer: str,
    secret: str,
    client: httpx.Client,
    limit: int = 100,
) -> dict[str, int]:
    """One pass over the outbox. `outbox` is the producer's OutboxEvent model (with attempts, last_error,
    last_attempt_at, published_at and dead_at columns)."""
    counts = {"published": 0, "failed": 0, "dead": 0}
    now = datetime.now(UTC)
    with Session(engine) as db, db.begin():
        rows = db.scalars(
            select(outbox)
            .where(outbox.published_at.is_(None), outbox.dead_at.is_(None))
            .where(  # due: never tried, or backoff_s(attempts, id) seconds since the last try
                or_(
                    outbox.last_attempt_at.is_(None),
                    outbox.last_attempt_at
                    + func.least(func.power(2, outbox.attempts), MAX_BACKOFF_S)
                    * (1 + jitter_share(outbox.id))
                    * literal_column("interval '1 second'")
                    <= now,
                )
            )
            .order_by(outbox.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for row in rows:
            body = json.dumps(row.envelope, separators=(",", ":"), sort_keys=True).encode()
            headers = {
                "Content-Type": "application/json",
                PRODUCER: producer,
                SIGNATURE: sign(secret, producer, body),
                "X-Requested-With": REQUESTED_WITH,
                "X-Correlation-ID": str(row.envelope.get("correlation_id", ""))[:64],
            }
            errors = []
            for consumer in SUBSCRIPTIONS.get(row.event_type, ()):
                try:
                    r = client.post(f"{consumer_url(consumer)}/api/v1/events", content=body, headers=headers)
                    if not 200 <= r.status_code < 300:
                        errors.append(f"{consumer}: HTTP {r.status_code} {r.text[:200]}")
                except httpx.HTTPError as e:
                    errors.append(f"{consumer}: {type(e).__name__}: {e}")
            row.last_attempt_at = now
            if not errors:
                row.published_at = now
                row.last_error = None
                counts["published"] += 1
                continue
            row.attempts += 1
            row.last_error = "; ".join(errors)[:2000]
            if row.attempts >= MAX_ATTEMPTS:
                row.dead_at = now
                counts["dead"] += 1
            else:
                counts["failed"] += 1
    return counts
