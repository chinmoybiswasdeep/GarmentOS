"""Three-way matching through the API, on the small synthetic dataset, checked against the generator's labels."""

import csv
from collections import defaultdict

from sqlalchemy import text

EXPECTED = {
    "duplicate_invoice": "DUPLICATE_INVOICE",
    "invoice_price": "PRICE_ABOVE_ORDER",
    "invoice_quantity": "QUANTITY_OVER_RECEIPT",
    "unsupported_charge": "UNSUPPORTED_CHARGE",
}


def labelled(dataset) -> dict[int, set[str]]:
    out: dict[int, set[str]] = defaultdict(set)
    with open(dataset / "ground_truth" / "anomalies.csv") as f:
        for row in csv.DictReader(f):
            if row["entity_type"] == "invoice" and row["anomaly"] in EXPECTED:
                out[int(row["entity_id"])].add(EXPECTED[row["anomaly"]])
    return out


def all_matches(client, **params) -> list[dict]:
    items, page = [], 1
    while True:
        r = client.get("/api/v1/finance/matches", params=params | {"page": page, "size": 100})
        assert r.status_code == 200, r.text
        body = r.json()
        items += body["items"]
        if len(items) >= body["total"]:
            return items
        page += 1


def run(client) -> dict:
    r = client.post("/api/v1/finance/matching/run")
    assert r.status_code == 200, r.text
    return r.json()


def test_flags_exactly_the_labelled_invoices(as_role, dataset):
    finance = as_role("finance.officer")
    first = run(finance)
    assert first["counts"]["checked"] == first["summary"]["checked"] > 0
    truth = labelled(dataset)
    assert truth, "the small dataset should contain invoice anomalies"
    flagged = {m["invoice_id"]: set(m["issues"]) for m in all_matches(finance, status="DISCREPANCY")}
    assert set(flagged) == set(truth)
    for invoice_id, codes in truth.items():
        assert codes <= flagged[invoice_id], invoice_id
    assert first["summary"]["discrepancies"] == len(flagged)
    assert set(first["summary"]["open_amount_at_risk"]) <= {"USD", "BDT", "EUR"}

    again = run(finance)
    assert again["counts"]["changed"] == 0
    assert again["summary"] == first["summary"]


def test_detail_shows_the_three_documents_and_filters_work(as_role):
    finance = as_role("finance.officer")
    run(finance)
    duplicate = all_matches(finance, issue="DUPLICATE_INVOICE")[0]
    assert "DUPLICATE_INVOICE" in duplicate["issues"]
    detail = finance.get(f"/api/v1/finance/matches/{duplicate['id']}").json()
    assert detail["invoice"]["copies_with_this_number"] >= 2
    assert detail["purchase_order"]["po_no"] == duplicate["po_no"]
    assert detail["invoice"]["lines"] and detail["purchase_order"]["lines"]
    assert detail["can_review"] is True
    assert all(m["status"] == "MATCHED" for m in all_matches(finance, status="MATCHED")[:50])
    assert finance.get("/api/v1/finance/matches", params={"q": duplicate["invoice_no"]}).json()["total"] >= 2


def test_review_needs_permission_a_reason_and_happens_once(as_role, engine):
    finance, merch, auditor = (
        as_role("finance.officer"),
        as_role("merchandiser"),
        as_role("read.only.auditor"),
    )
    run(finance)
    target = all_matches(finance, review="OPEN")[0]
    url = f"/api/v1/finance/matches/{target['id']}/review"
    body = {"decision": "DISPUTED", "comment": "Price is above the PO; asked supplier for a credit note"}

    assert merch.post(url, json=body).status_code == 403
    assert auditor.post(url, json=body).status_code == 403
    assert merch.post("/api/v1/finance/matching/run").status_code == 403
    assert auditor.get(f"/api/v1/finance/matches/{target['id']}").json()["can_review"] is False

    short = finance.post(url, json={"decision": "ACCEPTED", "comment": "ok"})
    assert short.status_code == 422 and short.json()["code"] == "reason_required"
    assert finance.post(url, json={"decision": "PAID", "comment": "Paid it"}).status_code == 422

    r = finance.post(url, json=body)
    assert r.status_code == 200, r.text
    assert finance.post(url, json=body).json()["code"] == "already_reviewed"
    detail = finance.get(f"/api/v1/finance/matches/{target['id']}").json()
    assert detail["review"] == "DISPUTED" and detail["reviewed_by"] and detail["can_review"] is False
    assert all(m["id"] != target["id"] for m in all_matches(finance, review="OPEN"))

    with engine.connect() as c:
        actions = (
            c.execute(text("SELECT action FROM audit_log WHERE action LIKE 'invoice_match%'")).scalars().all()
        )
        events = (
            c.execute(
                text(
                    "SELECT envelope->'payload'->>'outcome' FROM outbox_event "
                    "WHERE event_type = 'invoice.reconciliation.completed' AND envelope->>'entity_id' = :id"
                ),
                {"id": str(target["invoice_id"])},
            )
            .scalars()
            .all()
        )
    assert "invoice_match.reviewed" in actions
    assert "DISPUTED" in events

    matched = all_matches(finance, status="MATCHED")[0]
    nothing = finance.post(f"/api/v1/finance/matches/{matched['id']}/review", json=body)
    assert nothing.status_code == 409 and nothing.json()["code"] == "nothing_to_review"


def test_review_is_cleared_when_the_issues_change(as_role, engine):
    finance = as_role("finance.officer")
    run(finance)
    target = all_matches(finance, issue="PRICE_ABOVE_ORDER")[0]
    url = f"/api/v1/finance/matches/{target['id']}/review"
    assert (
        finance.post(url, json={"decision": "ACCEPTED", "comment": "Agreed surcharge by phone"}).status_code
        == 200
    )

    with engine.begin() as c:  # the supplier sends a correction: the invoice now repeats the PO price
        c.execute(
            text(
                "UPDATE invoice_line il SET unit_price = pol.unit_price, amount = round(il.quantity * pol.unit_price, 2) "
                "FROM invoice i, supplier_po_line pol WHERE il.invoice_id = i.id AND i.id = :id "
                "AND pol.supplier_po_id = i.supplier_po_id AND pol.material_id = il.material_id"
            ),
            {"id": target["invoice_id"]},
        )
        c.execute(
            text(
                "UPDATE invoice SET total = (SELECT sum(amount) FROM invoice_line WHERE invoice_id = :id) "
                "WHERE id = :id"
            ),
            {"id": target["invoice_id"]},
        )
    counts = run(finance)["counts"]
    assert counts["reviews_cleared"] == 1
    detail = finance.get(f"/api/v1/finance/matches/{target['id']}").json()
    assert detail["review"] is None
    assert "PRICE_ABOVE_ORDER" not in {i["code"] for i in detail["issues"]}


def test_matched_invoices_emit_one_event_each(as_role, engine):
    finance = as_role("finance.officer")
    summary = run(finance)["summary"]
    run(finance)
    with engine.connect() as c:
        n = c.execute(
            text(
                "SELECT count(*) FROM outbox_event WHERE event_type = 'invoice.reconciliation.completed' "
                "AND envelope->'payload'->>'outcome' = 'MATCHED'"
            )
        ).scalar_one()
    assert n == summary["matched"]


def test_other_factory_rows_look_missing(as_role, engine):
    finance = as_role("finance.officer")
    run(finance)
    target = all_matches(finance)[0]
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO factory (code, name, labour_cost_per_minute_usd, overhead_rate) VALUES ('X', 'Other', 0.05, 0.2)"
            )
        )
        c.execute(
            text(
                "UPDATE invoice_match SET factory_id = (SELECT id FROM factory WHERE code = 'X') WHERE id = :id"
            ),
            {"id": target["id"]},
        )
    assert finance.get(f"/api/v1/finance/matches/{target['id']}").status_code == 404
    review = finance.post(
        f"/api/v1/finance/matches/{target['id']}/review",
        json={"decision": "ACCEPTED", "comment": "Looks fine"},
    )
    assert review.status_code == 404
    assert all(m["id"] != target["id"] for m in all_matches(finance))
