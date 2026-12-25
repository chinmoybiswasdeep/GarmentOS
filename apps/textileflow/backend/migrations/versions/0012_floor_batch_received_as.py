"""floor batches remember which received batch they came from, for holds on split parts; floor observations
keep the FactoryTrack lineage event they answer, for the reconciliation report (24 Dec 2026)"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("floor_batch", sa.Column("received_as", sa.String(length=40), nullable=True))
    op.add_column("floor_observation", sa.Column("lineage_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("floor_observation", "lineage_id")
    op.drop_column("floor_batch", "received_as")
