"""Material genealogy: lineage events and entries, TextileFlow's answers, closed batch states, and the GONE
scan outcome for the label of a batch that no longer exists (24 Dec 2026).

Written by hand: autogenerate does not see changed check constraints. Every batch that already exists gets
a RECEIVE event for its quantity, so the conservation check holds from the start.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD_STATUS = "status IN ('AVAILABLE','QUARANTINED','CONSUMED','SHIPPED')"
NEW_STATUS = "status IN ('AVAILABLE','QUARANTINED','CONSUMED','SHIPPED','SPLIT','MERGED')"
OLD_QUANTITY = "quantity > 0"
NEW_QUANTITY = "quantity > 0 OR (quantity = 0 AND status IN ('CONSUMED','SHIPPED','SPLIT','MERGED'))"
OLD_SOURCE = "source IN ('REGISTERED','SCAN','MANUAL')"
OLD_OUTCOME = "outcome IN ('MOVED','SAME_PLACE','LATE','UNKNOWN_LABEL','HELD')"
NEW_OUTCOME = "outcome IN ('MOVED','SAME_PLACE','LATE','UNKNOWN_LABEL','HELD','GONE')"
NEW_SOURCE = "source IN ('REGISTERED','SCAN','MANUAL','LINEAGE')"


def upgrade() -> None:
    op.drop_constraint("batch_status", "batch", type_="check")
    op.create_check_constraint("batch_status", "batch", NEW_STATUS)
    op.drop_constraint("batch_quantity_positive", "batch", type_="check")
    op.create_check_constraint("batch_quantity_positive", "batch", NEW_QUANTITY)
    op.drop_constraint("movement_source", "movement", type_="check")
    op.create_check_constraint("movement_source", "movement", NEW_SOURCE)
    op.drop_constraint("scan_outcome", "scan", type_="check")
    op.create_check_constraint("scan_outcome", "scan", NEW_OUTCOME)
    op.create_table(
        "lineage_event",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("op", sa.String(length=10), nullable=False),
        sa.Column("station_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("user_name", sa.String(length=120), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "op IN ('RECEIVE','SPLIT','MERGE','CONSUME','PRODUCE','REWORK','SHIP')", name="lineage_event_op"
        ),
        sa.ForeignKeyConstraint(["station_id"], ["station.id"], name="lineage_event_station_id_fkey"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lineage_event_factory", "lineage_event", ["factory_id", "id"])
    op.create_table(
        "lineage_entry",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(length=3), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("uom", sa.String(length=10), nullable=False),
        sa.CheckConstraint("direction IN ('IN','OUT')", name="lineage_entry_direction"),
        sa.CheckConstraint("quantity > 0", name="lineage_entry_quantity"),
        sa.ForeignKeyConstraint(["batch_id"], ["batch.id"], name="lineage_entry_batch_id_fkey"),
        sa.ForeignKeyConstraint(["event_id"], ["lineage_event.id"], name="lineage_entry_event_id_fkey"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lineage_entry_event_id", "lineage_entry", ["event_id"])
    op.create_index("ix_lineage_entry_batch_id", "lineage_entry", ["batch_id"])
    op.create_table(
        "lineage_posting",
        sa.Column("lineage_id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("ledger_ref", sa.String(length=60), nullable=True),
        sa.Column("event_id", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('POSTED','NO_EFFECT','REJECTED')", name="lineage_posting_decision"),
        sa.ForeignKeyConstraint(["lineage_id"], ["lineage_event.id"], name="lineage_posting_lineage_id_fkey"),
        sa.PrimaryKeyConstraint("lineage_id"),
    )
    for table in ("lineage_event", "lineage_entry", "lineage_posting"):
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION refuse_change()"
        )
    # Existing batches: one RECEIVE each, for the quantity they hold, when they were registered.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, factory_id, station_id, quantity, uom, registered_by, registered_by_name, created_at "
            "FROM batch WHERE quantity > 0 ORDER BY id"
        )
    ).all()
    for b in rows:
        event = bind.execute(
            sa.text(
                "INSERT INTO lineage_event (factory_id, op, station_id, user_id, user_name, note, at) "
                "VALUES (:f, 'RECEIVE', :s, :u, :n, 'Recorded when genealogy began (migration 0007)', :at) "
                "RETURNING id"
            ),
            {
                "f": b.factory_id,
                "s": b.station_id,
                "u": b.registered_by,
                "n": b.registered_by_name,
                "at": b.created_at,
            },
        ).scalar_one()
        bind.execute(
            sa.text(
                "INSERT INTO lineage_entry (event_id, factory_id, batch_id, direction, quantity, uom) "
                "VALUES (:e, :f, :b, 'IN', :q, :uom)"
            ),
            {"e": event, "f": b.factory_id, "b": b.id, "q": b.quantity, "uom": b.uom},
        )


def downgrade() -> None:
    for table in ("lineage_posting", "lineage_entry", "lineage_event"):
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
    op.drop_table("lineage_posting")
    op.drop_index("ix_lineage_entry_batch_id", table_name="lineage_entry")
    op.drop_index("ix_lineage_entry_event_id", table_name="lineage_entry")
    op.drop_table("lineage_entry")
    op.drop_index("ix_lineage_event_factory", table_name="lineage_event")
    op.drop_table("lineage_event")
    op.drop_constraint("scan_outcome", "scan", type_="check")
    op.create_check_constraint("scan_outcome", "scan", OLD_OUTCOME)
    op.drop_constraint("movement_source", "movement", type_="check")
    op.create_check_constraint("movement_source", "movement", OLD_SOURCE)
    op.drop_constraint("batch_quantity_positive", "batch", type_="check")
    op.create_check_constraint("batch_quantity_positive", "batch", OLD_QUANTITY)
    op.drop_constraint("batch_status", "batch", type_="check")
    op.create_check_constraint("batch_status", "batch", OLD_STATUS)
