"""floor batch: when the hold last changed, and why it was released"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("floor_batch", sa.Column("hold_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("floor_batch", sa.Column("hold_reason", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("floor_batch", "hold_reason")
    op.drop_column("floor_batch", "hold_changed_at")
