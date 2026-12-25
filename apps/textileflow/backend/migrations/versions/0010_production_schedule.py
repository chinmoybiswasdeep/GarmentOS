"""production schedule: line capabilities and proposed plans with their approval state"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "production_line", sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_table(
        "production_schedule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("schedule_no", sa.String(length=20), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_by", sa.Integer(), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'RELEASED', 'STALE')",
            name=op.f("ck_production_schedule_status"),
        ),
        sa.CheckConstraint("method IN ('CP_SAT', 'FIFO', 'EDD')", name=op.f("ck_production_schedule_method")),
        sa.ForeignKeyConstraint(
            ["factory_id"], ["factory.id"], name=op.f("fk_production_schedule_factory_id")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["app_user.id"], name=op.f("fk_production_schedule_created_by")
        ),
        sa.ForeignKeyConstraint(
            ["released_by"], ["app_user.id"], name=op.f("fk_production_schedule_released_by")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_production_schedule")),
        sa.UniqueConstraint(
            "factory_id", "schedule_no", name=op.f("uq_production_schedule_factory_id_schedule_no")
        ),
    )
    op.create_index(op.f("ix_production_schedule_factory_id"), "production_schedule", ["factory_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_production_schedule_factory_id"), table_name="production_schedule")
    op.drop_table("production_schedule")
    op.drop_column("production_line", "capabilities")
