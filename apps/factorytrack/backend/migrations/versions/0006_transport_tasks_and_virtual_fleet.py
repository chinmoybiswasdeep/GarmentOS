"""Transport tasks, their append-only history, and the virtual fleet (24 December 2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fleet_vehicle",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("station_id", sa.Integer(), nullable=False),
        sa.Column("battery_pct", sa.Numeric(precision=5, scale=1), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('IDLE','ON_TASK','CHARGING','OUT_OF_SERVICE')", name="fleet_vehicle_state"
        ),
        sa.CheckConstraint("battery_pct >= 0 AND battery_pct <= 100", name="fleet_vehicle_battery"),
        sa.ForeignKeyConstraint(
            ["station_id"],
            ["station.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("factory_id", "code"),
    )
    op.create_table(
        "transport_task",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("origin_id", sa.Integer(), nullable=False),
        sa.Column("dest_id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=True),
        sa.Column("dispatch", sa.String(length=10), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("created_by_name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "dispatch IS NULL OR dispatch IN ('MANUAL','NEAREST')", name="transport_task_dispatch"
        ),
        sa.CheckConstraint(
            "state = 'CANCELLED' OR (state = 'QUEUED') = (vehicle_id IS NULL)", name="transport_task_vehicle"
        ),
        sa.CheckConstraint(
            "state IN ('QUEUED','ASSIGNED','PICKUP','IN_TRANSIT','DELIVERED','COMPLETED','CANCELLED')",
            name="transport_task_state",
        ),
        sa.CheckConstraint("origin_id <> dest_id", name="transport_task_route"),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["batch.id"],
        ),
        sa.ForeignKeyConstraint(
            ["dest_id"],
            ["station.id"],
        ),
        sa.ForeignKeyConstraint(
            ["origin_id"],
            ["station.id"],
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["fleet_vehicle.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_transport_task_open", "transport_task", ["factory_id", "state", "id"], unique=False)
    op.create_table(
        "transport_task_event",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("from_state", sa.String(length=20), nullable=True),
        sa.Column("to_state", sa.String(length=20), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("user_name", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["transport_task.id"],
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["fleet_vehicle.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_transport_task_event_task_id"), "transport_task_event", ["task_id"], unique=False
    )
    op.execute(
        "CREATE TRIGGER transport_task_event_append_only BEFORE UPDATE OR DELETE ON transport_task_event "
        "FOR EACH ROW EXECUTE FUNCTION refuse_change()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER transport_task_event_append_only ON transport_task_event")
    op.drop_index(op.f("ix_transport_task_event_task_id"), table_name="transport_task_event")
    op.drop_table("transport_task_event")
    op.drop_index("ix_transport_task_open", table_name="transport_task")
    op.drop_table("transport_task")
    op.drop_table("fleet_vehicle")
