"""Inbox rows keep the event's correlation id and count repeated deliveries (24 December 2026).

The correlation id lets one business action be followed across the applications; the repeat count shows that
a duplicate delivery arrived and changed nothing. Rows from before this migration have no correlation id.
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("inbox_event", sa.Column("correlation_id", sa.String(length=64), nullable=True))
    op.add_column("inbox_event", sa.Column("repeats", sa.Integer(), server_default="0", nullable=False))
    op.create_index("ix_inbox_event_correlation_id", "inbox_event", ["correlation_id"])


def downgrade() -> None:
    op.drop_index("ix_inbox_event_correlation_id", table_name="inbox_event")
    op.drop_column("inbox_event", "repeats")
    op.drop_column("inbox_event", "correlation_id")
