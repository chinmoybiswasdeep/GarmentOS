"""Creating, changing and deleting master data: buyers, products, SKUs, bills of materials, quotations."""

from sqlalchemy import text

BUYER = {
    "code": "NEW-01",
    "name": "Test Buyer",
    "country": "Germany",
    "currency": "EUR",
    "payment_terms_days": 60,
}
PRODUCT = {
    "code": "ST-NEW1",
    "name": "Test hoodie",
    "category": "Hoodie",
    "standard_minutes": "24.50",
    "list_price_usd": "7.10",
}


def audit_rows(engine, entity_type: str, entity_id: int):
    with engine.connect() as c:
        return c.execute(
            text("SELECT action, detail FROM audit_log WHERE entity_type=:t AND entity_id=:i ORDER BY id"),
            {"t": entity_type, "i": str(entity_id)},
        ).all()


def test_buyer_create_update_delete_is_audited(merch, engine):
    r = merch.post("/api/v1/buyers", json=BUYER)
    assert r.status_code == 201, r.text
    buyer_id = r.json()["id"]
    assert merch.post("/api/v1/buyers", json=BUYER | {"code": "new-01"}).json()["code"] == "duplicate_code"
    assert merch.patch(f"/api/v1/buyers/{buyer_id}", json={"payment_terms_days": 30}).status_code == 200
    assert merch.delete(f"/api/v1/buyers/{buyer_id}").status_code == 204
    rows = audit_rows(engine, "buyer", buyer_id)
    assert [a for a, _ in rows] == ["buyer.created", "buyer.updated", "buyer.deleted"]
    assert rows[1][1] == {"before": {"payment_terms_days": 60}, "after": {"payment_terms_days": 30}}


def test_input_is_validated_before_anything_is_saved(merch):
    for bad in (
        BUYER | {"name": "   "},
        BUYER | {"currency": "eur"},
        BUYER | {"payment_terms_days": -1},
        BUYER | {"contact_email": "not an email"},
        BUYER | {"code": "has space"},
        BUYER | {"surprise": 1},
    ):
        assert merch.post("/api/v1/buyers", json=bad).status_code == 422, bad
    assert merch.post("/api/v1/buyers", json=BUYER | {"currency": "XYZ"}).json()["code"] == "unknown_currency"
    assert merch.post("/api/v1/products", json=PRODUCT | {"list_price_usd": "-1"}).status_code == 422
    assert merch.post("/api/v1/products", json=PRODUCT | {"standard_minutes": "0"}).status_code == 422


def test_a_buyer_with_orders_keeps_its_currency_and_cannot_be_deleted(merch, new_order):
    buyer_id = new_order()["buyer_id"]
    assert merch.delete(f"/api/v1/buyers/{buyer_id}").json()["code"] == "buyer_in_use"
    assert (
        merch.patch(f"/api/v1/buyers/{buyer_id}", json={"currency": "BDT"}).json()["code"]
        == "currency_in_use"
    )


def test_products_and_skus(merch):
    product_id = merch.post("/api/v1/products", json=PRODUCT).json()["id"]
    sku = {"code": "ST-NEW1-BLA-M", "color": "Black", "size": "M"}
    r = merch.post(f"/api/v1/products/{product_id}/skus", json=sku)
    assert r.status_code == 201, r.text
    same_variant = merch.post(f"/api/v1/products/{product_id}/skus", json=sku | {"code": "ST-NEW1-X"})
    assert same_variant.status_code == 409
    assert merch.delete(f"/api/v1/products/{product_id}").json()["code"] == "product_in_use"
    assert merch.delete(f"/api/v1/skus/{r.json()['id']}").status_code == 204
    assert merch.delete(f"/api/v1/products/{product_id}").status_code == 204
    assert merch.get(f"/api/v1/products/{product_id}").status_code == 404


def test_a_sku_on_an_order_keeps_its_variant_and_cannot_be_deleted(merch, new_order):
    sku_id = new_order()["lines"][0]["sku_id"]
    assert merch.delete(f"/api/v1/skus/{sku_id}").json()["code"] == "sku_in_use"
    assert merch.patch(f"/api/v1/skus/{sku_id}", json={"size": "XXL"}).json()["code"] == "sku_in_use"


def test_bom_replacement(merch, engine):
    product_id = merch.post("/api/v1/products", json=PRODUCT).json()["id"]
    materials = merch.get("/api/v1/materials").json()
    fabric = next(m for m in materials if m["uom"] == "KG")
    carton = next(m for m in materials if m["uom"] == "CTN")
    items = [
        {"material_id": fabric["id"], "qty_per_unit": "0.55", "wastage_rate": "0.05"},
        {"material_id": carton["id"], "qty_per_unit": "0.025", "wastage_rate": "0"},
    ]
    url = f"/api/v1/products/{product_id}/bom"
    assert merch.put(url, json={"items": items, "reason": " "}).status_code == 422
    assert (
        merch.put(url, json={"items": items + items[:1], "reason": "x"}).json()["code"]
        == "duplicate_material"
    )
    too_wasteful = [items[0] | {"wastage_rate": "0.9"}]
    assert merch.put(url, json={"items": too_wasteful, "reason": "x"}).status_code == 422
    r = merch.put(url, json={"items": items, "reason": "New style sheet"})
    assert r.status_code == 200, r.text
    assert [(b["material"], b["uom"], b["qty_per_unit"]) for b in r.json()["bom"]] == [
        (fabric["code"], "KG", "0.550000"),
        (carton["code"], "CTN", "0.025000"),
    ]
    action, detail = audit_rows(engine, "product", product_id)[-1]
    assert action == "product.bom_replaced" and detail["reason"] == "New style sheet"


def test_bom_cannot_change_under_orders_holding_material(new_order, act, approve, merch, owner):
    order = act(merch, act(merch, new_order(), "submit"), "request_approval")
    approve(owner, order["approval_id"], order["version"])
    order = act(merch, merch.get(f"/api/v1/orders/{order['id']}").json(), "check_materials")
    product_id = merch.get(f"/api/v1/orders/{order['id']}").json()["lines"][0]["product_id"]
    bom = merch.get(f"/api/v1/products/{product_id}").json()["bom"]
    items = [{"material_id": b["material_id"], "qty_per_unit": "1", "wastage_rate": "0"} for b in bom]
    r = merch.put(f"/api/v1/products/{product_id}/bom", json={"items": items, "reason": "Change"})
    assert r.status_code == 409 and r.json()["code"] == "bom_in_use"


def test_quotations_belong_to_procurement(as_role, merch):
    buyer = as_role("procurement.officer")
    supplier = buyer.get("/api/v1/suppliers").json()["items"][0]
    material = buyer.get("/api/v1/materials").json()[0]
    quote = {
        "supplier_id": supplier["id"],
        "material_id": material["id"],
        "unit_price": "4.1200",
        "currency": "USD",
        "lead_time_days": 12,
        "min_order_qty": "200",
        "valid_until": "2027-03-31",
    }
    assert merch.post("/api/v1/quotations", json=quote).status_code == 403
    r = buyer.post("/api/v1/quotations", json=quote)
    assert r.status_code == 201, r.text
    listed = buyer.get(f"/api/v1/quotations?material_id={material['id']}&size=100").json()["items"]
    mine = next(q for q in listed if q["id"] == r.json()["id"])
    assert mine["uom"] == material["uom"] and mine["expired"] is False
    assert buyer.patch(f"/api/v1/quotations/{mine['id']}", json={"unit_price": "3.9"}).status_code == 200
    assert buyer.post("/api/v1/quotations", json=quote | {"supplier_id": 999999}).status_code == 404
    assert buyer.delete(f"/api/v1/quotations/{mine['id']}").status_code == 204
