"""Messages on the MQTT device topics that changed nothing, with the reason (24 December 2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "device_message_refused",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=True),
        sa.Column("topic", sa.String(length=200), nullable=False),
        sa.Column("device_code", sa.String(length=40), nullable=True),
        sa.Column("reason", sa.String(length=40), nullable=False),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_device_message_refused_factory_id"), "device_message_refused", ["factory_id"], unique=False
    )
    op.create_index(
        op.f("ix_device_message_refused_received_at"), "device_message_refused", ["received_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_device_message_refused_received_at"), table_name="device_message_refused")
    op.drop_index(op.f("ix_device_message_refused_factory_id"), table_name="device_message_refused")
    op.drop_table("device_message_refused")
