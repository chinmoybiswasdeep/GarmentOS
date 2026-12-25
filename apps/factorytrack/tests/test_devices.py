"""The virtual reader client: planned reads, the queue file, retries and the dead-letter file."""

from __future__ import annotations

import random

import httpx
from factorytrack import devices
from factorytrack import layout as layouts

SECRET = "test-device-secret"  # the same as conftest's


def test_plan_follows_the_lanes_and_adds_the_three_faults():
    layout = layouts.load()
    reads = devices.plan(layout, {"ROLL-1": "WH-RAW"}, 3, random.Random(1), faults=True)
    moves = reads[:3]
    assert [r.device for r in moves] == ["QR-FAB-IN", "QR-CUT", moves[2].device]
    assert moves[2].device in ("QR-SEW-A", "QR-SEW-B")
    duplicate, late, unknown = reads[3:]
    assert duplicate.event_id == moves[0].event_id
    assert late.scanned_at < moves[0].scanned_at and late.label == "ROLL-1"
    assert unknown.label == "NO-SUCH-LABEL"
    assert devices.plan(layout, {"ROLL-1": "DISP"}, 3, random.Random(1), faults=True) == []  # nowhere to go


def test_flush_sends_each_read_once_and_reports_every_outcome(device, tmp_path):
    queue = devices.Queue(tmp_path)
    layout = layouts.load()
    queue.save(devices.plan(layout, {"ROLL-24001": "WH-RAW"}, 2, random.Random(3), faults=True))
    client = device("QR-CUT")  # any TestClient; flush sets each read's own credential
    counts = devices.flush(queue, client, "", SECRET)
    assert counts == {
        "MOVED": 2,
        "SAME_PLACE": 0,
        "LATE": 1,
        "UNKNOWN_LABEL": 1,
        "duplicate": 1,
        "queued": 0,
        "dead_letter": 0,
    }
    assert queue.load() == []


def test_network_failure_keeps_reads_queued_then_dead_letters_them(tmp_path):
    queue = devices.Queue(tmp_path)
    queue.save(devices.plan(layouts.load(), {"ROLL-1": "WH-RAW"}, 1, random.Random(0), faults=False))

    def down(request):
        raise httpx.ConnectError("refused")

    with httpx.Client(transport=httpx.MockTransport(down)) as client:
        for _ in range(devices.MAX_ATTEMPTS - 1):
            assert devices.flush(queue, client, "http://ft", SECRET)["queued"] == 1
        assert devices.flush(queue, client, "http://ft", SECRET)["dead_letter"] == 1
    assert queue.load() == [] and "ConnectError" in queue.dead.read_text()


def test_a_refused_read_goes_straight_to_the_dead_letter_file(device, tmp_path):
    queue = devices.Queue(tmp_path)
    [read] = devices.plan(layouts.load(), {"ROLL-24001": "WH-RAW"}, 1, random.Random(0), faults=False)
    read.device = "QR-NOT-A-DEVICE"
    queue.save([read])
    assert devices.flush(queue, device("QR-CUT"), "", SECRET)["dead_letter"] == 1
    assert "401" in queue.dead.read_text()


def test_reads_are_in_order_and_never_dated_ahead():
    """A run started right after another must not look late: reads end at the planning time, not after it."""
    from datetime import UTC, datetime, timedelta

    before = datetime.now(UTC)
    reads = devices.plan(layouts.load(), {"ROLL-1": "WH-RAW"}, 5, random.Random(2), faults=False)
    after = datetime.now(UTC)
    times = [datetime.fromisoformat(r.scanned_at) for r in reads]
    assert times == sorted(times) and len(set(times)) == len(times)
    assert all(t <= after for t in times)
    assert times[-1] >= before - timedelta(seconds=1)  # dated when planned, not long before
