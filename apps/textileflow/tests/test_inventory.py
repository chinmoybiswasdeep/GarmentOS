from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def stock(client, material_id):
    return next(m for m in client.get("/api/v1/inventory/materials").json() if m["id"] == material_id)


def test_ledger_refuses_update_and_delete(engine):
    for sql in (
        "UPDATE inventory_movement SET quantity=1 WHERE id=1",
        "DELETE FROM inventory_movement WHERE id=1",
        "DELETE FROM order_status_history WHERE id=1",
    ):
        with pytest.raises(DBAPIError, match="append-only"), engine.begin() as c:
            c.execute(text(sql))


def test_adjustment_reaches_the_ledger_only_after_approval(as_role, approve):
    warehouse, manager = as_role("warehouse.operator"), as_role("production.manager")
    before = Decimal(stock(warehouse, 1)["raw"])
    r = warehouse.post(
        "/api/v1/inventory/adjustments",
        json={"material_id": 1, "location": "RAW", "quantity": "12.5", "reason": "Recount found a roll"},
    )
    assert r.status_code == 201, r.text
    assert Decimal(stock(warehouse, 1)["raw"]) == before
    request = manager.get("/api/v1/approvals?status=PENDING").json()["items"][0]
    approve(manager, request["id"], request["entity_version"])
    assert Decimal(stock(warehouse, 1)["raw"]) == before + Decimal("12.5")
    approve(manager, request["id"], request["entity_version"], expect=409)
    assert Decimal(stock(warehouse, 1)["raw"]) == before + Decimal("12.5")


def test_adjustment_cannot_make_stock_negative(as_role, approve, engine):
    warehouse, owner = as_role("warehouse.operator"), as_role("factory.owner")
    warehouse.post(
        "/api/v1/inventory/adjustments",
        json={"material_id": 1, "location": "RAW", "quantity": "-99999999", "reason": "Typing mistake"},
    )
    request = owner.get("/api/v1/approvals?status=PENDING").json()["items"][0]
    assert (
        approve(owner, request["id"], request["entity_version"], expect=422)["code"] == "insufficient_stock"
    )
    assert (
        owner.get("/api/v1/approvals").json()["items"][0]["status"] == "PENDING"
    )  # the whole decision rolled back


def test_unauthorised_roles_cannot_touch_stock(as_role):
    body = {"material_id": 1, "location": "RAW", "quantity": "1", "reason": "Not my job"}
    for role in ("merchandiser", "read.only.auditor", "finance.officer"):
        assert as_role(role).post("/api/v1/inventory/adjustments", json=body).status_code == 403


def test_retried_transfer_moves_stock_once(as_role):
    warehouse = as_role("warehouse.operator")
    before = stock(warehouse, 1)
    body = {
        "material_id": 1,
        "source": "RAW",
        "target": "QUARANTINE",
        "quantity": "3",
        "reason": "Water damage",
        "request_id": str(uuid4()),
    }
    assert warehouse.post("/api/v1/inventory/transfers", json=body).status_code == 201
    again = warehouse.post("/api/v1/inventory/transfers", json=body)
    assert (again.status_code, again.json()["code"]) == (409, "duplicate_movement")
    after = stock(warehouse, 1)
    assert Decimal(before["raw"]) - Decimal(after["raw"]) == 3
    assert Decimal(after["quarantine"]) - Decimal(before["quarantine"]) == 3


def test_concurrent_withdrawals_cannot_overdraw(as_role):
    warehouse = as_role("warehouse.operator")
    have = Decimal(stock(warehouse, 1)["raw"])
    each = (have * Decimal("0.4")).quantize(Decimal("0.01"))

    def withdraw(_):
        return warehouse.post(
            "/api/v1/inventory/transfers",
            json={
                "material_id": 1,
                "source": "RAW",
                "target": "QUARANTINE",
                "quantity": str(each),
                "reason": "Load test",
                "request_id": str(uuid4()),
            },
        ).status_code

    with ThreadPoolExecutor(6) as pool:
        results = sorted(pool.map(withdraw, range(6)))
    assert results == [201, 201, 422, 422, 422, 422]
    assert Decimal(stock(warehouse, 1)["raw"]) == have - 2 * each


def test_reserved_stock_cannot_be_moved_by_hand(as_role, engine):
    warehouse = as_role("warehouse.operator")
    raw = Decimal(stock(warehouse, 1)["raw"])
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO material_reservation (factory_id, order_id, material_id, quantity) VALUES (1, 1, 1, :q)"
            ),
            {"q": raw},
        )
    r = warehouse.post(
        "/api/v1/inventory/transfers",
        json={
            "material_id": 1,
            "source": "RAW",
            "target": "QUARANTINE",
            "quantity": "1",
            "reason": "Should fail",
            "request_id": str(uuid4()),
        },
    )
    assert r.json()["code"] == "insufficient_stock"


def test_reconciliation_finds_exactly_the_labelled_discrepancies(as_role, dataset):
    import csv

    with (dataset / "ground_truth/anomalies.csv").open() as f:
        expected = {int(r["entity_id"]) for r in csv.DictReader(f) if r["anomaly"] == "inventory_discrepancy"}
    found = as_role("warehouse.operator").get("/api/v1/inventory/counts?size=100").json()
    assert {x["id"] for x in found["items"]} == expected and expected


def test_new_count_reports_the_difference(as_role):
    warehouse = as_role("warehouse.operator")
    raw = Decimal(stock(warehouse, 1)["raw"])
    r = warehouse.post(
        "/api/v1/inventory/counts", json={"material_id": 1, "location": "RAW", "counted_qty": str(raw - 2)}
    )
    assert Decimal(r.json()["difference"]) == -2


PATTERN = r"from \.+\s*(services\s+)?import [^\n]*\binventory\b|from \.+(services\.)?inventory\b"


def test_the_boundary_pattern_catches_direct_imports():
    import re

    for line in (
        "from . import approvals, inventory",
        "from ..services import inventory, metrics",
        "from ..services.inventory import post",
        "from .inventory import post",
    ):
        assert re.search(PATTERN, line), line
    assert not re.search(PATTERN, "from ..services import metrics, stock")


def test_only_the_stock_adapter_uses_the_local_ledger_directly():
    """Callers go through services/stock.py, so connecting FactoryTrack later changes one module."""
    import pathlib
    import re

    package = pathlib.Path(__file__).resolve().parent.parent / "backend" / "textileflow"
    direct = [
        str(f.relative_to(package))
        for f in package.rglob("*.py")
        if f.name not in ("stock.py", "inventory.py")
        and re.search(
            r"from \.+(services )?import .*\binventory\b|from \.+services\.inventory|services\.inventory",
            f.read_text(),
        )
    ]
    assert direct == []


def test_session_names_the_stock_source(merch):
    source = merch.get("/api/v1/session").json()["stock_source"]
    assert source["adapter"] == "STANDALONE_LOCAL"
    assert "FactoryTrack is not connected" in source["label"]
