"""The ROI calculator's rules: no double counting, no payback without positive net cash, cash kept apart
from capacity and revenue, ramp-up and discounting as documented."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("roi", Path(__file__).parents[1] / "roi/roi.py")
assert spec and spec.loader  # noqa: S101
roi = importlib.util.module_from_spec(spec)
sys.modules["roi"] = roi  # dataclasses look their module up while loading
spec.loader.exec_module(roi)

EXAMPLE = Path(__file__).parents[2] / "docs/business/roi_example.json"


def config(benefits, costs=None, ramp=0, rate=0.0, years=3):
    return {
        "currency": "USD",
        "horizon_years": years,
        "discount_rate": rate,
        "options": [
            {"name": "A", "costs": costs or {"capital": 1000}, "ramp_up_months": ramp, "benefits": benefits}
        ],
    }


def cash(value, driver="waste", source="assumed", kind="cash"):
    return {
        "name": driver,
        "driver": driver,
        "kind": kind,
        "source": source,
        "annual_quantity": 1,
        "unit": "year",
        "value_per_unit": value,
        "share_affected": 1,
    }


def base(cfg):
    return roi.report(cfg)["options"][0]["scenarios"]["base"]


def test_payback_and_npv_follow_the_formulas():
    r = base(config([cash(500)], {"capital": 1000, "software": 100}, rate=0.1))
    assert r["net_cash_per_year_after_ramp_up"] == 400
    assert r["payback_years"] == pytest.approx(2.5)
    assert r["npv"] == pytest.approx(-1000 + 400 / 1.1 + 400 / 1.1**2 + 400 / 1.1**3)


def test_ramp_up_reduces_only_the_first_year():
    r = base(config([cash(1200)], {"capital": 1200}, ramp=6))
    # Year 1 earns 600, year 2 the remaining 600 of 1200.
    assert r["payback_years"] == pytest.approx(1.5)


def test_no_finite_payback_when_net_cash_is_zero_or_negative():
    assert base(config([cash(100)], {"capital": 1000, "software": 100}))["payback_years"] is None
    assert base(config([cash(50)], {"capital": 1000, "software": 100}))["payback_years"] is None
    assert base(config([], {"capital": 1000}))["payback_years"] is None


def test_capacity_and_revenue_never_enter_cash_figures():
    r = base(
        config(
            [
                cash(100),
                cash(5000, driver="hours", kind="capacity"),
                cash(9000, driver="sales", kind="revenue"),
            ],
            {"capital": 1000},
        )
    )
    assert r["cash_benefit_per_year"] == 100
    assert r["capacity_benefit_per_year"] == 5000
    assert r["revenue_benefit_per_year"] == 9000
    assert r["npv"] == pytest.approx(-700)


def test_the_same_driver_cannot_be_counted_twice():
    with pytest.raises(roi.InputError, match="already counted"):
        roi.report(config([cash(100), cash(200)]))


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "savings"},
        {"source": "vendor brochure"},
        {"share_affected": 1.5},
        {"annual_quantity": -3},
        {"driver": ""},
    ],
)
def test_invalid_benefits_are_refused(bad):
    with pytest.raises(roi.InputError):
        roi.report(config([cash(100) | bad]))


def test_scenarios_scale_benefits_and_costs():
    out = roi.report(config([cash(1000)], {"capital": 1000}))["options"][0]["scenarios"]
    assert out["conservative"]["cash_benefit_per_year"] == pytest.approx(600)
    assert out["conservative"]["one_off_cost"] == pytest.approx(1200)
    assert out["optimistic"]["cash_benefit_per_year"] == pytest.approx(1250)


def test_sensitivity_moves_one_input_and_restores_it():
    cfg = config([cash(1000)], {"capital": 1000})
    result = roi.report(cfg)["options"][0]
    rows = {r["input"]: r for r in result["sensitivity"]}
    assert (
        rows["benefit: waste"]["npv_low"]
        < rows["benefit: waste"]["base_npv"]
        < rows["benefit: waste"]["npv_high"]
    )
    assert result["benefits"][0]["value_per_unit"] == 1000  # unchanged after the sweep


def test_the_example_file_runs_and_labels_its_evidence():
    data = json.loads(EXAMPLE.read_text())
    result = roi.report(data)
    text = roi.markdown(result, data.get("note", ""))
    assert "measured" in text and "simulated" in text and "assumed" in text
    assert all(b["source"] != "measured" for o in data["options"] for b in o["benefits"])
