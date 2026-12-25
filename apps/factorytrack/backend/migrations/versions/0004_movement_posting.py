"""TextileFlow's posting decision on each movement, in an append-only table of its own"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "movement_posting",
        sa.Column("movement_id", sa.BigInteger(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("ledger_ref", sa.String(length=60), nullable=True),
        sa.Column("event_id", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('POSTED','NO_EFFECT','REJECTED','NOT_SENT')", name="movement_posting_decision"
        ),
        sa.ForeignKeyConstraint(["movement_id"], ["movement.id"]),
        sa.PrimaryKeyConstraint("movement_id"),
    )
    # Movements observed before decisions existed: their events carried no id for TextileFlow to answer.
    op.execute(
        "INSERT INTO movement_posting (movement_id, factory_id, decision, reason, decided_at) "
        "SELECT id, factory_id, 'NOT_SENT', 'Observed before TextileFlow decided postings (24 December 2026).', "
        "now() FROM movement"
    )
    op.execute(
        "CREATE TRIGGER movement_posting_append_only BEFORE UPDATE OR DELETE ON movement_posting "
        "FOR EACH ROW EXECUTE FUNCTION refuse_change()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER movement_posting_append_only ON movement_posting")
    op.drop_table("movement_posting")
