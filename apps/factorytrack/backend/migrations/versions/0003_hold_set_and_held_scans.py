"""holds kept per rejected inspection; reads of a held batch away from inspection"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "batch",
        sa.Column(
            "held_inspections",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            server_default="[]",
            nullable=False,
        ),
    )
    # A batch already on hold keeps the inspection that put it there.
    op.execute(
        "UPDATE batch SET held_inspections = jsonb_build_array(review_inspection_id) "
        "WHERE status = 'QUARANTINED' AND review_inspection_id IS NOT NULL"
    )
    op.drop_constraint("scan_outcome", "scan", type_="check")
    op.create_check_constraint(
        "scan_outcome", "scan", "outcome IN ('MOVED','SAME_PLACE','LATE','UNKNOWN_LABEL','HELD')"
    )


def downgrade() -> None:
    op.drop_constraint("scan_outcome", "scan", type_="check")
    op.create_check_constraint(
        "scan_outcome", "scan", "outcome IN ('MOVED','SAME_PLACE','LATE','UNKNOWN_LABEL')"
    )
    op.drop_column("batch", "held_inspections")
