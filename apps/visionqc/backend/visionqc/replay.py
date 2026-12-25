"""Replay stored images to a station, as a simulated camera would. Labelled REPLAY everywhere.

    python -m visionqc.replay --limit 20 [--folder datasets/synthetic/fabric/images/test]

Captures go into a queue file first, then are sent. A capture that cannot be sent (API down, network
error, server error) stays queued and is retried on the next run, up to MAX_ATTEMPTS; one the server
refuses for good (a 4xx other than sign-in) goes to the dead-letter file with the reason. Each capture
carries an idempotency key, so a capture whose reply was lost is not inspected twice when resent.

The client sends a heartbeat for its station before and after each run, so the station shows it as online
while it works and offline once it has stopped for a while.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

MAX_ATTEMPTS = 5


@dataclass
class Capture:
    path: str
    key: str
    station: str
    batch_ref: str | None
    attempts: int = 0
    last_error: str | None = None


class Queue:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.file, self.dead = folder / "queue.jsonl", folder / "dead-letter.jsonl"

    def load(self) -> list[Capture]:
        if not self.file.exists():
            return []
        return [Capture(**json.loads(line)) for line in self.file.read_text().splitlines() if line.strip()]

    def save(self, items: list[Capture]) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(asdict(c)) + "\n" for c in items))
        tmp.replace(self.file)  # a crash leaves the old queue or the new one, never half of one

    def bury(self, capture: Capture) -> None:
        with self.dead.open("a") as f:
            f.write(json.dumps(asdict(capture)) + "\n")


def capture_for(path: Path, station: str, batch_ref: str | None) -> Capture:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:24]
    return Capture(str(path), f"replay-{station}-{digest}", station, batch_ref)


def flush(queue: Queue, client: httpx.Client, api: str, interval: float = 0.0) -> dict:
    """Send what is queued. Returns counts; whatever was not sent stays in the queue file."""
    sent = duplicate = kept = dead = 0
    remaining: list[Capture] = []
    for c in queue.load():
        try:
            r = client.post(
                f"{api}/api/v1/inspections",
                files={"image": (Path(c.path).name, Path(c.path).read_bytes(), "image/png")},
                data={
                    "station": c.station,
                    "source": "REPLAY",
                    "idempotency_key": c.key,
                    "batch_ref": c.batch_ref or "",
                },
                headers={"X-Requested-With": "visionqc"},
            )
            if r.status_code in (200, 201):  # 200: the server had this capture already and did not redo it
                sent += r.status_code == 201
                duplicate += r.status_code == 200
                time.sleep(interval)
                continue
            error = f"HTTP {r.status_code}: {r.text[:200]}"
            retry = r.status_code >= 500 or r.status_code in (401, 409, 429)
        except (httpx.HTTPError, OSError) as e:
            error, retry = f"{type(e).__name__}: {e}", True
        c.attempts, c.last_error = c.attempts + 1, error
        if retry and c.attempts < MAX_ATTEMPTS:
            remaining.append(c)
            kept += 1
        else:
            queue.bury(c)
            dead += 1
    queue.save(remaining)
    return {"sent": sent, "already_inspected": duplicate, "queued": kept, "dead_letter": dead}


def heartbeat(client: httpx.Client, api: str, station: str) -> bool:
    """Tell the server this replay client is alive. A failure is reported, never fatal: images still queue."""
    try:
        r = client.post(
            f"{api}/api/v1/stations/{station}/heartbeat",
            json={"source": "REPLAY"},
            headers={"X-Requested-With": "visionqc"},
        )
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def sign_in(
    identity: str, email: str, password: str, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    client = httpx.Client(transport=transport, timeout=30)
    r = client.post(
        identity, data={"email": email, "password": password}, headers={"X-Requested-With": "textileflow"}
    )
    r.raise_for_status()
    return client


def main() -> None:
    root = Path(__file__).resolve().parents[4]
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--folder", type=Path, default=root / "datasets/synthetic/fabric/images/test")
    p.add_argument("--station", default="FAB-IN-1")
    p.add_argument("--batch-ref", default=None)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--interval", type=float, default=0.0, help="seconds between captures")
    p.add_argument("--api", default="http://127.0.0.1:8020")
    p.add_argument("--identity", default="http://127.0.0.1:8010/api/v1/session")
    p.add_argument("--email", default="quality.inspector@demo.example")
    p.add_argument("--queue", type=Path, default=root / ".data/visionqc/replay")
    a = p.parse_args()
    queue = Queue(a.queue)
    known = {c.key for c in queue.load()}
    new = [capture_for(f, a.station, a.batch_ref) for f in sorted(a.folder.glob("*.png"))[: a.limit]]
    queue.save(queue.load() + [c for c in new if c.key not in known])
    try:
        client = sign_in(a.identity, a.email, os.environ["DEMO_PASSWORD"])
    except (httpx.HTTPError, KeyError) as e:
        print(f"Could not sign in ({e}); {len(queue.load())} captures stay queued in {queue.file}")
        return
    try:
        beat = heartbeat(client, a.api, a.station)
        result = flush(queue, client, a.api, a.interval)
        result["heartbeat"] = beat and heartbeat(client, a.api, a.station)
        print(json.dumps(result))
    finally:
        client.close()


if __name__ == "__main__":
    main()
