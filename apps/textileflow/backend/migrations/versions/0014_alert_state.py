"""Acknowledgements and resolutions of Control Tower alerts, append-only (24 December 2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_state",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("alert_key", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('ACKNOWLEDGED','RESOLVED')", name=op.f("ck_alert_state_state")),
        sa.ForeignKeyConstraint(["factory_id"], ["factory.id"], name=op.f("fk_alert_state_factory_id")),
        sa.ForeignKeyConstraint(["user_id"], ["app_user.id"], name=op.f("fk_alert_state_user_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_state")),
    )
    op.create_index(op.f("ix_alert_state_factory_id"), "alert_state", ["factory_id"])
    op.create_index("ix_alert_state_key", "alert_state", ["factory_id", "alert_key"])
    op.execute(
        "CREATE TRIGGER alert_state_append_only BEFORE UPDATE OR DELETE ON alert_state "
        "FOR EACH ROW EXECUTE FUNCTION refuse_change()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER alert_state_append_only ON alert_state")
    op.drop_index("ix_alert_state_key", table_name="alert_state")
    op.drop_index(op.f("ix_alert_state_factory_id"), table_name="alert_state")
    op.drop_table("alert_state")
