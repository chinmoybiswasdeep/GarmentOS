"""Run each GarmentOS application's outbox relay in one process (for development and the demo).

    python scripts/relay.py [--once] [--interval 1]

Each relay reads only its own application's outbox, through that application's own database role, and
delivers over HTTP to the subscribers listed in garmentos_integration.routes. No relay touches another
application's tables. Set GARMENTOS_<APP>_URL to reach a consumer on another address.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import time

import httpx
from garmentos_integration.relay import relay_once

PRODUCERS = ("textileflow", "visionqc", "factorytrack")
log = logging.getLogger("relay")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--once", action="store_true", help="one pass, then exit")
    p.add_argument("--interval", type=float, default=1.0)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per pass, not per request
    secret = os.environ["GARMENTOS_EVENT_SECRET"]
    producers = [
        (
            name,
            importlib.import_module(f"{name}.db").get_engine(),
            importlib.import_module(f"{name}.models").OutboxEvent,
        )
        for name in PRODUCERS
    ]
    with httpx.Client(timeout=10) as client:
        while True:
            for name, engine, outbox in producers:
                try:
                    counts = relay_once(engine, outbox, name, secret, client)
                except Exception:  # a database hiccup must not stop the other relays
                    log.exception("relay %s failed", name)
                    continue
                if any(counts.values()):
                    log.info("%s %s", name, json.dumps(counts))
            if a.once:
                return
            time.sleep(a.interval)


if __name__ == "__main__":
    main()
