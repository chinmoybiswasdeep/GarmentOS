"""Stations from the layout file, virtual readers, virtual vehicles and a few labelled batches for the demo.
All synthetic.

Safe to run again: existing rows are kept. The demo batches are loaded directly (no events), since they
stand for what was on the floor before the demo started; their movements are marked NOT_SENT, since the
stock owner never heard of them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from . import layout as layouts
from .genealogy import Entry, record
from .models import Batch, Device, FleetVehicle, Layout, Movement, MovementPosting, Station

# code, description, material (a TextileFlow material code), quantity, unit, where it is. A roll in a raw
# store names a KG fabric that both the small and medium TextileFlow datasets hold in raw stock, so the two
# agree in reconciliation.
BATCHES = [
    ("ROLL-24001", "Single jersey 160 gsm, black", "MAT-011", "21.400", "KG", "WH-RAW"),
    ("ROLL-24002", "Single jersey 160 gsm, white", "MAT-003", "22.150", "KG", "WH-RAW"),
    ("ROLL-24003", "Pique 220 gsm, navy", "MAT-002", "19.800", "KG", "FAB-IN"),
    ("ROLL-24004", "Fleece 280 gsm, grey marl", "MAT-012", "24.600", "KG", "CUT"),
    ("BND-31001", "Cut bundle, crew T-shirt body, black M", None, "40", "PCS", "SEW-A"),
    ("BND-31002", "Cut bundle, crew T-shirt body, black L", None, "40", "PCS", "SEW-B"),
    ("BND-31003", "Cut bundle, polo front, navy M", None, "30", "PCS", "FIN"),
    ("CTN-50001", "Carton, 24 T-shirts, black assorted", None, "1", "CTN", "WH-FG"),
]
# Virtual vehicles: code and starting charge (%). All start at the charger.
VEHICLES = [("AGV-01", "100.0"), ("AGV-02", "80.0"), ("AGV-03", "65.0")]
SYSTEM = (0, "Demo data")


def load(engine: Engine, factory_id: int = 1, code: str = "knit-floor") -> int:
    layout = layouts.load(code)
    added = 0
    with Session(engine) as db, db.begin():
        if (
            db.scalar(
                select(Layout.id).where(
                    Layout.factory_id == factory_id,
                    Layout.code == layout.code,
                    Layout.version == layout.version,
                )
            )
            is None
        ):
            db.add(Layout(factory_id=factory_id, code=layout.code, version=layout.version, spec=layout.spec))
        stations: dict[str, Station] = {}
        for s in layout.stations.values():
            row = db.scalar(select(Station).where(Station.factory_id == factory_id, Station.code == s.code))
            if row is None:
                row = Station(factory_id=factory_id, code=s.code)
                db.add(row)
                added += 1
            row.name, row.kind, row.x_m, row.y_m, row.capacity = s.name, s.kind, s.x_m, s.y_m, s.capacity
            stations[s.code] = row
        db.flush()
        readers = [(f"QR-{c}", "QR_SCANNER", c) for c in layout.stations if c != layout.charger]
        readers += [("GATE-WH-RAW", "RFID_GATE", "WH-RAW"), ("GATE-DISP", "RFID_GATE", "DISP")]
        for dcode, kind, where in readers:
            if (
                db.scalar(select(Device.id).where(Device.factory_id == factory_id, Device.code == dcode))
                is None
            ):
                db.add(Device(factory_id=factory_id, code=dcode, kind=kind, station_id=stations[where].id))
        for vcode, charge in VEHICLES:
            if (
                db.scalar(
                    select(FleetVehicle.id).where(
                        FleetVehicle.factory_id == factory_id, FleetVehicle.code == vcode
                    )
                )
                is None
            ):
                db.add(
                    FleetVehicle(
                        factory_id=factory_id,
                        code=vcode,
                        station_id=stations[layout.charger].id,
                        battery_pct=Decimal(charge),
                    )
                )
        start = datetime.now(UTC) - timedelta(hours=2)
        for bcode, description, material, qty, uom, where in BATCHES:
            if db.scalar(select(Batch.id).where(Batch.factory_id == factory_id, Batch.code == bcode)):
                continue
            batch = Batch(
                factory_id=factory_id,
                code=bcode,
                description=description,
                material_ref=material,
                quantity=Decimal(qty),
                uom=uom,
                station_id=stations[where].id,
                last_moved_at=start,
                registered_by=SYSTEM[0],
                registered_by_name=SYSTEM[1],
            )
            db.add(batch)
            db.flush()
            loaded = Movement(
                factory_id=factory_id,
                batch_id=batch.id,
                to_station_id=stations[where].id,
                moved_at=start,
                source="REGISTERED",
                note="Loaded with the demo data",
            )
            db.add(loaded)
            db.flush()
            record(
                db,
                factory_id,
                "RECEIVE",
                stations[where].id,
                SYSTEM[0],
                SYSTEM[1],
                [Entry(batch, "IN", batch.quantity)],
                "Loaded with the demo data",
                start,
                apply=False,
            )
            db.add(
                MovementPosting(
                    movement_id=loaded.id,
                    factory_id=factory_id,
                    decision="NOT_SENT",
                    reason="Loaded with the demo data; no observation was sent to TextileFlow.",
                )
            )
    return added
