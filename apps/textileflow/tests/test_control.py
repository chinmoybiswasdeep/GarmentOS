"""The Control Tower's reads: exports guard against spreadsheet formulas and respect permissions, alerts keep
an append-only record of what people said, and the timeline says when another application could not be read."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest
import sqlalchemy.exc
from sqlalchemy import text
from textileflow.services import exports
from textileflow.services.exports import cell


@pytest.fixture
def nowhere(monkeypatch):
    # Ports nothing listens on, so the other applications are certainly unreachable from the test.
    monkeypatch.setenv("GARMENTOS_FACTORYTRACK_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("GARMENTOS_VISIONQC_URL", "http://127.0.0.1:9")


def rows(body: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(body)))


# --- exports -------------------------------------------------------------------------------------------------


def test_a_cell_that_a_spreadsheet_would_run_gets_an_apostrophe():
    for risky in ("=1+1", "+1", "-1+2", "@SUM(A1)", "\tx", "\rx", '=HYPERLINK("http://x")'):
        assert cell(risky) == "'" + risky
    assert cell("Cotton jersey") == "Cotton jersey" and cell(None) == ""
    # Numbers stay numbers, negative ones included: a spreadsheet reads them as values, not formulas.
    assert cell(Decimal("-2.5")) == Decimal("-2.5") and cell(-3) == -3 and cell(True) == "True"


def test_an_orders_export_neutralises_formulas_and_is_audited(as_role, new_order, engine):
    order = new_order(ref='=HYPERLINK("http://example.invalid","x")')
    r = as_role("merchandiser").get("/api/v1/exports/orders")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == 'attachment; filename="orders.csv"'
    assert r.headers["cache-control"] == "no-store" and r.headers["x-export-truncated"] == "false"
    table = rows(r.text)
    assert table[0][0] == "order_no" and int(r.headers["x-export-rows"]) == len(table) - 1
    [mine] = [t for t in table[1:] if t[0] == order["order_no"]]
    assert mine[1] == '\'=HYPERLINK("http://example.invalid","x")' and mine[8] == "100"
    with engine.connect() as c:
        audited = c.execute(
            text(
                "SELECT detail->>'rows' FROM audit_log WHERE action = 'export.downloaded' AND entity_id = 'orders'"
            )
        ).scalar()
    assert audited == r.headers["x-export-rows"]


def test_exports_follow_the_permissions_of_what_they_contain(as_role):
    warehouse = as_role("warehouse.operator")
    assert warehouse.get("/api/v1/exports/materials").status_code == 200
    assert warehouse.get("/api/v1/exports/invoice-matches").status_code == 403
    assert warehouse.get("/api/v1/exports/audit").status_code == 403
    assert as_role("finance.officer").get("/api/v1/exports/invoice-matches").status_code == 200
    audit = as_role("read.only.auditor").get("/api/v1/exports/audit")
    assert audit.status_code == 200 and rows(audit.text)[0][0] == "at_utc"
    assert as_role("factory.owner").get("/api/v1/exports/everything").status_code == 404


def test_an_export_stops_at_its_limit_and_says_so(as_role, new_order, monkeypatch):
    for n in range(3):
        new_order(ref=f"LIMIT-{n}")
    monkeypatch.setattr(exports, "LIMIT", 2)
    r = as_role("merchandiser").get("/api/v1/exports/orders")
    assert r.headers["x-export-truncated"] == "true" and r.headers["x-export-rows"] == "2"
    assert len(rows(r.text)) == 3


# --- alerts --------------------------------------------------------------------------------------------------


def dead_event(engine) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE outbox_event SET dead_at = now(), last_error = 'factorytrack: HTTP 503'"
                " WHERE id = (SELECT max(id) FROM outbox_event)"
            )
        )


def test_alerts_say_which_application_could_not_be_read(as_role, nowhere, new_order, engine):
    new_order()
    dead_event(engine)
    body = as_role("factory.owner").get("/api/v1/control/alerts").json()
    assert body["sources"]["textileflow"]["ok"] is True
    for app in ("factorytrack", "visionqc"):
        assert body["sources"][app]["ok"] is False and "could not be reached" in body["sources"][app]["error"]
    [dead] = [a for a in body["alerts"] if a["key"].startswith("textileflow:dead_events:")]
    assert (dead["severity"], dead["state"], dead["source"]) == ("critical", "OPEN", "textileflow")
    assert body["can_acknowledge"] is True
    # Someone who may not read delivery does not see delivery alerts, and may not acknowledge.
    auditorless = as_role("merchandiser").get("/api/v1/control/alerts").json()
    assert not [a for a in auditorless["alerts"] if a["key"].endswith("dead_events")]
    assert auditorless["can_acknowledge"] is False


def test_acknowledging_and_resolving_an_alert_is_recorded_and_cannot_be_changed(
    as_role, nowhere, new_order, engine
):
    """Requirement changed 25 Dec (audit F3): only someone who can see an alert may mark it, and the mark
    covers that occurrence; a new set-aside event opens the alert again."""
    new_order()
    dead_event(engine)
    key = "textileflow:dead_events:1"
    assert (
        as_role("read.only.auditor")
        .post("/api/v1/control/alerts/state", json={"key": key, "state": "ACKNOWLEDGED"})
        .status_code
        == 403
    )
    # A production manager may acknowledge alerts, but cannot see delivery failures, so cannot mark this one.
    hidden = as_role("production.manager").post(
        "/api/v1/control/alerts/state", json={"key": key, "state": "ACKNOWLEDGED"}
    )
    assert hidden.status_code == 422 and hidden.json()["code"] == "not_visible"
    manager = as_role("factory.owner")
    r = manager.post("/api/v1/control/alerts/state", json={"key": key, "state": "ACKNOWLEDGED"})
    assert r.status_code == 200, r.text
    short = manager.post("/api/v1/control/alerts/state", json={"key": key, "state": "RESOLVED", "note": "ok"})
    assert short.status_code == 422 and short.json()["code"] == "note_required"
    other = manager.post(
        "/api/v1/control/alerts/state", json={"key": "erp:anything", "state": "ACKNOWLEDGED"}
    )
    assert other.status_code == 422 and other.json()["code"] == "bad_key"
    done = manager.post(
        "/api/v1/control/alerts/state",
        json={"key": key, "state": "RESOLVED", "note": "Replayed after the floor service came back"},
    )
    assert done.status_code == 200, done.text
    [alert] = [
        a for a in as_role("factory.owner").get("/api/v1/control/alerts").json()["alerts"] if a["key"] == key
    ]
    assert (alert["state"], alert["note"]) == ("RESOLVED", "Replayed after the floor service came back")
    assert alert["by"] and alert["state_at"]
    with engine.connect() as c:
        actions = c.execute(
            text("SELECT action FROM audit_log WHERE entity_type = 'alert' AND entity_id = :k ORDER BY id"),
            {"k": key},
        ).scalars()
        assert list(actions) == ["alert.acknowledged", "alert.resolved"]
    with pytest.raises(sqlalchemy.exc.DBAPIError), engine.begin() as c:
        c.execute(text("UPDATE alert_state SET note = 'changed'"))
    # Another event set aside later is a new occurrence: open again, not hidden under the old resolution.
    new_order(ref="TEST-2")
    dead_event(engine)
    [again] = [
        a
        for a in as_role("factory.owner").get("/api/v1/control/alerts").json()["alerts"]
        if a["key"].startswith("textileflow:dead_events:")
    ]
    assert (again["key"], again["state"]) == ("textileflow:dead_events:2", "OPEN")


# --- timeline ------------------------------------------------------------------------------------------------


def test_an_order_timeline_shows_its_history_and_names_the_applications_it_could_not_read(
    as_role, nowhere, new_order, act
):
    order = new_order()
    act(as_role("merchandiser"), order, "submit")
    r = as_role("factory.owner").get("/api/v1/control/timeline", params={"order": order["order_no"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["subject"]["order_id"] == order["id"] and body["batches"] is None
    assert body["sources"]["factorytrack"]["ok"] is False and body["sources"]["visionqc"]["ok"] is False
    texts = [e["text"] for e in body["events"]]
    assert any("draft" in t for t in texts) and len(texts) >= 2
    at = [e["at"] for e in body["events"]]
    assert at == sorted(at)
    owner = as_role("factory.owner")
    assert owner.get("/api/v1/control/timeline").json()["code"] == "subject_required"
    assert owner.get("/api/v1/control/timeline", params={"order": "SO-NOPE"}).status_code == 404


# --- health --------------------------------------------------------------------------------------------------


def test_health_says_unreachable_rather_than_ready(as_role, nowhere):
    body = as_role("warehouse.operator").get("/api/v1/control/health").json()
    status = {s["application"]: s for s in body["services"]}
    assert status["textileflow"]["status"] == "READY"
    for app in ("factorytrack", "visionqc"):
        assert status[app]["status"] == "UNREACHABLE" and status[app]["ms"] is None
        assert "could not be reached" in status[app]["detail"]


# --- a second factory ------------------------------------------------------------------------------------------


def test_another_factory_exports_and_marks_nothing_of_ours(
    other_factory, as_role, new_order, engine, nowhere
):
    order = new_order()
    dead_event(engine)
    ours = as_role("factory.owner")
    assert (
        ours.post(
            "/api/v1/control/alerts/state", json={"key": "textileflow:dead_events:1", "state": "ACKNOWLEDGED"}
        ).status_code
        == 200
    )
    for kind in ("orders", "materials", "invoice-matches"):
        r = other_factory.get(f"/api/v1/exports/{kind}")
        assert r.status_code == 200 and r.headers["x-export-rows"] == "0", kind
        assert len(rows(r.text)) == 1, kind  # the header only
    # Its audit trail holds only its own three downloads.
    audit = rows(other_factory.get("/api/v1/exports/audit").text)[1:]
    assert sorted((a[2], a[4]) for a in audit) == [
        ("export.downloaded", "invoice-matches"),
        ("export.downloaded", "materials"),
        ("export.downloaded", "orders"),
    ]
    assert (
        other_factory.get("/api/v1/control/timeline", params={"order": order["order_no"]}).status_code == 404
    )
    # The other factory cannot see our alert, so cannot mark it (requirement changed 25 Dec, audit F3).
    theirs = other_factory.post(
        "/api/v1/control/alerts/state",
        json={"key": "textileflow:dead_events:1", "state": "RESOLVED", "note": "Not ours at all"},
    )
    assert theirs.status_code == 422 and theirs.json()["code"] == "not_visible"
    with engine.connect() as c:
        mine = (
            c.execute(text("SELECT state FROM alert_state WHERE alert_key = 'textileflow:dead_events:1'"))
            .scalars()
            .all()
        )
    assert mine == ["ACKNOWLEDGED"]
    theirs = [
        a
        for a in other_factory.get("/api/v1/control/alerts").json()["alerts"]
        if a["source"] == "textileflow"
    ]
    assert not [
        a
        for a in theirs
        if a["key"].startswith("textileflow:floor_rejected") or a["key"].startswith("textileflow:overdue")
    ]


def test_a_floor_alert_that_comes_back_later_is_open_again(as_role, monkeypatch):
    """Audit F3: a resolution covers the occurrence it was given for, not every later one."""
    from datetime import UTC, datetime, timedelta

    from textileflow.services import control

    floor = {"alerts": []}

    def fake(app, path, cookie, timeout=5.0):
        if app == "factorytrack" and path == "/api/v1/floor":
            return {"ok": True, "data": floor}
        return {"ok": False, "error": "not in this test"}

    monkeypatch.setattr(control, "fetch", fake)
    owner = as_role("factory.owner")
    went_quiet = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    floor["alerts"] = [
        {"kind": "DEVICE_OFFLINE", "subject": "QR-CUT", "message": "quiet", "at": went_quiet},
        {"kind": "QUARANTINED", "subject": "R-1", "message": "held", "at": None, "occurrence": "41"},
    ]

    def states():
        alerts = owner.get("/api/v1/control/alerts").json()["alerts"]
        return {a["key"]: a["state"] for a in alerts if a["source"] == "factorytrack"}

    for key in ("factorytrack:DEVICE_OFFLINE:QR-CUT", "factorytrack:QUARANTINED:R-1:41"):
        r = owner.post(
            "/api/v1/control/alerts/state",
            json={"key": key, "state": "RESOLVED", "note": "Seen to on the floor"},
        )
        assert r.status_code == 200, r.text
    assert set(states().values()) == {"RESOLVED"}
    # The reader reported, then went quiet again; the roll was released, then held after a new rejection.
    floor["alerts"] = [
        {
            "kind": "DEVICE_OFFLINE",
            "subject": "QR-CUT",
            "message": "quiet",
            "at": datetime.now(UTC).isoformat(),
        },
        {"kind": "QUARANTINED", "subject": "R-1", "message": "held", "at": None, "occurrence": "57"},
    ]
    assert states() == {
        "factorytrack:DEVICE_OFFLINE:QR-CUT": "OPEN",
        "factorytrack:QUARANTINED:R-1:57": "OPEN",
    }
