from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date


@dataclass(frozen=True)
class AnomalyRates:
    """Share of eligible records affected. Every injected case is written to the ground-truth file."""

    duplicate_invoice: float = 0.012
    invoice_quantity: float = 0.02
    invoice_price: float = 0.01
    unsupported_charge: float = 0.008
    supplier_delay: float = 0.08
    fabric_defect: float = 0.03
    machine_downtime: float = 0.02
    production_loss: float = 0.01
    inventory_discrepancy: float = 0.06
    missing_material_scan: float = 0.015
    transport_congestion: float = 0.04  # share of working days
    device_failure: float = 0.03  # share of device-days


@dataclass(frozen=True)
class SynthConfig:
    name: str = "medium"
    seed: int = 42
    as_of: date = date(2026, 12, 15)
    buyers: int = 30
    suppliers: int = 50
    materials: int = 60
    products: int = 50
    skus_per_product: int = 4  # medium: 50 styles x 4 colour/size variants = 200 SKUs
    orders: int = 2000
    lines: int = 10
    production_records: int = 50_000
    documents: int = 300
    stations: int = 20
    devices: int = 10
    agvs: int = 5
    hours_per_day: int = 8
    line_load: float = 0.86  # share of line hours that orders would fill if nothing went wrong
    replenishment_days: int = 14
    anomalies: AnomalyRates = field(default_factory=AnomalyRates)

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            if isinstance(value, int) and not isinstance(value, bool) and f.name != "seed" and value < 1:
                raise ValueError(f"{f.name} must be at least 1")
        if not 0.1 <= self.line_load <= 0.95:
            raise ValueError("line_load must be between 0.1 and 0.95")
        if self.materials < 14:
            raise ValueError("materials must be at least 14 so every BOM can be filled")
        for name, rate in asdict(self.anomalies).items():
            if not 0 <= rate <= 1:
                raise ValueError(f"anomaly rate {name} must be between 0 and 1")


PRESETS = {
    "small": SynthConfig(
        name="small",
        buyers=8,
        suppliers=15,
        materials=24,
        products=12,
        skus_per_product=4,
        orders=160,
        lines=4,
        production_records=5_000,
        documents=55,
        stations=10,
        devices=5,
        agvs=2,
    ),
    "medium": SynthConfig(),
    "large": SynthConfig(
        name="large",
        buyers=80,
        suppliers=120,
        materials=120,
        products=250,
        orders=8_000,
        lines=25,
        production_records=200_000,
        documents=1_000,
        stations=40,
        devices=30,
        agvs=12,
    ),
}


def preset(name: str, **overrides) -> SynthConfig:
    return replace(PRESETS[name], **{k: v for k, v in overrides.items() if v is not None})
