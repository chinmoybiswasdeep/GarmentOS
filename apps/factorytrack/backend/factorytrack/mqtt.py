"""Device readings over MQTT: the floor's readers publish to a broker, and this worker stores what they report.

Topics: `garmentos/<factory_id>/devices/<device_code>/scans` (a JSON read, as POST /device/scans takes it) and
`.../heartbeat` (any body). A device logs in to the broker with its code and the same credential it uses over
HTTP (`device_token`), and the broker lets it publish only under its own topic, so the topic names the sender.
The worker logs in as `factorytrack-ingest`, subscribes with QoS 1, and handles each message in its own
transaction: the read is stored (or found to be a repeat of the same event id) before the broker is answered,
so a crash means the broker sends it again and the repeat changes nothing.

A message that changes nothing for a reason a person should see (unknown device, unreadable body, a device
sending faster than RATE_PER_S, a read the server refuses) is kept in `device_message_refused`.

    python -m factorytrack.mqtt [--url mqtt://127.0.0.1:18830]
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import paho.mqtt.client as paho
from paho.mqtt.enums import CallbackAPIVersion
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services
from .config import get_settings
from .db import get_engine
from .errors import DomainError
from .models import Device, DeviceMessageRefused

log = logging.getLogger("factorytrack.mqtt")

TOPICS = "garmentos/+/devices/+/+"
INGEST_USER = "factorytrack-ingest"
RATE_PER_S = 10.0  # a reader's sustained rate; a QR scanner reads a few labels a minute
BURST = 20


def topic(factory_id: int, device: str, kind: str) -> str:
    return f"garmentos/{factory_id}/devices/{device}/{kind}"


def ingest_password(secret: str) -> str:
    """The worker's broker password, derived from the device secret so no other secret is needed."""
    return hmac.new(secret.encode(), b"mqtt:" + INGEST_USER.encode(), hashlib.sha256).hexdigest()


class ScanMessage(BaseModel):
    schema_version: int = 1
    event_id: uuid.UUID
    label: str = Field(min_length=1, max_length=80)
    scanned_at: AwareDatetime


@dataclass
class Limiter:
    """A token bucket per device: BURST messages at once, then RATE_PER_S."""

    rate: float = RATE_PER_S
    burst: float = BURST
    clock: Callable[[], float] = time.monotonic
    buckets: dict[str, tuple[float, float]] = field(default_factory=dict)

    def allow(self, key: str) -> bool:
        now = self.clock()
        tokens, last = self.buckets.get(key, (self.burst, now))
        tokens = min(self.burst, tokens + (now - last) * self.rate)
        if tokens < 1:
            self.buckets[key] = (tokens, now)
            return False
        self.buckets[key] = (tokens - 1, now)
        return True


def _refuse(
    db: Session,
    name: str,
    payload: bytes,
    reason: str,
    detail: str,
    factory_id: int | None = None,
    device: str | None = None,
) -> dict[str, Any]:
    db.add(
        DeviceMessageRefused(
            factory_id=factory_id,
            topic=name[:200],
            device_code=device,
            reason=reason,
            detail=detail[:500],
            payload=payload[:2000].decode("utf-8", "replace"),
        )
    )
    return {"outcome": "REFUSED", "reason": reason}


def handle(db: Session, name: str, payload: bytes, limiter: Limiter) -> dict[str, Any]:
    """Apply one message, in the caller's transaction. Returns what happened, for the log and the tests."""
    parts = name.split("/")
    if len(parts) != 5 or parts[0] != "garmentos" or parts[2] != "devices" or not parts[1].isdigit():
        return _refuse(db, name, payload, "bad_topic", "Expected garmentos/<factory>/devices/<device>/<kind>")
    factory_id, code, kind = int(parts[1]), parts[3], parts[4]
    device = db.scalar(select(Device).where(Device.factory_id == factory_id, Device.code == code))
    if device is None:
        return _refuse(
            db, name, payload, "device_unknown", f"No device {code} in factory {factory_id}", factory_id, code
        )
    if not limiter.allow(f"{factory_id}:{code}"):
        return _refuse(
            db, name, payload, "rate_limited", f"More than {RATE_PER_S:g} messages a second", factory_id, code
        )
    if kind == "heartbeat":
        services.heartbeat(db, device)
        return {"outcome": "HEARTBEAT"}
    if kind != "scans":
        return _refuse(db, name, payload, "bad_topic", f"Unknown message kind {kind}", factory_id, code)
    try:
        read = ScanMessage.model_validate(json.loads(payload))
    except (ValueError, ValidationError) as e:
        return _refuse(db, name, payload, "bad_message", str(e).splitlines()[0], factory_id, code)
    try:
        with db.begin_nested():
            result, created = services.record_scan(
                db, device, read.event_id, read.label, read.scanned_at, f"mqtt-{read.event_id}"
            )
    except DomainError as e:
        return _refuse(db, name, payload, e.code, e.message, factory_id, code)
    return {"outcome": result["outcome"] if created else "DUPLICATE", "event_id": str(read.event_id)}


def on_message_factory(limiter: Limiter) -> Callable[..., None]:
    engine = get_engine()

    def on_message(client: paho.Client, userdata: Any, message: paho.MQTTMessage) -> None:
        # paho answers the broker (PUBACK) after this returns, so the read is committed first.
        with Session(engine) as db, db.begin():
            result = handle(db, message.topic, bytes(message.payload), limiter)
        log.info("message", extra={"topic": message.topic, **result})

    return on_message


def connect(url: str, user: str, password: str, client_id: str) -> paho.Client:
    u = urlparse(url)
    client = paho.Client(CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=False)
    client.username_pw_set(user, password)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect(u.hostname or "127.0.0.1", u.port or 1883, keepalive=30)
    return client


def worker(url: str) -> paho.Client:
    """A connected, subscribed client; the caller runs its loop (loop_forever, or loop_start in tests)."""
    client = connect(url, INGEST_USER, ingest_password(get_settings().device_secret), INGEST_USER)

    def on_connect(client: paho.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any) -> None:
        if reason_code == 0:
            client.subscribe(TOPICS, qos=1)  # again after every reconnect
            log.info("connected", extra={"url": url})
        else:
            log.warning("refused", extra={"reason": str(reason_code)})

    client.on_connect = on_connect
    client.on_message = on_message_factory(Limiter())
    return client


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=get_settings().mqtt_url)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    worker(p.parse_args().url).loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
