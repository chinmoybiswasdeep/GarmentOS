"""Stations and image sources for the demo. All are virtual: an upload form and a replay of stored files."""

from __future__ import annotations

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from .models import Device, Station

STATIONS = [
    ("FAB-IN-1", "Fabric inspection 1", "Goods receiving, fabric store"),
    ("FAB-IN-2", "Fabric inspection 2", "Cutting room entrance"),
]


def load(engine: Engine, factory_id: int = 1) -> int:
    added = 0
    with Session(engine) as db, db.begin():
        for code, name, location in STATIONS:
            station = db.scalar(select(Station).where(Station.factory_id == factory_id, Station.code == code))
            if station is None:
                station = Station(factory_id=factory_id, code=code, name=name, location=location)
                db.add(station)
                db.flush()
                added += 1
            for kind, label in (
                ("UPLOAD", "Image upload (a person picks a file)"),
                ("REPLAY", "Replay of stored images (simulated camera)"),
            ):
                dcode = f"{code}-{kind}"
                if db.scalar(select(Device).where(Device.code == dcode)) is None:
                    db.add(Device(station_id=station.id, code=dcode, kind=kind, label=label))
    return added
