"""Virtual floor readers: move demo batches along the layout's lanes by sending scans, as QR scanners at each
station would. Everything here is simulated; no real reader, tag or vehicle is involved.

    python -m factorytrack.devices --steps 10 [--interval 2] [--no-faults] [--mqtt mqtt://127.0.0.1:18830]

With --mqtt, readers publish to the broker (QoS 1) instead of calling the API; the server's answer then
goes to the floor page, not back to the reader, so only "published" or "queued" is counted here.

Reads go into a queue file first, then are sent with the device's own credential. A read that cannot be
sent (API down, network error, server error) stays queued for the next run, up to MAX_ATTEMPTS; one the
server refuses for good goes to the dead-letter file with the reason. Each read has an event id, so a read
whose reply was lost moves nothing when it is sent again.

Unless --no-faults is given, each run also sends one read twice, one read dated an hour back (arriving
after newer ones), and one unknown label, so the server's handling of each can be seen on the floor page.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from . import layout as layouts
from .services import device_token

TOPIC = "garmentos/{factory}/devices/{device}/{kind}"

MAX_ATTEMPTS = 5


@dataclass
class Read:
    event_id: str
    device: str
    label: str
    scanned_at: str
    attempts: int = 0
    last_error: str | None = None


class Queue:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.file, self.dead = folder / "queue.jsonl", folder / "dead-letter.jsonl"

    def load(self) -> list[Read]:
        if not self.file.exists():
            return []
        return [Read(**json.loads(line)) for line in self.file.read_text().splitlines() if line.strip()]

    def save(self, items: list[Read]) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(asdict(r)) + "\n" for r in items))
        tmp.replace(self.file)  # a crash leaves the old queue or the new one, never half of one

    def bury(self, read: Read) -> None:
        with self.dead.open("a") as f:
            f.write(json.dumps(asdict(read)) + "\n")


def plan(
    layout: layouts.Layout, where: dict[str, str], steps: int, rng: random.Random, faults: bool
) -> list[Read]:
    """Reads that move batches one lane at a time. `where` maps batch code to its current station."""
    out: list[Read] = []
    now = datetime.now(UTC)
    places = dict(where)
    for i in range(steps):
        movable = sorted(b for b, s in places.items() if any(a == s for a, _, _ in layout.lanes))
        if not movable:
            break
        batch = rng.choice(movable)
        lanes = [(b, w) for a, b, w in layout.lanes if a == places[batch]]
        to = rng.choices([b for b, _ in lanes], [w for _, w in lanes])[0]
        # A millisecond apart and never in the future, so a run started right after another one is not late.
        at = now - timedelta(milliseconds=steps - i)
        out.append(Read(str(uuid.uuid4()), f"QR-{to}", batch, at.isoformat()))
        places[batch] = to
    if faults and out:
        out.append(Read(**{**asdict(out[0]), "attempts": 0}))  # the same event again: must change nothing
        first = out[0]
        out.append(
            Read(
                str(uuid.uuid4()),
                first.device,
                first.label,
                (now - timedelta(hours=1)).isoformat(),  # older than the batch's latest move
            )
        )
        out.append(Read(str(uuid.uuid4()), first.device, "NO-SUCH-LABEL", now.isoformat()))
    return out


def flush(
    queue: Queue, client: httpx.Client, api: str, secret: str, factory_id: int = 1, interval: float = 0.0
) -> dict:
    """Send what is queued. Returns counts by outcome; whatever was not sent stays in the queue file."""
    counts = {"MOVED": 0, "SAME_PLACE": 0, "LATE": 0, "UNKNOWN_LABEL": 0, "duplicate": 0, "queued": 0}
    counts["dead_letter"] = 0
    remaining: list[Read] = []
    for r in queue.load():
        token = device_token(secret, factory_id, r.device)
        try:
            resp = client.post(
                f"{api}/api/v1/device/scans",
                json={"event_id": r.event_id, "label": r.label, "scanned_at": r.scanned_at},
                headers={
                    "Authorization": f"Device {factory_id}:{r.device}:{token}",
                    "X-Requested-With": "factorytrack",
                },
            )
            if resp.status_code in (200, 201):
                body = resp.json()
                counts["duplicate" if body["duplicate"] else body["outcome"]] += 1
                time.sleep(interval)
                continue
            error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            retry = resp.status_code >= 500 or resp.status_code == 429
        except (httpx.HTTPError, OSError) as e:
            error, retry = f"{type(e).__name__}: {e}", True
        r.attempts, r.last_error = r.attempts + 1, error
        if retry and r.attempts < MAX_ATTEMPTS:
            remaining.append(r)
            counts["queued"] += 1
        else:
            queue.bury(r)
            counts["dead_letter"] += 1
    queue.save(remaining)
    return counts


def flush_mqtt(queue: Queue, url: str, secret: str, factory_id: int = 1, interval: float = 0.0) -> dict:
    """Publish what is queued, each reader with its own broker account; unsent reads stay queued."""
    from .broker import device_user
    from .mqtt import connect

    counts = {"published": 0, "queued": 0, "dead_letter": 0}
    clients: dict = {}
    remaining: list[Read] = []
    try:
        for r in queue.load():
            try:
                if r.device not in clients:
                    c = connect(
                        url,
                        device_user(factory_id, r.device),
                        device_token(secret, factory_id, r.device),
                        r.device,
                    )
                    c.loop_start()
                    clients[r.device] = c
                body = json.dumps({"event_id": r.event_id, "label": r.label, "scanned_at": r.scanned_at})
                sent = clients[r.device].publish(
                    TOPIC.format(factory=factory_id, device=r.device, kind="scans"), body, qos=1
                )
                sent.wait_for_publish(timeout=10)
                if not sent.is_published():
                    raise TimeoutError("the broker did not acknowledge the read")
                counts["published"] += 1
                time.sleep(interval)
                continue
            except (OSError, RuntimeError, ValueError) as e:
                r.attempts, r.last_error = r.attempts + 1, f"{type(e).__name__}: {e}"
            if r.attempts < MAX_ATTEMPTS:
                remaining.append(r)
                counts["queued"] += 1
            else:
                queue.bury(r)
                counts["dead_letter"] += 1
    finally:
        for c in clients.values():
            c.disconnect()
            c.loop_stop()
    queue.save(remaining)
    return counts


def heartbeats(client: httpx.Client, api: str, secret: str, devices: list[str], factory_id: int = 1) -> int:
    ok = 0
    for code in devices:
        token = device_token(secret, factory_id, code)
        try:
            r = client.post(
                f"{api}/api/v1/device/heartbeat",
                headers={
                    "Authorization": f"Device {factory_id}:{code}:{token}",
                    "X-Requested-With": "factorytrack",
                },
            )
            ok += r.status_code == 200
        except httpx.HTTPError:
            pass
    return ok


def main() -> None:
    root = Path(__file__).resolve().parents[4]
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", type=int, default=10)
    p.add_argument("--interval", type=float, default=0.0, help="seconds between reads")
    p.add_argument("--seed", type=int, default=None, help="fix the choice of batches and lanes")
    p.add_argument("--no-faults", action="store_true")
    p.add_argument(
        "--silent", default="GATE-DISP", help="a device that sends no heartbeat, to show as offline"
    )
    p.add_argument("--api", default="http://127.0.0.1:8030")
    p.add_argument("--identity", default="http://127.0.0.1:8010/api/v1/session")
    p.add_argument("--email", default="logistics.operator@demo.example")
    p.add_argument("--queue", type=Path, default=root / ".data/factorytrack/devices")
    p.add_argument("--mqtt", default=None, help="publish to this broker instead of calling the API")
    a = p.parse_args()
    secret = os.environ["FACTORYTRACK_DEVICE_SECRET"]
    layout = layouts.load()
    queue = Queue(a.queue)
    with httpx.Client(timeout=30) as client:
        # Where the batches are now: asked as a signed-in person, since devices only report, never read.
        try:
            client.post(
                a.identity,
                data={"email": a.email, "password": os.environ["DEMO_PASSWORD"]},
                headers={"X-Requested-With": "textileflow"},
            ).raise_for_status()
            batches = client.get(f"{a.api}/api/v1/batches").raise_for_status().json()
            where = {b["code"]: b["station"] for b in batches if b["status"] == "AVAILABLE"}
            queue.save(queue.load() + plan(layout, where, a.steps, random.Random(a.seed), not a.no_faults))
        except (httpx.HTTPError, KeyError) as e:
            print(f"Could not read the floor ({e}); sending only what was already queued")
        devices = [f"QR-{c}" for c in layout.stations if c != layout.charger] + ["GATE-WH-RAW", "GATE-DISP"]
        alive = heartbeats(client, a.api, secret, [d for d in devices if d != a.silent])
        if a.mqtt:
            result = flush_mqtt(queue, a.mqtt, secret, interval=a.interval)
        else:
            result = flush(queue, client, a.api, secret, interval=a.interval)
    print(json.dumps({**result, "heartbeats": alive, "silent": a.silent}))


if __name__ == "__main__":
    main()
