"""Load a generated dataset into an empty database and create one demo user per role."""

from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from .models import Base, Role, User
from .security import hash_password


def load_dataset(engine: Engine, folder: Path) -> dict[str, int]:
    files = {p.stem: p for p in folder.glob("*.csv")}
    if not files:
        raise FileNotFoundError(f"no CSV files in {folder}")
    if unknown := files.keys() - Base.metadata.tables.keys():
        raise ValueError(f"files without a matching table: {sorted(unknown)}")
    counts: dict[str, int] = {}
    with engine.begin() as connection:
        if connection.execute(text("SELECT 1 FROM factory")).first():
            raise RuntimeError("the database already holds data; run the reset command first")
        cursor = connection.connection.cursor()
        for table in Base.metadata.sorted_tables:  # parents first, so foreign keys hold
            if table.name not in files:
                continue
            with files[table.name].open(encoding="utf-8") as handle:
                header = next(csv.reader([handle.readline()]))
                if not set(header) <= set(table.columns.keys()):
                    raise ValueError(
                        f"{table.name}: unknown columns {set(header) - set(table.columns.keys())}"
                    )
                # COPY skips Python-side defaults, so such a column must be in the file. A database-side
                # default (server_default) does apply to COPY.
                defaults = {
                    c.name
                    for c in table.columns
                    if c.name not in header and c.default is not None and c.server_default is None
                }
                if defaults:
                    raise ValueError(f"{table.name}: the file must include {sorted(defaults)}")
                with cursor.copy(
                    f"COPY {table.name} ({', '.join(header)}) FROM STDIN WITH (FORMAT csv)"
                ) as copy:  # type: ignore[attr-defined]
                    while chunk := handle.read(1 << 20):
                        copy.write(chunk)
            counts[table.name] = cursor.rowcount
            if "id" in header:
                connection.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{table.name}','id'), (SELECT max(id) FROM {table.name}))"
                    )
                )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("ANALYZE"))
    return counts


def create_demo_users(engine: Engine, password: str, factory_id: int = 1) -> list[str]:
    hashed = hash_password(password)
    users = [
        User(
            factory_id=factory_id,
            email=f"{role.value.lower().replace('_', '.')}@demo.example",
            role=role,
            password_hash=hashed,
            full_name=f"Demo {role.value.replace('_', ' ').title()}",
            is_active=True,
        )
        for role in Role
    ]
    with Session(engine) as session, session.begin():
        session.add_all(users)
        return [u.email for u in users]


def load_knowledge(engine: Engine, folder: Path, factory_id: int = 1) -> dict[str, str]:
    """Index the handbook files of a dataset. Safe to repeat: an unchanged version is skipped."""
    from .services.knowledge import index_markdown

    results = {}
    with Session(engine) as db, db.begin():
        for path in sorted(folder.glob("*.md")):
            results[path.stem] = index_markdown(
                db, factory_id, path.stem, path.read_text(encoding="utf-8"), path.name
            )
    return results
