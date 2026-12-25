"""Which earlier hold already put a floor batch's material in quarantine (25 December 2026).

A part split from a held roll, or merged only from held parts, inherits it, so a hold on the part does not
move the same material to quarantine a second time (audit F1).
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("floor_batch", sa.Column("quarantined_by", sa.String(length=80), nullable=True))


def downgrade() -> None:
    op.drop_column("floor_batch", "quarantined_by")
