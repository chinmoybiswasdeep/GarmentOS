"""Document search on the synthetic handbook: ranking, department permissions, versions and factories."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

pytestmark = pytest.mark.usefixtures("search_model")


def search(client, q, **params):
    r = client.get("/api/v1/knowledge/search", params={"q": q, **params})
    assert r.status_code == 200, r.text
    return r.json()


def anchors(result):
    return [h["anchor"] for h in result["hits"]]


def test_finds_the_section_that_answers(as_role):
    finance = as_role("finance.officer")
    result = search(finance, "How much above the PO price can an invoice be before we dispute it?")
    # The answer step reads the top sections, so the answer must be among them. Here the word "dispute" pulls
    # the Disputes section to first place in vector search; the evaluation reports ranks over all questions.
    assert "fin-2" in anchors(result)[:3]
    top = next(h for h in result["hits"] if h["anchor"] == "fin-2")
    assert top["document"] == "Accounts payable and invoice matching policy" and top["version"] == "2.1"
    assert "0.5 percent" in top["body"] and top["similarity"] > 0.5
    for mode in ("vector", "text"):
        assert "fin-2" in anchors(search(finance, "invoice price tolerance above purchase order", mode=mode))


def test_roles_only_search_their_departments(as_role):
    warehouse, finance = as_role("warehouse.operator"), as_role("finance.officer")
    q = "What are the standard payment terms for fabric suppliers?"
    assert anchors(search(finance, q))[0] == "fin-7"
    hidden = search(warehouse, q)
    assert hidden["departments"] == ["warehouse", "quality"]
    assert all(h["department"] in ("warehouse", "quality") for h in hidden["hits"])
    assert "fin-7" not in anchors(hidden)
    titles = {d["title"] for d in warehouse.get("/api/v1/knowledge/documents").json()}
    assert titles == {"Inventory and warehouse policy", "Quality manual"}
    assert len(as_role("factory.owner").get("/api/v1/knowledge/documents").json()) == 5


def test_questions_are_validated(as_role):
    finance = as_role("finance.officer")
    assert finance.get("/api/v1/knowledge/search", params={"q": "ab"}).status_code == 422
    assert finance.get("/api/v1/knowledge/search", params={"q": "price", "k": 50}).status_code == 422
    assert finance.get("/api/v1/knowledge/search", params={"q": "price", "mode": "sql"}).status_code == 422
    assert TestSignedOut.client_status(finance) == 401


class TestSignedOut:
    @staticmethod
    def client_status(signed_in) -> int:
        from fastapi.testclient import TestClient

        anonymous = TestClient(signed_in.app, headers={"X-Requested-With": "textileflow"})
        return anonymous.get("/api/v1/knowledge/search", params={"q": "price tolerance"}).status_code


def test_a_new_version_replaces_the_old_one(as_role, engine):
    from textileflow.errors import Conflict
    from textileflow.services.knowledge import index_markdown

    finance = as_role("finance.officer")
    v3 = """# Accounts payable and invoice matching policy

Department: finance. Version 3.0.

## Price tolerance {#fin-2}

A unit price up to 1 percent above the purchase order price is accepted as rounding.
"""
    with Session(engine) as db, db.begin():
        assert index_markdown(db, 1, "finance-ap", v3, "finance-ap.md") == "indexed"
    with Session(engine) as db, db.begin():
        assert index_markdown(db, 1, "finance-ap", v3, "finance-ap.md") == "unchanged"
    with Session(engine) as db, db.begin(), pytest.raises(Conflict):
        index_markdown(db, 1, "finance-ap", v3.replace("1 percent", "2 percent"), "finance-ap.md")
    hits = search(finance, "price tolerance above the purchase order")["hits"]
    finance_hits = [h for h in hits if h["department"] == "finance"]
    assert {h["version"] for h in finance_hits} == {"3.0"}
    assert "1 percent" in finance_hits[0]["body"]


def test_another_factory_is_invisible(as_role, engine):
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO factory (code, name, labour_cost_per_minute_usd, overhead_rate) "
                "VALUES ('X', 'Other', 0.05, 0.2)"
            )
        )
        c.execute(text("UPDATE knowledge_chunk SET factory_id = (SELECT id FROM factory WHERE code = 'X')"))
    assert search(as_role("factory.owner"), "price tolerance")["hits"] == []
