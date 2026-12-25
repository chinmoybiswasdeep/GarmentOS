"""The replay client's queue: unsent captures survive, are retried a bounded number of times, and refused
ones are set aside. The HTTP side is a local fake; the real API's duplicate handling is in test_api.py."""

from __future__ import annotations

import httpx
from visionqc.replay import MAX_ATTEMPTS, Queue, capture_for, flush


def client(responses: list):
    def handle(request: httpx.Request) -> httpx.Response:
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return httpx.Response(r)

    return httpx.Client(transport=httpx.MockTransport(handle))


def queued(tmp_path, fabric, n=2):
    q = Queue(tmp_path / "q")
    q.save([capture_for(p, "FAB-IN-1", None) for p in sorted((fabric / "images/test").glob("*.png"))[:n]])
    return q


def test_network_failure_keeps_captures_and_the_next_run_sends_them(tmp_path, fabric):
    q = queued(tmp_path, fabric)
    down = httpx.ConnectError("refused")
    assert flush(q, client([down, down]), "http://api") == {
        "sent": 0,
        "already_inspected": 0,
        "queued": 2,
        "dead_letter": 0,
    }
    assert [c.attempts for c in q.load()] == [1, 1]
    assert flush(q, client([201, 200]), "http://api") == {
        "sent": 1,
        "already_inspected": 1,
        "queued": 0,
        "dead_letter": 0,
    }
    assert q.load() == []


def test_retries_are_bounded_and_refusals_are_set_aside(tmp_path, fabric):
    q = queued(tmp_path, fabric)
    # First run: the server is down for one capture and refuses the other outright.
    assert flush(q, client([503, 422]), "http://api") == {
        "sent": 0,
        "already_inspected": 0,
        "queued": 1,
        "dead_letter": 1,
    }
    # The one left is tried until it has used MAX_ATTEMPTS, then set aside too.
    for attempt in range(2, MAX_ATTEMPTS):
        assert flush(q, client([503]), "http://api")["queued"] == 1
        assert q.load()[0].attempts == attempt
    assert flush(q, client([503]), "http://api") == {
        "sent": 0,
        "already_inspected": 0,
        "queued": 0,
        "dead_letter": 1,
    }
    assert len(q.dead.read_text().splitlines()) == 2


def test_the_same_file_gets_the_same_key(fabric):
    f = sorted((fabric / "images/test").glob("*.png"))[0]
    assert capture_for(f, "FAB-IN-1", None).key == capture_for(f, "FAB-IN-1", "B-1").key
