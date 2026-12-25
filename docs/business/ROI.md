# ROI calculator

`scripts/roi/roi.py` turns a factory's own figures into payback, net present value and sensitivity for each
option. It measures nothing: the result is only as good as its inputs. No saving from GarmentOS has been
measured anywhere.

```sh
.venv/bin/python scripts/roi/roi.py docs/business/roi_example.json
.venv/bin/python scripts/roi/roi.py my_factory.json --markdown my_factory.md
```

[roi_example.json](roi_example.json) holds illustrative inputs only; its output is in
[ROI_EXAMPLE.md](ROI_EXAMPLE.md). With those inputs no option pays back within three years in the base
case, and the vehicle option never does: that is a property of the made-up numbers, shown to demonstrate
the calculation.

## Inputs

| Field | Unit | Meaning |
|---|---|---|
| `currency` | ISO code | One currency for every amount in the file |
| `horizon_years` | years | Years counted in NPV |
| `discount_rate` | fraction per year | For NPV |
| `scenarios` | factors | Multipliers on benefits and costs (default: conservative 0.6 and 1.2, base 1 and 1, optimistic 1.25 and 0.9) |
| `costs.capital`, `installation`, `training`, `integration` | currency, once | Spent in year 0 |
| `costs.software`, `maintenance`, `energy`, `support` | currency per year | Spent every year |
| `ramp_up_months` | months, 0–12 | Months of the first year with no benefit |
| benefit `annual_quantity` | the line's `unit` per year | Volume affected (for example rolls inspected, invoice value) |
| benefit `share_affected` | fraction 0–1 | Share of that volume the change improves |
| benefit `value_per_unit` | currency per unit | What one unit of improvement is worth |
| benefit `kind` | `cash`, `capacity`, `revenue` | Money saved; time or capacity released; sales that might follow |
| benefit `source` | `measured`, `simulated`, `assumed` | Where the number comes from |
| benefit `driver` | text | What the saving comes from; unique within an option |

## Formulas

```
benefit per year      = annual_quantity × share_affected × value_per_unit
first-year benefit    = benefit × (12 − ramp_up_months) / 12
net cash in a year    = cash benefits − running costs
payback               = years until cumulative net cash ≥ one-off cost; none if net cash ≤ 0
NPV                   = − one-off cost + Σ net cash in year t / (1 + rate)^t
```

## What the calculator refuses or keeps apart

- **Double counting.** Two benefit lines with the same driver in one option are refused. Write "less fabric
  wasted" once, not again as "lower material cost".
- **Capacity and revenue are not cash.** Hours released only become money if people are redeployed or hiring
  is avoided; sales that might follow are a hope. Both are reported beside the cash figures and never added.
- **No payback without positive net cash.** The result says "none", never a negative or infinite number.
  A payback beyond the horizon is labelled as such.
- **Evidence is visible.** The report shows the share of cash benefit from measured, simulated and assumed
  inputs. Simulation results from GarmentOS describe a made-up floor and must be labelled `simulated`.

## Where real inputs come from

Phase 2 of the [pilot plan](PILOT_PLAN.md) records the baseline. Costs come from written vendor offers
([BUILD_VS_BUY.md](BUILD_VS_BUY.md)). Only figures from the pilot's own before-and-after measurement may be
marked `measured`.

Tested by `scripts/tests/test_roi.py` (formulas, ramp-up, zero and negative benefit, scenarios, sensitivity,
refusal of double counting and invalid inputs).
