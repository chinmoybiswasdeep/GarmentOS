"""`make reset` deletes the three databases; its guard must refuse anything but the local demo databases.

Only the guard is called here: no test runs the reset itself."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("dev", Path(__file__).parents[1] / "dev.py")
assert spec and spec.loader  # noqa: S101
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)

LOCAL = {
    f"{app.upper()}_DATABASE_URL": f"postgresql+psycopg://{app}:x@127.0.0.1:{dev.PG_PORT}/{app}"
    for app in dev.APPS
} | {"GARMENTOS_ADMIN_DATABASE_URL": f"postgresql://postgres:x@127.0.0.1:{dev.PG_PORT}/postgres"}
MODES = {
    "TEXTILEFLOW_MODE": "OFFLINE_DEMO",
    "VISIONQC_MODE": "OFFLINE_DEMO",
    "FACTORYTRACK_MODE": "OFFLINE_DEMO",
}


def test_the_local_demo_databases_may_be_reset(monkeypatch):
    for k, v in LOCAL.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("TEXTILEFLOW_MODE", "OFFLINE_DEMO")
    dev.demo_only()  # no exit


@pytest.mark.parametrize(
    "change",
    [
        {"FACTORYTRACK_DATABASE_URL": "postgresql+psycopg://factorytrack:x@db.example.com:5432/factorytrack"},
        {"VISIONQC_DATABASE_URL": "postgresql+psycopg://visionqc:x@127.0.0.1:5432/visionqc"},
        {"TEXTILEFLOW_DATABASE_URL": ""},
        {"TEXTILEFLOW_MODE": "FACTORY_PILOT"},
        # Audit F9: the connection that drops the databases, and the other services' modes.
        {"GARMENTOS_ADMIN_DATABASE_URL": "postgresql://postgres:x@db.example.com:5432/postgres"},
        {"VISIONQC_MODE": "FACTORY_PILOT"},
        {"FACTORYTRACK_MODE": "FACTORY_PILOT"},
    ],
)
def test_anything_else_is_refused(monkeypatch, change):
    for k, v in (LOCAL | MODES | change).items():
        monkeypatch.setenv(k, v)
    with pytest.raises(SystemExit, match="Refused"):
        dev.demo_only()


def restore_args(folder, **kw):
    import argparse

    return argparse.Namespace(
        backup=str(folder), app=kw.get("app", "all"), database=kw.get("database"), yes=True
    )


def test_a_restore_into_another_live_database_is_refused(monkeypatch, tmp_path):
    for k, v in LOCAL.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(SystemExit, match="another live database"):
        dev.restore(restore_args(tmp_path, app="visionqc", database="textileflow"))
    with pytest.raises(SystemExit, match="another live database"):
        dev.restore(restore_args(tmp_path, app="factorytrack", database="postgres"))
    with pytest.raises(SystemExit, match="needs one --app"):
        dev.restore(restore_args(tmp_path, database="textileflow_copy"))


def test_a_live_restore_in_a_pilot_is_refused_before_anything_is_touched(monkeypatch, tmp_path):
    for k, v in (LOCAL | {"TEXTILEFLOW_MODE": "FACTORY_PILOT"}).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(dev, "db_start", lambda: pytest.fail("the database was started"))
    with pytest.raises(SystemExit, match="Refused"):
        dev.restore(restore_args(tmp_path))


def test_a_restore_beside_the_live_data_is_guarded_too(monkeypatch, tmp_path):
    """Audit F9: `--database` drops that database first, so it needs the same guard as a live restore."""
    for k, v in (
        LOCAL | MODES | {"GARMENTOS_ADMIN_DATABASE_URL": "postgresql://postgres:x@db.example.com/postgres"}
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(dev, "db_start", lambda: pytest.fail("the database was started"))
    with pytest.raises(SystemExit, match="Refused"):
        dev.restore(restore_args(tmp_path, app="visionqc", database="visionqc_copy"))
