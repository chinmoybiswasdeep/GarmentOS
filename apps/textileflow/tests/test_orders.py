from decimal import Decimal

import pytest
from sqlalchemy import text
from textileflow.models import OrderStatus
from textileflow.services.orders import ACTIONS, TRANSITIONS


def approved(new_order, act, approve, merch, owner, **kwargs):
    order = act(merch, act(merch, new_order(**kwargs), "submit"), "request_approval")
    approve(owner, order["approval_id"], order["version"])
    return merch.get(f"/api/v1/orders/{order['id']}").json()


def test_every_status_is_reachable_and_every_action_is_a_legal_transition():
    assert set(TRANSITIONS) == set(OrderStatus)
    seen, frontier = {OrderStatus.DRAFT}, [OrderStatus.DRAFT]
    while frontier:
        for target in TRANSITIONS[frontier.pop()] - seen:
            seen.add(target)
            frontier.append(target)
    assert seen == set(OrderStatus)
    for name, (sources, target, _) in ACTIONS.items():
        assert all(target in TRANSITIONS[s] for s in sources), name
        assert target != OrderStatus.APPROVED, "approval must go through an approval request"


def test_the_api_accepts_exactly_the_service_actions():
    from typing import get_args

    from textileflow.api.orders import ActionName

    assert set(get_args(ActionName)) == set(ACTIONS)


def test_rework_returns_to_production_with_a_reason_and_moves_no_stock(
    new_order, act, approve, merch, owner, as_role, engine
):
    order = act(merch, approved(new_order, act, approve, merch, owner), "check_materials")
    production = as_role("production.manager")
    for action in ("start_production", "finish_production"):
        order = act(production, order, action)

    def ledger():
        with engine.connect() as c:
            return c.execute(
                text("SELECT count(*), sum(quantity) FROM inventory_movement WHERE ref_id=:id"),
                {"id": order["id"]},
            ).one()

    before = ledger()
    assert act(production, order, "send_to_rework", expect=422)["code"] == "reason_required"
    assert act(merch, order, "send_to_rework", "Open seams on 40 pieces", expect=403)
    order = act(production, order, "send_to_rework", "Open seams on 40 pieces")
    assert order["status"] == "IN_PRODUCTION"
    assert order["history"][-1]["reason"] == "Open seams on 40 pieces"
    assert ledger() == before
    for action in ("finish_production", "pass_quality"):
        order = act(production, order, action)
    assert order["status"] == "PACKAGING"
    assert ledger() == before  # finishing again books no second batch of pieces


def test_full_lifecycle_moves_stock_and_records_history(
    new_order, act, approve, merch, owner, as_role, engine
):
    order = approved(new_order, act, approve, merch, owner)
    assert order["status"] == "APPROVED"
    order = act(merch, order, "check_materials")
    assert order["status"] == "PRODUCTION_READY"
    assert all(Decimal(m["reserved"]) == Decimal(m["required"]) for m in order["materials"])
    production = as_role("production.manager")
    for action in ("start_production", "finish_production", "pass_quality", "finish_packing"):
        order = act(production, order, action)
    order = act(merch, act(as_role("logistics.operator"), order, "ship"), "complete")
    assert order["status"] == "COMPLETED"
    assert order["shipped_date"] == "2026-12-15"  # the demo clock, not today's date
    assert [h["to"] for h in order["history"]] == [
        "DRAFT",
        "VALIDATION_REQUIRED",
        "APPROVAL_PENDING",
        "APPROVED",
        "PRODUCTION_READY",
        "IN_PRODUCTION",
        "QUALITY_CONTROL",
        "PACKAGING",
        "READY_TO_SHIP",
        "SHIPPED",
        "COMPLETED",
    ]
    assert all(h["who"] and h["at"] and h["reason"] for h in order["history"])
    with engine.connect() as c:
        net = c.execute(
            text("""SELECT location, sum(quantity) FROM inventory_movement WHERE ref_type='sales_order' AND ref_id=:id
                                GROUP BY location"""),
            {"id": order["id"]},
        ).all()
        assert dict(net)["WIP"] == 0 and dict(net)["FINISHED"] == 0 and dict(net)["RAW"] < 0
        events = (
            c.execute(text("SELECT event_type FROM outbox_event WHERE event_type LIKE 'order.%' ORDER BY id"))
            .scalars()
            .all()
        )
        assert events[0] == "order.created" and "order.approved" in events
        assert (
            c.execute(
                text("SELECT count(*) FROM material_reservation WHERE order_id=:id"), {"id": order["id"]}
            ).scalar()
            == 0
        )


def test_illegal_transition_is_refused(new_order, act, owner):
    assert act(owner, new_order(), "ship", expect=409)["code"] == "bad_transition"


def test_requester_cannot_approve_their_own_request(new_order, act, approve, owner, merch):
    order = act(owner, act(merch, new_order(), "submit"), "request_approval")
    assert approve(owner, order["approval_id"], order["version"], expect=403)["code"] == "self_approval"


def test_role_without_permission_cannot_approve(new_order, act, approve, merch, as_role):
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    assert (
        approve(as_role("finance.officer"), order["approval_id"], order["version"], expect=403)["code"]
        == "forbidden"
    )


def test_amending_makes_the_open_approval_stale(new_order, act, approve, merch, owner):
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    r = merch.post(
        f"/api/v1/orders/{order['id']}/amendments",
        json={
            "version": order["version"],
            "reason": "Buyer raised the quantity",
            "lines": [{"line_no": 1, "quantity": 150}],
        },
    )
    assert r.json() == {"id": order["id"], "status": "VALIDATION_REQUIRED", "version": 2}
    assert approve(owner, order["approval_id"], 1, expect=409)["code"] == "already_decided"
    detail = merch.get(f"/api/v1/orders/{order['id']}").json()
    assert detail["amendments"][0]["changes"] == [{"field": "line 1 quantity", "from": "100", "to": "150"}]


def test_approval_refuses_a_version_the_reviewer_did_not_see(new_order, act, approve, merch, owner):
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    assert approve(owner, order["approval_id"], order["version"] + 1, expect=409)["code"] == "stale_approval"
    # The STALE status must survive the 409, and the order must not have moved.
    row = owner.get("/api/v1/approvals").json()["items"][0]
    assert row["status"] == "STALE"
    assert merch.get(f"/api/v1/orders/{order['id']}").json()["status"] == "APPROVAL_PENDING"


def test_amendment_on_an_old_version_is_refused(new_order, merch):
    order = new_order()
    body = {"version": 1, "reason": "First edit", "lines": [{"line_no": 1, "quantity": 120}]}
    assert merch.post(f"/api/v1/orders/{order['id']}/amendments", json=body).status_code == 200
    second = merch.post(
        f"/api/v1/orders/{order['id']}/amendments", json=body | {"lines": [{"line_no": 1, "quantity": 130}]}
    )
    assert (second.status_code, second.json()["code"]) == (409, "stale_version")


def test_shortage_reserves_nothing_and_waits(new_order, act, approve, merch, owner):
    order = approved(new_order, act, approve, merch, owner, quantity=9_000_000)
    order = act(merch, order, "check_materials")
    assert order["status"] == "MATERIAL_PENDING"
    assert any(Decimal(m["shortage"]) > 0 for m in order["materials"])
    assert all(Decimal(m["reserved"]) == 0 for m in order["materials"])


def test_cancelling_mid_production_returns_material(new_order, act, approve, merch, owner, as_role, engine):
    order = act(merch, approved(new_order, act, approve, merch, owner), "check_materials")
    order = act(as_role("production.manager"), order, "start_production")
    assert act(merch, order, "cancel", expect=422)["code"] == "reason_required"
    order = act(merch, order, "cancel", reason="Buyer withdrew")
    assert order["status"] == "CANCELLED"
    with engine.connect() as c:
        net = c.execute(
            text(
                """SELECT sum(quantity) FROM inventory_movement WHERE ref_type='sales_order' AND ref_id=:id"""
            ),
            {"id": order["id"]},
        ).scalar()
    assert net == 0


def test_an_order_with_finished_pieces_cannot_be_cancelled(
    new_order, act, approve, merch, owner, as_role, engine
):
    """Audit P2-2: rework returned the order to IN_PRODUCTION, where cancel was allowed, and the
    finished pieces stayed booked to a cancelled order. Once pieces exist the order must be finished."""
    order = act(merch, approved(new_order, act, approve, merch, owner), "check_materials")
    production = as_role("production.manager")
    for action in ("start_production", "finish_production"):
        order = act(production, order, action)
    order = act(production, order, "send_to_rework", "Open seams on 40 pieces")
    assert order["status"] == "IN_PRODUCTION"
    refused = act(merch, order, "cancel", reason="Buyer withdrew", expect=409)
    assert refused["code"] == "finished_goods_exist"
    with engine.connect() as c:
        status = c.execute(text("SELECT status FROM sales_order WHERE id=:id"), {"id": order["id"]}).scalar()
    assert status == "IN_PRODUCTION"


def test_duplicate_buyer_reference_is_refused(new_order, merch):
    first = new_order()
    r = merch.post(
        "/api/v1/orders",
        json={
            "buyer_id": 1,
            "buyer_po_ref": first["buyer_po_ref"],
            "currency": first["currency"],
            "order_date": "2026-12-15",
            "delivery_date": "2027-03-01",
            "lines": [{"sku_id": 1, "quantity": 5, "unit_price": "1"}],
        },
    )
    assert (r.status_code, r.json()["code"]) == (409, "duplicate_order")


def test_requirement_matches_a_hand_calculation(new_order, merch):
    order = new_order(quantity=250)
    bom = {b["material"]: b for b in merch.get("/api/v1/products/1").json()["bom"]}
    for m in order["materials"]:
        exact = 250 * Decimal(bom[m["code"]]["qty_per_unit"]) * (1 + Decimal(bom[m["code"]]["wastage_rate"]))
        assert 0 <= Decimal(m["required"]) - exact < Decimal("0.01")


def test_margin_adds_up_and_is_hidden_from_roles_without_finance_access(new_order, merch, as_role):
    order = new_order()
    m = {k: Decimal(v) for k, v in order["margin"].items() if k.endswith("_usd")}
    assert abs(
        m["revenue_usd"] - m["material_usd"] - m["labour_usd"] - m["overhead_usd"] - m["margin_usd"]
    ) <= Decimal("0.03")
    assert as_role("warehouse.operator").get(f"/api/v1/orders/{order['id']}").json()["margin"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"lines": []},
        {"delivery_date": "2026-01-01"},
        {"currency": "XXX"},
        {"lines": [{"sku_id": 1, "quantity": 0, "unit_price": "1"}]},
    ],
)
def test_bad_order_is_refused(merch, change):
    body = {
        "buyer_id": 1,
        "buyer_po_ref": "BAD",
        "currency": "USD",
        "order_date": "2026-12-15",
        "delivery_date": "2027-03-01",
        "lines": [{"sku_id": 1, "quantity": 5, "unit_price": "1"}],
    }
    assert merch.post("/api/v1/orders", json=body | change).status_code == 422
