"""three-way invoice match results and their review"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invoice_match",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("issues", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("amount_at_risk", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column("rules_version", sa.String(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("review", sa.String(length=16), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('MATCHED', 'DISCREPANCY')", name=op.f("ck_invoice_match_status")),
        sa.CheckConstraint(
            "review IS NULL OR review IN ('ACCEPTED', 'DISPUTED')", name=op.f("ck_invoice_match_review")
        ),
        sa.ForeignKeyConstraint(["factory_id"], ["factory.id"], name=op.f("fk_invoice_match_factory_id")),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoice.id"], name=op.f("fk_invoice_match_invoice_id")),
        sa.ForeignKeyConstraint(["reviewed_by"], ["app_user.id"], name=op.f("fk_invoice_match_reviewed_by")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invoice_match")),
        sa.UniqueConstraint("invoice_id", name=op.f("uq_invoice_match_invoice_id")),
    )
    op.create_index(op.f("ix_invoice_match_factory_id"), "invoice_match", ["factory_id"])
    op.create_index(op.f("ix_invoice_match_status"), "invoice_match", ["status"])


def downgrade() -> None:
    op.drop_table("invoice_match")
