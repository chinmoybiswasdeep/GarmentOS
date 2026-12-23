"""Events between services are signed with HMAC-SHA256 over the producer name and the exact body."""

from __future__ import annotations

import hashlib
import hmac

PRODUCER = "X-GarmentOS-Producer"
SIGNATURE = "X-GarmentOS-Signature"
REQUESTED_WITH = "garmentos-relay"  # satisfies each API's cross-site request check


def sign(secret: str, producer: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), producer.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def verify(secret: str, producer: str, body: bytes, signature: str) -> bool:
    return bool(secret) and hmac.compare_digest(sign(secret, producer, body), signature or "")
