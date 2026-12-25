"""Return-on-investment calculator for GarmentOS options. Every number is an input; nothing is measured here.

    .venv/bin/python scripts/roi/roi.py docs/business/roi_example.json            # prints a report
    .venv/bin/python scripts/roi/roi.py my_factory.json --markdown out.md

The input file names a currency, a horizon in years, a discount rate, scenario factors and a list of options
(manual baseline excluded: every figure is a change against today's way of working). Each option has costs
and benefit lines. Formulas, all per year unless stated:

    benefit line   = annual_quantity x share_affected x value_per_unit           (in the file's currency)
    year 1 benefit = benefit x (12 - ramp_up_months) / 12;   later years: full benefit
    running cost   = software + maintenance + energy + support                    (every year)
    one-off cost   = capital + installation + training + integration              (year 0)
    net cash, year = cash benefits - running cost
    payback        = years until cumulative net cash covers the one-off cost; none if it never does
    NPV            = -one-off + sum over years of net cash / (1 + rate) ** year

Rules that keep the result honest:
- Only benefits of kind `cash` enter payback and NPV. `capacity` (hours or machine time released) and
  `revenue` (sales that might follow) are totalled separately and never added to cash.
- Each benefit names its `driver` (for example `fabric_waste`). Two lines in one option with the same driver
  are refused: the same saving cannot be counted twice.
- Each benefit states its `source`: `measured` (a pilot measured it), `simulated` (from a GarmentOS simulation,
  which says nothing about a real floor) or `assumed`. The report shows the share of cash benefit by source.
- A zero or negative net cash flow gives no finite payback, never a negative or infinite number.
- Scenarios multiply benefits and costs by the file's factors; sensitivity moves one input at a time.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KINDS = ("cash", "capacity", "revenue")
SOURCES = ("measured", "simulated", "assumed")
ONE_OFF = ("capital", "installation", "training", "integration")
RUNNING = ("software", "maintenance", "energy", "support")


class InputError(ValueError):
    pass


@dataclass
class Benefit:
    name: str
    driver: str
    kind: str
    source: str
    annual_quantity: float
    unit: str
    value_per_unit: float
    share_affected: float

    @property
    def annual(self) -> float:
        return self.annual_quantity * self.share_affected * self.value_per_unit


@dataclass
class Option:
    name: str
    costs: dict[str, float]
    ramp_up_months: float
    benefits: list[Benefit] = field(default_factory=list)


def _number(data: dict[str, Any], key: str, where: str, minimum: float | None = 0.0) -> float:
    value = data.get(key, 0)
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise InputError(f"{where}: {key} must be a number")
    if minimum is not None and value < minimum:
        raise InputError(f"{where}: {key} must be at least {minimum}")
    return float(value)


def parse(config: dict[str, Any]) -> tuple[dict[str, Any], list[Option]]:
    settings = {
        "currency": str(config.get("currency") or ""),
        "horizon_years": int(_number(config, "horizon_years", "file", 1)),
        "discount_rate": _number(config, "discount_rate", "file", 0),
        "scenarios": config.get("scenarios")
        or {
            "conservative": {"benefits": 0.6, "costs": 1.2},
            "base": {"benefits": 1.0, "costs": 1.0},
            "optimistic": {"benefits": 1.25, "costs": 0.9},
        },
    }
    if not settings["currency"]:
        raise InputError("file: currency is required")
    options = []
    for o in config.get("options", []):
        where = f"option {o.get('name', '?')}"
        costs = {k: _number(o.get("costs", {}), k, where) for k in (*ONE_OFF, *RUNNING)}
        unknown = set(o.get("costs", {})) - set(costs)
        if unknown:
            raise InputError(f"{where}: unknown cost {sorted(unknown)}")
        ramp = _number(o, "ramp_up_months", where)
        if ramp > 12:
            raise InputError(f"{where}: ramp_up_months above 12 is not supported; split the option")
        option = Option(str(o["name"]), costs, ramp)
        drivers: set[str] = set()
        for b in o.get("benefits", []):
            w = f"{where}, benefit {b.get('name', '?')}"
            if b.get("kind") not in KINDS:
                raise InputError(f"{w}: kind must be one of {KINDS}")
            if b.get("source") not in SOURCES:
                raise InputError(f"{w}: source must be one of {SOURCES}")
            driver = str(b.get("driver") or "")
            if not driver:
                raise InputError(f"{w}: driver is required")
            if driver in drivers:
                raise InputError(f"{w}: driver {driver} is already counted in this option")
            drivers.add(driver)
            share = _number(b, "share_affected", w)
            if share > 1:
                raise InputError(f"{w}: share_affected is a fraction between 0 and 1")
            option.benefits.append(
                Benefit(
                    str(b["name"]),
                    driver,
                    b["kind"],
                    b["source"],
                    _number(b, "annual_quantity", w),
                    str(b.get("unit") or ""),
                    _number(b, "value_per_unit", w, None),
                    share,
                )
            )
        options.append(option)
    if not options:
        raise InputError("file: no options")
    return settings, options


def evaluate(
    option: Option, settings: dict[str, Any], benefit_factor: float = 1.0, cost_factor: float = 1.0
) -> dict[str, Any]:
    cash = sum(b.annual for b in option.benefits if b.kind == "cash") * benefit_factor
    one_off = sum(option.costs[k] for k in ONE_OFF) * cost_factor
    running = sum(option.costs[k] for k in RUNNING) * cost_factor
    years = settings["horizon_years"]
    rate = settings["discount_rate"]
    flows = []
    for year in range(1, years + 1):
        scale = (12 - option.ramp_up_months) / 12 if year == 1 else 1.0
        flows.append(cash * scale - running)
    npv = -one_off + sum(f / (1 + rate) ** y for y, f in enumerate(flows, start=1))
    payback: float | None = None
    covered = 0.0
    if one_off == 0 and flows[0] > 0:
        payback = 0.0
    else:
        for y, f in enumerate(flows, start=1):
            if f > 0 and covered + f >= one_off:
                payback = y - 1 + (one_off - covered) / f
                break
            covered += f
        if payback is None and flows[-1] > 0:
            # Beyond the horizon at the steady yearly rate; still finite.
            payback = years + (one_off - covered) / flows[-1]
    by_source = {
        s: sum(b.annual for b in option.benefits if b.kind == "cash" and b.source == s) * benefit_factor
        for s in SOURCES
    }
    return {
        "cash_benefit_per_year": cash,
        "capacity_benefit_per_year": sum(b.annual for b in option.benefits if b.kind == "capacity")
        * benefit_factor,
        "revenue_benefit_per_year": sum(b.annual for b in option.benefits if b.kind == "revenue")
        * benefit_factor,
        "one_off_cost": one_off,
        "running_cost_per_year": running,
        "net_cash_per_year_after_ramp_up": cash - running,
        "npv": npv,
        "payback_years": payback,
        "cash_benefit_by_source": by_source,
    }


def sensitivity(option: Option, settings: dict[str, Any], swing: float = 0.2) -> list[dict[str, Any]]:
    """NPV when one input moves by +/- swing, the others at base; largest effect first."""
    base = evaluate(option, settings)["npv"]
    rows = []
    targets: list[tuple[str, Any]] = [(f"benefit: {b.name}", b) for b in option.benefits if b.kind == "cash"]
    targets += [(f"cost: {k}", k) for k in (*ONE_OFF, *RUNNING) if option.costs[k]]
    for label, target in targets:
        results = []
        for direction in (-1, 1):
            factor = 1 + direction * swing
            if isinstance(target, Benefit):
                original = target.value_per_unit
                target.value_per_unit = original * factor
                results.append(evaluate(option, settings)["npv"])
                target.value_per_unit = original
            else:
                original = option.costs[target]
                option.costs[target] = original * factor
                results.append(evaluate(option, settings)["npv"])
                option.costs[target] = original
        rows.append(
            {
                "input": label,
                "npv_low": results[0],
                "npv_high": results[1],
                "range": abs(results[1] - results[0]),
            }
        )
    rows.sort(key=lambda r: -r["range"])
    return [r | {"base_npv": base} for r in rows]


def report(config: dict[str, Any]) -> dict[str, Any]:
    settings, options = parse(config)
    out: dict[str, Any] = {"settings": settings, "options": []}
    for o in options:
        out["options"].append(
            {
                "name": o.name,
                "scenarios": {
                    name: evaluate(o, settings, f["benefits"], f["costs"])
                    for name, f in settings["scenarios"].items()
                },
                "sensitivity": sensitivity(o, settings),
                "benefits": [b.__dict__ | {"annual": b.annual} for b in o.benefits],
            }
        )
    return out


def money(value: float, currency: str) -> str:
    return f"{currency} {value:,.0f}"


def markdown(result: dict[str, Any], note: str = "") -> str:
    s = result["settings"]
    c = s["currency"]
    lines = [
        "# ROI calculation",
        "",
        note or "Every figure below comes from the input file. Nothing here was measured in a factory.",
        "",
        f"Currency {c}; horizon {s['horizon_years']} years; discount rate {s['discount_rate']:.1%}.",
        "",
        "| Option | Scenario | Cash benefit / yr | Running cost / yr | One-off cost | NPV | Payback | Capacity released / yr | Possible revenue / yr |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for o in result["options"]:
        for name, r in o["scenarios"].items():
            if r["payback_years"] is None:
                payback = "none (net cash not positive)"
            elif r["payback_years"] > s["horizon_years"]:
                payback = f"beyond the horizon ({r['payback_years']:.1f} years at the steady rate)"
            else:
                payback = f"{r['payback_years']:.1f} years"
            lines.append(
                f"| {o['name']} | {name} | {money(r['cash_benefit_per_year'], c)} | {money(r['running_cost_per_year'], c)} "
                f"| {money(r['one_off_cost'], c)} | {money(r['npv'], c)} | {payback} | {money(r['capacity_benefit_per_year'], c)} "
                f"| {money(r['revenue_benefit_per_year'], c)} |"
            )
    lines += ["", "Capacity and revenue are shown apart and are not in NPV or payback.", ""]
    for o in result["options"]:
        base = o["scenarios"].get("base") or next(iter(o["scenarios"].values()))
        src = base["cash_benefit_by_source"]
        total = sum(src.values()) or 1
        lines += [
            f"## {o['name']}",
            "",
            "Cash benefit by evidence: "
            + ", ".join(f"{k} {100 * v / total:.0f}%" for k, v in src.items())
            + ".",
            "",
            "| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for b in o["benefits"]:
            lines.append(
                f"| {b['name']} | {b['driver']} | {b['kind']} | {b['source']} | {b['annual_quantity']:,.0f} {b['unit']} "
                f"| {b['share_affected']:.0%} | {c} {b['value_per_unit']:,.2f} | {money(b['annual'], c)} |"
            )
        if o["sensitivity"]:
            lines += ["", "Sensitivity of base NPV, each input -20% / +20%:", ""]
            for r in o["sensitivity"][:6]:
                lines.append(f"- {r['input']}: {money(r['npv_low'], c)} to {money(r['npv_high'], c)}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", type=Path)
    p.add_argument("--markdown", type=Path, help="also write the report here")
    a = p.parse_args()
    config = json.loads(a.input.read_text())
    try:
        result = report(config)
    except InputError as e:
        print(f"Input error: {e}", file=sys.stderr)
        return 2
    text = markdown(result, config.get("note", ""))
    print(text)
    if a.markdown:
        a.markdown.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
