import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from textileflow.security import GRANTS, hash_password


def test_every_business_route_requires_a_session(app):
    anonymous = TestClient(app, headers={"X-Requested-With": "textileflow"})
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            if path in ("/health", "/ready") or (path == "/api/v1/session" and method in ("post", "delete")):
                continue
            url = re.sub(r"\{\w+_id\}", "1", path).replace("{action}", "submit")
            assert "{" not in url, url
            assert anonymous.request(method, url).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked > 20


def test_state_changes_need_the_custom_header(app, merch):
    r = TestClient(app, cookies=merch.cookies).post("/api/v1/orders", json={})
    assert (r.status_code, r.json()["code"]) == (403, "missing_header")


def test_auditor_can_read_but_never_write(as_role):
    auditor = as_role("read.only.auditor")
    for path in ("/dashboard", "/orders", "/inventory/materials", "/documents", "/approvals", "/audit"):
        assert auditor.get(f"/api/v1{path}").status_code == 200, path
    assert (
        auditor.post("/api/v1/orders/1/actions/cancel", json={"version": 1, "reason": "no"}).status_code
        == 403
    )
    assert auditor.post("/api/v1/documents", files={"file": ("a.txt", b"abc")}).status_code == 403
    buyer = {"code": "AUD-1", "name": "x", "country": "x", "currency": "USD", "payment_terms_days": 30}
    assert auditor.post("/api/v1/buyers", json=buyer).status_code == 403
    writes = {p for p, roles in GRANTS.items() if "READ_ONLY_AUDITOR" in roles and not p.endswith("read")}
    assert not writes


def test_audit_trail_is_limited_to_authorised_roles(as_role):
    assert as_role("merchandiser").get("/api/v1/audit").status_code == 403


def test_wrong_password_and_throttling(app):
    c = TestClient(app, headers={"X-Requested-With": "textileflow"})
    attempt = {"email": "merchandiser@demo.example", "password": "wrong"}
    codes = [c.post("/api/v1/session", data=attempt).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_tampered_or_missing_session_is_refused(app, merch):
    token = merch.cookies["textileflow_session"]
    c = TestClient(app, cookies={"textileflow_session": token[:-4] + "aaaa"})
    assert c.get("/api/v1/orders").status_code == 401


@pytest.fixture
def other_factory(engine, app):
    """A signed-in owner of a second factory."""
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO factory (id, code, name, labour_cost_per_minute_usd, overhead_rate) VALUES (2,'OTHER','Other',0.05,0.1)"
            )
        )
        c.execute(
            text(
                "INSERT INTO app_user (factory_id,email,full_name,role,password_hash,is_active) VALUES (2,'b@other.example','B','FACTORY_OWNER',:h,true)"
            ),
            {"h": hash_password("pw-for-other")},
        )
    c = TestClient(app, headers={"X-Requested-With": "textileflow"})
    assert (
        c.post("/api/v1/session", data={"email": "b@other.example", "password": "pw-for-other"}).status_code
        == 200
    )
    return c


def test_another_factory_sees_nothing(other_factory, merch, new_order, act):
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    doc = merch.post("/api/v1/documents", files={"file": ("a.txt", b"private")}).json()
    for path in (
        "orders",
        "documents",
        "approvals",
        "buyers",
        "products",
        "suppliers",
        "inventory/movements",
        "inventory/counts",
        "inventory/finished",
        "audit",
    ):
        assert other_factory.get(f"/api/v1/{path}").json()["total"] == 0, path
    assert other_factory.get("/api/v1/inventory/materials").json() == []
    for path in (
        f"orders/{order['id']}",
        f"documents/{doc['id']}",
        f"documents/{doc['id']}/file",
        "products/1",
    ):
        assert other_factory.get(f"/api/v1/{path}").status_code == 404, path
    r = other_factory.post(
        f"/api/v1/approvals/{order['approval_id']}/decision", json={"decision": "approve", "version": 1}
    )
    assert r.status_code == 404
    assert other_factory.get("/api/v1/dashboard").json()["metrics"][0]["value"] == 0


def test_dashboard_matches_independent_queries(owner, engine):
    d = owner.get("/api/v1/dashboard").json()
    m = {x["key"]: x for x in d["metrics"]}
    with engine.connect() as c:
        active = c.execute(
            text("SELECT count(*) FROM sales_order WHERE status NOT IN ('SHIPPED','COMPLETED','CANCELLED')")
        ).scalar()
        rows = c.execute(
            text(
                "SELECT shipped_date, delivery_date FROM sales_order WHERE shipped_date > date '2026-12-15' - 90"
            )
        ).all()
    assert m["active_orders"]["value"] == active == sum(s["orders"] for s in d["status_counts"])
    assert float(m["on_time"]["value"]) == pytest.approx(100 * sum(a <= b for a, b in rows) / len(rows))
    assert 0 < float(m["utilisation"]["value"]) <= 100
    for x in d["metrics"]:
        assert all(x[k] for k in ("definition", "calculation", "source", "time_range", "drilldown")), x["key"]


def test_dashboard_margin_equals_the_sum_of_order_margins(owner, engine):
    with engine.connect() as c:
        ids = (
            c.execute(text("SELECT id FROM sales_order WHERE shipped_date > date '2026-12-15' - 90"))
            .scalars()
            .all()
        )
    margins = [owner.get(f"/api/v1/orders/{i}").json()["margin"] for i in ids]
    assert {x["basis"] for x in margins} == {"actual"}
    expected = (
        100 * sum(Decimal(x["margin_usd"]) for x in margins) / sum(Decimal(x["revenue_usd"]) for x in margins)
    )
    shown = next(x["value"] for x in owner.get("/api/v1/dashboard").json()["metrics"] if x["key"] == "margin")
    assert abs(Decimal(shown) - expected) < Decimal("0.01")


def test_margin_metric_is_hidden_without_finance_access(as_role):
    keys = {m["key"] for m in as_role("warehouse.operator").get("/api/v1/dashboard").json()["metrics"]}
    assert "margin" not in keys


def test_response_is_sent_only_after_the_commit(merch, new_order, engine):
    """A failure while committing has to reach the caller as an error, not as a success."""
    from sqlalchemy import event
    from textileflow.db import get_engine

    order = new_order()

    def fail(_connection):
        raise RuntimeError("commit failed")

    event.listen(get_engine(), "commit", fail)
    try:
        r = merch.post(f"/api/v1/orders/{order['id']}/actions/submit", json={"version": 1})
    finally:
        event.remove(get_engine(), "commit", fail)
    assert r.status_code == 500
    assert merch.get(f"/api/v1/orders/{order['id']}").json()["status"] == "DRAFT"


def test_search_treats_wildcards_as_text(merch):
    assert merch.get("/api/v1/orders?q=%25").json()["total"] == 0


def test_paging(merch):
    first, second = (merch.get(f"/api/v1/orders?size=10&page={n}").json() for n in (1, 2))
    assert first["total"] == 160 and len(first["items"]) == 10
    assert not {o["id"] for o in first["items"]} & {o["id"] for o in second["items"]}
    assert merch.get("/api/v1/orders?size=1000").status_code == 422


def test_correlation_id_links_response_and_audit_entry(merch, owner, new_order):
    order = new_order()
    cid = "trace-12345678"
    merch.post(
        f"/api/v1/orders/{order['id']}/actions/submit", json={"version": 1}, headers={"X-Correlation-ID": cid}
    )
    entries = owner.get(f"/api/v1/audit?entity_type=sales_order&entity_id={order['id']}").json()["items"]
    assert entries[0]["correlation_id"] == cid


def test_app_role_is_confined_to_its_own_database(app, admin, base_url):
    import uuid

    import psycopg
    from textileflow.db import get_engine

    with get_engine().connect() as c:
        role = c.execute(
            text("SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user")
        ).one()
        owner = c.execute(
            text("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()")
        ).scalar()
    assert tuple(role) == (False, False, False)
    assert owner == base_url.username

    foreign = f"tf_foreign_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{foreign}"')
    admin.execute(f'REVOKE ALL ON DATABASE "{foreign}" FROM PUBLIC')
    try:
        url = base_url.set(drivername="postgresql", database=foreign).render_as_string(hide_password=False)
        with pytest.raises(psycopg.OperationalError, match="permission denied"):
            psycopg.connect(url).close()
    finally:
        admin.execute(f'DROP DATABASE "{foreign}"')


def test_session_reports_factory_time_zone_and_operating_mode(app, merch):
    me = merch.get("/api/v1/session").json()
    assert me["timezone"] == "Asia/Dhaka"
    assert me["mode"] == "OFFLINE_DEMO"
    assert TestClient(app).get("/health").json() == {"status": "ok", "mode": "OFFLINE_DEMO"}


def test_timestamps_are_stored_with_time_zone(engine):
    with engine.connect() as c:
        naive = (
            c.execute(
                text(
                    "SELECT table_name || '.' || column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND data_type = 'timestamp without time zone'"
                )
            )
            .scalars()
            .all()
        )
    assert naive == []
