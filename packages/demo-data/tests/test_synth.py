import time
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

import pytest
from garmentos_demo_data.cli import write_dataset
from garmentos_demo_data.config import AnomalyRates, SynthConfig, preset
from garmentos_demo_data.generate import generate

CLEAN = AnomalyRates(*[0.0] * 12)


@pytest.fixture(scope="module")
def ds():
    return generate(preset("small"))


@pytest.fixture(scope="module")
def t(ds):
    return ds.textileflow


def test_medium_matches_the_sizes_in_the_specification():
    d = generate(preset("medium"))
    n = {k: len(v) for k, v in (d.textileflow | d.factorytrack).items()}
    exact = {
        "buyer": 30,
        "supplier": 50,
        "sku": 200,
        "sales_order": 2000,
        "production_line": 10,
        "station": 20,
        "device": 10,
        "agv": 5,
    }
    assert {k: n[k] for k in exact} == exact
    assert n["invoice"] == pytest.approx(5_000, rel=0.1)
    assert n["production_record"] == pytest.approx(50_000, rel=0.1)
    assert n["inventory_movement"] == pytest.approx(100_000, rel=0.1)
    shipped = [o for o in d.textileflow["sales_order"] if o["shipped_date"]]
    on_time = sum(o["shipped_date"] <= o["delivery_date"] for o in shipped) / len(shipped)
    assert 0.8 < on_time < 0.97


def test_catalogue_is_knitwear_with_explicit_units(t):
    assert {p["category"] for p in t["product"]} == {"T-Shirt", "Polo Shirt", "Sweatpants", "Hoodie"}
    units = {m["name"].rsplit(" ", 1)[0]: m["uom"] for m in t["material"]}
    assert {m["uom"] for m in t["material"] if m["category"] == "FABRIC"} == {"KG"}
    assert units["Export carton"] == "CTN"
    assert units["Waistband elastic"] == "M"
    assert {f["currency"] for f in t["fx_rate"]} >= {"USD", "BDT"}


def test_same_seed_gives_identical_files_and_another_seed_does_not(tmp_path):
    a = write_dataset(preset("small"), tmp_path / "a")
    time.sleep(2.1)  # ZIP timestamps have two-second steps, so a time-dependent file must now differ
    b = write_dataset(preset("small"), tmp_path / "b")
    c = write_dataset(preset("small", seed=7), tmp_path / "c", documents=False)
    assert a["sha256"] == b["sha256"]
    assert a["sha256"]["textileflow/sales_order.csv"] != c["sha256"]["textileflow/sales_order.csv"]


def test_foreign_keys_resolve(t):
    links = {
        "buyer_id": "buyer",
        "supplier_id": "supplier",
        "material_id": "material",
        "product_id": "product",
        "sku_id": "sku",
        "order_id": "sales_order",
        "supplier_po_id": "supplier_po",
        "line_id": "production_line",
        "supplier_po_line_id": "supplier_po_line",
        "invoice_id": "invoice",
    }
    for table, rows in t.items():
        for column, target in links.items():
            if column in rows[0]:
                bad = [r for r in rows if r[column] is not None and not 1 <= r[column] <= len(t[target])]
                assert not bad, f"{table}.{column}"


def test_stock_never_goes_negative_at_any_point_in_time(t):
    balance = defaultdict(Decimal)
    for m in t["inventory_movement"]:
        key = (m["material_id"], m["sku_id"], m["location"])
        balance[key] += m["quantity"]
        assert balance[key] >= 0, m


def test_some_materials_are_short_so_the_shortage_view_has_real_cases():
    d = generate(preset("medium")).textileflow
    raw, waiting = defaultdict(Decimal), defaultdict(Decimal)
    for m in d["inventory_movement"]:
        if m["location"] == "RAW":
            raw[m["material_id"]] += m["quantity"]
    product = {s["id"]: s["product_id"] for s in d["sku"]}
    parts = defaultdict(list)
    for b in d["bom_item"]:
        parts[b["product_id"]].append(b)
    pending = {
        o["id"]
        for o in d["sales_order"]
        if o["status"] in ("APPROVED", "MATERIAL_PENDING", "PRODUCTION_READY")
    }
    for x in d["sales_order_line"]:
        if x["order_id"] in pending:
            for b in parts[product[x["sku_id"]]]:
                waiting[b["material_id"]] += x["quantity"] * b["qty_per_unit"] * (1 + b["wastage_rate"])
    on_order = defaultdict(Decimal)
    is_open = {p["id"] for p in d["supplier_po"] if p["status"] == "OPEN"}
    for x in d["supplier_po_line"]:
        if x["supplier_po_id"] in is_open:
            on_order[x["material_id"]] += x["quantity"]
    short = [
        m for m in d["material"] if waiting[m["id"]] + m["safety_stock"] > raw[m["id"]] + on_order[m["id"]]
    ]
    assert 3 <= len(short) < len(d["material"]) * 0.8


def test_shipped_orders_were_produced_and_invoiced_in_full(t):
    ordered, made = Counter(), Counter()
    for x in t["sales_order_line"]:
        ordered[x["order_id"]] += x["quantity"]
    for x in t["production_record"]:
        made[x["order_id"]] += x["qty_good"]
    invoiced = {i["order_id"] for i in t["invoice"] if i["kind"] == "SALES"}
    shipped = [o for o in t["sales_order"] if o["shipped_date"]]
    assert shipped
    for o in shipped:
        assert made[o["id"]] == ordered[o["id"]]
        assert o["id"] in invoiced


def test_invoice_totals_equal_their_lines(t):
    totals = defaultdict(Decimal)
    for x in t["invoice_line"]:
        totals[x["invoice_id"]] += x["amount"]
    assert all(totals[i["id"]] == i["total"] for i in t["invoice"])


def test_no_record_is_dated_after_the_as_of_day(ds, t):
    end = ds.config.as_of
    assert max(r["work_date"] for r in t["production_record"]) <= end
    assert max(r["received_date"] for r in t["goods_receipt"]) <= end
    assert max(r["issue_date"] for r in t["invoice"]) <= end
    assert max(r["occurred_at"].date() for r in t["inventory_movement"]) <= end


def test_supplier_delay_labels_match_receipts_that_really_were_late(ds, t):
    line_of = {x["supplier_po_id"]: x["id"] for x in t["supplier_po_line"]}
    received = {g["supplier_po_line_id"]: g["received_date"] for g in t["goods_receipt"]}
    checked = 0
    for label in (x for x in ds.labels if x["anomaly"] == "supplier_delay"):
        arrived = received.get(line_of[label["entity_id"]])
        if arrived:
            assert arrived - t["supplier_po"][label["entity_id"] - 1]["expected_date"] >= timedelta(days=7)
            checked += 1
    assert checked


def test_zero_rates_inject_nothing_and_labels_never_reach_application_data():
    d = generate(preset("small", anomalies=CLEAN))
    # Late orders are a consequence of queueing, not an injected cause.
    assert {x["anomaly"] for x in d.labels} <= {"delayed_order"}
    columns = {c for rows in (d.textileflow | d.factorytrack).values() for c in rows[0]}
    assert not {c for c in columns if "anomal" in c or "label" in c or "truth" in c}


def test_bad_configuration_is_refused():
    with pytest.raises(ValueError):
        SynthConfig(orders=0)
    with pytest.raises(ValueError):
        SynthConfig(anomalies=AnomalyRates(duplicate_invoice=1.5))


def test_existing_output_is_not_overwritten(tmp_path):
    (tmp_path / "keep.txt").write_text("mine")
    with pytest.raises(FileExistsError):
        write_dataset(preset("small"), tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "mine"
