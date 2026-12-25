# ROI calculation

ILLUSTRATIVE INPUTS ONLY. Every quantity and price in this file is an assumption written for the demo, not a measurement from any factory. Replace each with the factory's own figures from the pilot baseline (docs/business/PILOT_PLAN.md) before drawing any conclusion. No GarmentOS saving has been measured.

Currency USD; horizon 3 years; discount rate 12.0%.

| Option | Scenario | Cash benefit / yr | Running cost / yr | One-off cost | NPV | Payback | Capacity released / yr | Possible revenue / yr |
|---|---|---|---|---|---|---|---|---|
| Manual (today) | conservative | USD 0 | USD 0 | USD 0 | USD 0 | none (net cash not positive) | USD 0 | USD 0 |
| Manual (today) | base | USD 0 | USD 0 | USD 0 | USD 0 | none (net cash not positive) | USD 0 | USD 0 |
| Manual (today) | optimistic | USD 0 | USD 0 | USD 0 | USD 0 | none (net cash not positive) | USD 0 | USD 0 |
| TextileFlow: document intake, stock ledger, invoice matching | conservative | USD 6,000 | USD 8,640 | USD 16,800 | USD -24,480 | none (net cash not positive) | USD 900 | USD 0 |
| TextileFlow: document intake, stock ledger, invoice matching | base | USD 10,000 | USD 7,200 | USD 14,000 | USD -9,507 | beyond the horizon (5.9 years at the steady rate) | USD 1,500 | USD 0 |
| TextileFlow: document intake, stock ledger, invoice matching | optimistic | USD 12,500 | USD 6,480 | USD 12,600 | USD -931 | 2.6 years | USD 1,875 | USD 0 |
| VisionQC: fabric inspection with a person reviewing | conservative | USD 1,800 | USD 2,940 | USD 10,800 | USD -14,074 | none (net cash not positive) | USD 600 | USD 0 |
| VisionQC: fabric inspection with a person reviewing | base | USD 3,000 | USD 2,450 | USD 9,000 | USD -8,572 | beyond the horizon (18.2 years at the steady rate) | USD 1,000 | USD 0 |
| VisionQC: fabric inspection with a person reviewing | optimistic | USD 3,750 | USD 2,205 | USD 8,100 | USD -5,505 | beyond the horizon (6.1 years at the steady rate) | USD 1,250 | USD 0 |
| FactoryTrack: labelled batches and floor tracking | conservative | USD 1,296 | USD 2,520 | USD 7,800 | USD -11,029 | none (net cash not positive) | USD 1,350 | USD 0 |
| FactoryTrack: labelled batches and floor tracking | base | USD 2,160 | USD 2,100 | USD 6,500 | USD -6,838 | beyond the horizon (117.3 years at the steady rate) | USD 2,250 | USD 0 |
| FactoryTrack: labelled batches and floor tracking | optimistic | USD 2,700 | USD 1,890 | USD 5,850 | USD -4,507 | beyond the horizon (8.1 years at the steady rate) | USD 2,812 | USD 0 |
| Virtual logistics: three vehicles instead of trolleys (simulation only) | conservative | USD 0 | USD 11,880 | USD 122,400 | USD -150,934 | none (net cash not positive) | USD 10,890 | USD 0 |
| Virtual logistics: three vehicles instead of trolleys (simulation only) | base | USD 0 | USD 9,900 | USD 102,000 | USD -125,778 | none (net cash not positive) | USD 18,150 | USD 0 |
| Virtual logistics: three vehicles instead of trolleys (simulation only) | optimistic | USD 0 | USD 8,910 | USD 91,800 | USD -113,200 | none (net cash not positive) | USD 22,688 | USD 0 |

Capacity and revenue are shown apart and are not in NPV or payback.

## Manual (today)

Cash benefit by evidence: measured 0%, simulated 0%, assumed 0%.

| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |
|---|---|---|---|---|---|---|---|

## TextileFlow: document intake, stock ledger, invoice matching

Cash benefit by evidence: measured 0%, simulated 0%, assumed 100%.

| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |
|---|---|---|---|---|---|---|---|
| Supplier overbilling caught before payment | supplier_overbilling | cash | assumed | 2,000,000 USD of supplier invoices | 0% | USD 1.00 | USD 10,000 |
| Clerk time released from re-typing orders | order_entry_time | capacity | assumed | 1,200 hours | 50% | USD 2.50 | USD 1,500 |

Sensitivity of base NPV, each input -20% / +20%:

- benefit: Supplier overbilling caught before payment: USD -13,864 to USD -5,150
- cost: support: USD -6,625 to USD -12,389
- cost: integration: USD -7,107 to USD -11,907
- cost: maintenance: USD -8,931 to USD -10,083
- cost: training: USD -9,107 to USD -9,907

## VisionQC: fabric inspection with a person reviewing

Cash benefit by evidence: measured 0%, simulated 0%, assumed 100%.

| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |
|---|---|---|---|---|---|---|---|
| Defective fabric stopped before cutting | fabric_defects_cut | cash | assumed | 300,000 USD of fabric cut | 1% | USD 1.00 | USD 3,000 |
| Inspector time released | inspection_time | capacity | assumed | 2,000 hours | 20% | USD 2.50 | USD 1,000 |

Sensitivity of base NPV, each input -20% / +20%:

- benefit: Defective fabric stopped before cutting: USD -9,834 to USD -7,309
- cost: capital: USD -7,372 to USD -9,772
- cost: support: USD -7,851 to USD -9,292
- cost: installation: USD -8,172 to USD -8,972
- cost: maintenance: USD -8,188 to USD -8,956
- cost: training: USD -8,372 to USD -8,772

## FactoryTrack: labelled batches and floor tracking

Cash benefit by evidence: measured 0%, simulated 0%, assumed 100%.

| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |
|---|---|---|---|---|---|---|---|
| Rolls no longer lost or written off | lost_rolls | cash | assumed | 24 rolls | 50% | USD 180.00 | USD 2,160 |
| Time spent searching for batches | search_time | capacity | assumed | 1,500 hours | 60% | USD 2.50 | USD 2,250 |

Sensitivity of base NPV, each input -20% / +20%:

- benefit: Rolls no longer lost or written off: USD -7,779 to USD -5,897
- cost: capital: USD -6,038 to USD -7,638
- cost: support: USD -6,117 to USD -7,559
- cost: installation: USD -6,538 to USD -7,138
- cost: maintenance: USD -6,550 to USD -7,126
- cost: training: USD -6,638 to USD -7,038

## Virtual logistics: three vehicles instead of trolleys (simulation only)

Cash benefit by evidence: measured 0%, simulated 0%, assumed 0%.

| Benefit | Driver | Kind | Source | Quantity / yr | Share | Value per unit | Per year |
|---|---|---|---|---|---|---|---|
| Shorter distance travelled per shift (2.7 km of about 22.7 km) | travel_distance | capacity | simulated | 300 shifts | 100% | USD 0.50 | USD 150 |
| Trolley operators moved to other work | transport_labour | capacity | assumed | 7,200 hours | 100% | USD 2.50 | USD 18,000 |

Sensitivity of base NPV, each input -20% / +20%:

- cost: capital: USD -107,778 to USD -143,778
- cost: maintenance: USD -122,896 to USD -128,660
- cost: installation: USD -123,778 to USD -127,778
- cost: software: USD -124,337 to USD -127,219
- cost: energy: USD -125,346 to USD -126,210
- cost: training: USD -125,378 to USD -126,178

