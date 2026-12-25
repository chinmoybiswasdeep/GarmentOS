"""Device readings over MQTT.

The first tests apply messages to the real database without a broker. The last ones start the real broker
(amqtt, from `.tools/mqtt`), the ingestion worker and a device client, and check what reaches the database,
including after the broker restarts.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

SECRET = "test-device-secret"


def scan(label="ROLL-24001", event_id=None, at=None) -> bytes:
    return json.dumps(
        {
            "event_id": str(event_id or uuid.uuid4()),
            "label": label,
            "scanned_at": (at or datetime.now(UTC)).isoformat(),
        }
    ).encode()


@pytest.fixture
def apply(app):
    """apply(topic, payload, limiter=None) -> the outcome, committed as the worker commits it."""
    from factorytrack.db import get_engine
    from factorytrack.mqtt import Limiter, handle
    from sqlalchemy.orm import Session

    default = Limiter()

    def run(topic, payload, limiter=None):
        with Session(get_engine()) as db, db.begin():
            return handle(db, topic, payload, limiter or default)

    return run


def refused(sql):
    return sql("SELECT reason, device_code FROM device_message_refused ORDER BY id")


def test_a_read_moves_the_batch_once_and_a_repeat_changes_nothing(apply, sql):
    event = uuid.uuid4()
    assert apply("garmentos/1/devices/QR-FAB-IN/scans", scan(event_id=event))["outcome"] == "MOVED"
    assert apply("garmentos/1/devices/QR-FAB-IN/scans", scan(event_id=event))["outcome"] == "DUPLICATE"
    assert sql("SELECT count(*) FROM scan WHERE event_id = :e", e=str(event))[0][0] == 1
    [(station,)] = sql(
        "SELECT s.code FROM batch b JOIN station s ON s.id = b.station_id WHERE b.code = 'ROLL-24001'"
    )
    assert station == "FAB-IN"
    # The move is observed like any other, so the stock owner hears of it.
    assert sql("SELECT count(*) FROM outbox_event WHERE event_type = 'material.moved'")[0][0] == 1


def test_late_unknown_and_same_place_reads_are_kept_as_over_http(apply):
    apply("garmentos/1/devices/QR-FAB-IN/scans", scan())
    old = datetime.now(UTC) - timedelta(hours=2)
    assert apply("garmentos/1/devices/QR-WH-RAW/scans", scan(at=old))["outcome"] == "LATE"
    assert apply("garmentos/1/devices/QR-FAB-IN/scans", scan())["outcome"] == "SAME_PLACE"
    assert apply("garmentos/1/devices/QR-FAB-IN/scans", scan("NO-SUCH"))["outcome"] == "UNKNOWN_LABEL"


@pytest.mark.parametrize(
    ("topic", "payload", "reason"),
    [
        ("garmentos/1/devices/QR-NOPE/scans", scan(), "device_unknown"),
        ("garmentos/2/devices/QR-CUT/scans", scan(), "device_unknown"),
        ("garmentos/x/devices/QR-CUT/scans", scan(), "bad_topic"),
        ("garmentos/1/devices/QR-CUT/other", scan(), "bad_topic"),
        ("garmentos/1/devices/QR-CUT/scans", b"not json", "bad_message"),
        ("garmentos/1/devices/QR-CUT/scans", b'{"label": "ROLL-24001"}', "bad_message"),
        ("garmentos/1/devices/QR-CUT/scans", scan(at=datetime.now(UTC) + timedelta(hours=1)), "clock_ahead"),
    ],
)
def test_a_message_that_changes_nothing_is_kept_with_the_reason(apply, sql, topic, payload, reason):
    assert apply(topic, payload) == {"outcome": "REFUSED", "reason": reason}
    [(got, _)] = refused(sql)
    assert got == reason
    assert sql("SELECT count(*) FROM scan")[0][0] == 0


def test_a_device_sending_too_fast_is_slowed_down(apply, sql):
    from factorytrack.mqtt import Limiter

    clock = [0.0]
    limiter = Limiter(rate=1, burst=3, clock=lambda: clock[0])
    outcomes = [apply("garmentos/1/devices/QR-CUT/heartbeat", b"", limiter)["outcome"] for _ in range(5)]
    assert outcomes == ["HEARTBEAT"] * 3 + ["REFUSED"] * 2
    assert {r for r, _ in refused(sql)} == {"rate_limited"}
    clock[0] = 1.0  # one more message a second later
    assert apply("garmentos/1/devices/QR-CUT/heartbeat", b"", limiter)["outcome"] == "HEARTBEAT"
    # Another device has its own allowance.
    assert apply("garmentos/1/devices/QR-FIN/heartbeat", b"", limiter)["outcome"] == "HEARTBEAT"


def test_a_heartbeat_marks_the_device_seen(apply, sql):
    apply("garmentos/1/devices/QR-PACK/heartbeat", b"")
    [(seen,)] = sql("SELECT last_seen_at FROM device WHERE code = 'QR-PACK'")
    assert seen is not None


# --- through the real broker -----------------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.1)
    return False


@pytest.fixture
def broker(app, sql, tmp_path, monkeypatch):
    """A running broker with an account for every device; restart() stops and starts it on the same port."""
    from factorytrack import broker as settings

    if not settings.available():
        pytest.skip("The MQTT broker is not installed here; run `make mqtt-setup`")
    monkeypatch.setenv("FACTORYTRACK_DEVICE_SECRET", SECRET)
    from factorytrack.config import get_settings

    get_settings.cache_clear()
    port = free_port()
    config = settings.prepare(
        tmp_path, port, settings.users(SECRET, sql("SELECT factory_id, code FROM device"))
    )
    state = {}

    def start():
        state["proc"] = subprocess.Popen(
            settings.command(config), stdout=subprocess.DEVNULL, stderr=(tmp_path / "broker.log").open("a")
        )
        assert wait_for(lambda: _listening(port)), (tmp_path / "broker.log").read_text()[-2000:]

    def stop():
        state["proc"].terminate()
        state["proc"].wait(10)

    start()
    yield {"url": f"mqtt://127.0.0.1:{port}", "port": port, "start": start, "stop": stop}
    stop()
    get_settings.cache_clear()


def _listening(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def device(url, code, password=None, client_id=None, on_connect=None):
    from factorytrack.broker import device_user
    from factorytrack.mqtt import connect
    from factorytrack.services import device_token

    client = connect(url, device_user(1, code), password or device_token(SECRET, 1, code), client_id or code)
    if on_connect:
        client.on_connect = on_connect  # before the loop starts, so the broker's answer is not missed
    client.loop_start()
    return client


def scans(sql, label="ROLL-24001"):
    return sql("SELECT event_id, outcome FROM scan WHERE label = :l ORDER BY id", l=label)


def test_a_read_published_by_a_device_is_stored_once(broker, sql):
    from factorytrack.mqtt import topic, worker

    ingest = worker(broker["url"])
    ingest.loop_start()
    reader = device(broker["url"], "QR-FAB-IN")
    try:
        assert wait_for(lambda: ingest.is_connected() and reader.is_connected())
        time.sleep(0.3)  # the worker's subscription is acknowledged after it connects
        event = uuid.uuid4()
        for _ in range(2):  # the device did not hear back and sent it again
            reader.publish(topic(1, "QR-FAB-IN", "scans"), scan(event_id=event), qos=1).wait_for_publish(5)
        assert wait_for(lambda: len(scans(sql)) == 1)
        time.sleep(0.5)
        assert scans(sql) == [(str(event), "MOVED")]
        # A device may not speak for another: the broker drops it, nothing is stored.
        reader.publish(topic(1, "QR-CUT", "scans"), scan(), qos=1).wait_for_publish(5)
        time.sleep(1.0)
        assert len(scans(sql)) == 1
    finally:
        reader.loop_stop()
        ingest.loop_stop()


def test_a_wrong_password_is_refused_by_the_broker(broker):
    answers = []
    intruder = device(
        broker["url"],
        "QR-CUT",
        password="guess",
        client_id="intruder",
        on_connect=lambda client, userdata, flags, reason, properties: answers.append(reason),
    )
    try:
        assert wait_for(lambda: bool(answers))
        assert answers[0] != 0 and not intruder.is_connected()
    finally:
        intruder.loop_stop()


def test_the_worker_reconnects_after_the_broker_restarts(broker, sql):
    from factorytrack.mqtt import topic, worker

    ingest = worker(broker["url"])
    ingest.loop_start()
    try:
        assert wait_for(ingest.is_connected)
        broker["stop"]()
        assert wait_for(lambda: not ingest.is_connected())
        broker["start"]()
        assert wait_for(ingest.is_connected, timeout=40)  # reconnect waits grow from 1 s to at most 30 s
        time.sleep(0.5)
        reader = device(broker["url"], "QR-FAB-IN", client_id="reader-after-restart")
        try:
            assert wait_for(reader.is_connected)
            reader.publish(topic(1, "QR-FAB-IN", "scans"), scan(), qos=1).wait_for_publish(5)
            assert wait_for(lambda: len(scans(sql)) == 1)
        finally:
            reader.loop_stop()
    finally:
        ingest.loop_stop()


def test_the_virtual_readers_publish_through_the_broker_and_keep_what_they_cannot_send(broker, sql, tmp_path):
    from factorytrack.devices import Queue, Read, flush_mqtt
    from factorytrack.mqtt import worker

    queue = Queue(tmp_path / "queue")
    now = datetime.now(UTC).isoformat()
    queue.save(
        [
            Read(str(uuid.uuid4()), "QR-FAB-IN", "ROLL-24001", now),
            Read(str(uuid.uuid4()), "QR-CUT", "NO-SUCH", now),
        ]
    )
    ingest = worker(broker["url"])
    ingest.loop_start()
    try:
        assert wait_for(ingest.is_connected)
        time.sleep(0.3)
        assert flush_mqtt(queue, broker["url"], SECRET) == {"published": 2, "queued": 0, "dead_letter": 0}
        assert wait_for(lambda: len(sql("SELECT 1 FROM scan")) == 2)
        assert sorted(o for (o,) in sql("SELECT outcome FROM scan")) == ["MOVED", "UNKNOWN_LABEL"]
    finally:
        ingest.loop_stop()
    # With the broker down the reads stay queued for the next run.
    broker["stop"]()
    queue.save([Read(str(uuid.uuid4()), "QR-FAB-IN", "ROLL-24001", now)])
    assert flush_mqtt(queue, broker["url"], SECRET) == {"published": 0, "queued": 1, "dead_letter": 0}
    assert queue.load()[0].attempts == 1
    broker["start"]()
