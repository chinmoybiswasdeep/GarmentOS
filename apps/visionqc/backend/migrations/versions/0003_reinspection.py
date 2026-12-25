"""Reinspection: a new image linked to an earlier inspection, and the REINSPECT disposition (24 December 2026)."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

OLD = "disposition IS NULL OR disposition IN ('ACCEPT','REJECT','REPAIR_RECOMMENDED','RECAPTURE')"
NEW = "disposition IS NULL OR disposition IN ('ACCEPT','REJECT','REPAIR_RECOMMENDED','RECAPTURE','REINSPECT')"


def upgrade() -> None:
    op.add_column("inspection", sa.Column("reinspection_of", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_inspection_reinspection_of"), "inspection", ["reinspection_of"], unique=False)
    op.create_foreign_key(
        "inspection_reinspection_of_fkey", "inspection", "inspection", ["reinspection_of"], ["id"]
    )
    op.drop_constraint("inspection_disposition", "inspection", type_="check")
    op.create_check_constraint("inspection_disposition", "inspection", NEW)


def downgrade() -> None:
    op.drop_constraint("inspection_disposition", "inspection", type_="check")
    op.create_check_constraint("inspection_disposition", "inspection", OLD)
    op.drop_constraint("inspection_reinspection_of_fkey", "inspection", type_="foreignkey")
    op.drop_index(op.f("ix_inspection_reinspection_of"), table_name="inspection")
    op.drop_column("inspection", "reinspection_of")
