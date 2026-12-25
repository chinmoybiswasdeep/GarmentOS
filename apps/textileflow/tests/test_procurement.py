from decimal import Decimal

import pytest
from sqlalchemy import text

NEED = "2027-03-31"


@pytest.fixture
def material(engine):
    """A material with at least three quotations still valid on the demo business date."""
    with engine.connect() as c:
        return c.execute(
            text(
                """SELECT q.material_id FROM supplier_quotation q, factory f
                   WHERE q.valid_until >= f.business_date GROUP BY q.material_id
                   HAVING count(*) >= 3 ORDER BY q.material_id LIMIT 1"""
            )
        ).scalar_one()


def rank(client, material_id, weights=None, quantity="500"):
    body = {"material_id": material_id, "quantity": quantity, "needed_by": NEED}
    if weights:
        body["weights"] = weights
    r = client.post("/api/v1/procurement/rankings", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_scores_follow_the_published_method(as_role, material):
    ranking = rank(as_role("procurement.officer"), material)
    options = ranking["options"]
    assert len(options) >= 2
    w = {k: Decimal(v) for k, v in ranking["weights"].items()}
    assert sum(w.values()) == 1
    best_cost = min(Decimal(o["total_usd"]) for o in options)
    best_lead = min(o["lead_time_days"] for o in options)
    for o in options:
        s = {k: Decimal(v) for k, v in o["scores"].items()}
        assert s["price"] == (best_cost / Decimal(o["total_usd"])).quantize(Decimal("0.0001"))
        assert s["lead_time"] == (Decimal(best_lead) / o["lead_time_days"]).quantize(Decimal("0.0001"))
        expected = sum(w[k] * s[k] for k in w).quantize(Decimal("0.0001"))
        assert Decimal(o["total_score"]) == expected
        assert Decimal(o["order_qty"]) == max(Decimal("500"), Decimal(o["min_order_qty"]))
    totals = [Decimal(o["total_score"]) for o in options]
    assert totals == sorted(totals, reverse=True)
    assert [o["rank"] for o in options] == list(range(1, len(options) + 1))


def test_weights_change_the_order(as_role, material):
    client = as_role("procurement.officer")
    by_price = rank(client, material, {"price": 1, "lead_time": 0, "quality": 0, "reliability": 0})["options"]
    assert Decimal(by_price[0]["total_usd"]) == min(Decimal(o["total_usd"]) for o in by_price)
    by_lead = rank(client, material, {"price": 0, "lead_time": 1, "quality": 0, "reliability": 0})["options"]
    assert by_lead[0]["lead_time_days"] == min(o["lead_time_days"] for o in by_lead)
    r = client.post(
        "/api/v1/procurement/rankings",
        json={
            "material_id": material,
            "quantity": "5",
            "needed_by": NEED,
            "weights": {"price": 0, "lead_time": 0, "quality": 0, "reliability": 0},
        },
    )
    assert (r.status_code, r.json()["code"]) == (422, "bad_weights")


def test_expired_quotations_are_listed_as_excluded(as_role, engine, material):
    with engine.begin() as c:
        c.execute(
            text(
                """INSERT INTO supplier_quotation (factory_id, supplier_id, material_id, unit_price, currency,
                   lead_time_days, min_order_qty, valid_until) VALUES (1, 1, :m, 0.01, 'USD', 1, 1, '2026-01-01')"""
            ),
            {"m": material},
        )
    ranking = rank(as_role("procurement.officer"), material)
    assert any("expired" in x["reason"] for x in ranking["excluded"])
    assert all(Decimal(o["unit_price"]) != Decimal("0.01") for o in ranking["options"])


def test_requisition_needs_a_second_person_and_creates_an_unsent_order(as_role, approve, engine, material):
    officer = as_role("procurement.officer")
    options = rank(officer, material)["options"]
    second = options[1]
    body = {
        "material_id": material,
        "quantity": "500",
        "needed_by": NEED,
        "quotation_id": second["quotation_id"],
    }
    r = officer.post("/api/v1/procurement/requisitions", json=body | {"reason": "cheaper"})
    assert (r.status_code, r.json()["code"]) == (422, "reason_required")  # not ranked first: say why
    r = officer.post(
        "/api/v1/procurement/requisitions",
        json=body | {"reason": "First-ranked supplier failed our last two shade checks"},
    )
    assert r.status_code == 201, r.text
    req = officer.get(f"/api/v1/procurement/requisitions/{r.json()['id']}").json()
    assert req["status"] == "PENDING" and req["supplier_po_no"] is None and req["sent_to_supplier"] is False
    assert len(req["ranking"]) == len(options)  # the ranking the requester saw is kept
    assert approve(officer, req["approval_id"], req["version"], expect=403)["code"] == "forbidden"
    assert (
        as_role("merchandiser")
        .post("/api/v1/procurement/requisitions", json=body | {"reason": "x" * 20})
        .status_code
        == 403
    )
    approve(as_role("factory.owner"), req["approval_id"], req["version"])
    req = officer.get(f"/api/v1/procurement/requisitions/{req['id']}").json()
    assert req["status"] == "APPROVED" and req["supplier_po_no"].startswith("SPO-R")
    with engine.connect() as c:
        po = c.execute(
            text("SELECT status, requisition_id FROM supplier_po WHERE po_no=:n"),
            {"n": req["supplier_po_no"]},
        ).one()
        events = (
            c.execute(
                text("SELECT event_type FROM outbox_event WHERE event_type LIKE 'procurement.%' ORDER BY id")
            )
            .scalars()
            .all()
        )
    assert po == ("OPEN", req["id"])
    assert events == ["procurement.requested", "procurement.approved"]


def stock(client, material_id):
    return next(m for m in client.get("/api/v1/inventory/materials").json() if m["id"] == material_id)


def open_line(client):
    line = client.get("/api/v1/procurement/open-lines").json()[0]
    return line


def test_received_material_waits_in_quarantine_until_someone_else_inspects_it(as_role):
    warehouse, quality = as_role("warehouse.operator"), as_role("quality.inspector")
    line = open_line(warehouse)
    material_id = next(
        m["id"] for m in warehouse.get("/api/v1/inventory/materials").json() if m["code"] == line["material"]
    )
    before = stock(warehouse, material_id)
    r = warehouse.post(
        "/api/v1/procurement/receipts",
        json={"supplier_po_line_id": line["line_id"], "quantity": "120", "batch_no": "ROLL-77"},
    )
    assert r.status_code == 201, r.text
    receipt_id = r.json()["id"]
    mid = stock(warehouse, material_id)
    assert Decimal(mid["quarantine"]) - Decimal(before["quarantine"]) == 120
    assert mid["raw"] == before["raw"]  # not usable yet
    still_due = max(Decimal(0), Decimal(line["ordered"]) - Decimal(line["received"]))
    assert Decimal(before["incoming"]) - Decimal(mid["incoming"]) == min(Decimal(120), still_due)
    url = f"/api/v1/procurement/receipts/{receipt_id}/inspection"
    assert (
        warehouse.post(url, json={"accepted": "120", "rejected": "0", "note": "Looks fine"}).status_code
        == 403
    )
    bad = quality.post(url, json={"accepted": "100", "rejected": "10", "note": "Two rolls with holes"})
    assert (bad.status_code, bad.json()["code"]) == (422, "bad_split")
    ok = quality.post(url, json={"accepted": "100", "rejected": "20", "note": "Two rolls with holes"})
    assert ok.status_code == 200, ok.text
    after = stock(warehouse, material_id)
    assert Decimal(after["raw"]) - Decimal(before["raw"]) == 100
    assert Decimal(after["quarantine"]) - Decimal(before["quarantine"]) == 20  # rejected stays held
    again = quality.post(url, json={"accepted": "120", "rejected": "0", "note": "Second look"})
    assert (again.status_code, again.json()["code"]) == (409, "already_inspected")
    performance = warehouse.get("/api/v1/procurement/supplier-performance").json()
    assert performance and all(0 <= Decimal(p["acceptance"]) <= 1 for p in performance)


def test_the_receiver_cannot_accept_their_own_receipt(as_role):
    owner = as_role("factory.owner")  # holds both stock.write and quarantine.decide
    line = open_line(owner)
    receipt = owner.post(
        "/api/v1/procurement/receipts",
        json={"supplier_po_line_id": line["line_id"], "quantity": "10", "batch_no": "ROLL-78"},
    ).json()
    r = owner.post(
        f"/api/v1/procurement/receipts/{receipt['id']}/inspection",
        json={"accepted": "10", "rejected": "0", "note": "All good"},
    )
    assert (r.status_code, r.json()["code"]) == (403, "same_person")


def test_shortages_lists_only_materials_that_are_short(as_role):
    rows = as_role("procurement.officer").get("/api/v1/procurement/shortages").json()
    assert all(Decimal(r["shortage"]) > 0 for r in rows)
