"""quarantine disposition: release, supplier return or write-off, each approved by a second person"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD = "movement_type IN ('RECEIPT', 'ISSUE', 'CONSUME', 'PRODUCE', 'SHIP', 'TRANSFER', 'ADJUST')"
NEW = "movement_type IN ('RECEIPT', 'ISSUE', 'CONSUME', 'PRODUCE', 'SHIP', 'TRANSFER', 'ADJUST', 'RETURN', 'SCRAP')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_inventory_movement_movement_type"), "inventory_movement", type_="check")
    op.create_check_constraint(op.f("ck_inventory_movement_movement_type"), "inventory_movement", NEW)
    op.create_table(
        "quarantine_disposition",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("material_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Numeric(16, 4), nullable=False),
        sa.Column("supplier_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", sa.String(length=200), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("posted", sa.Boolean(), nullable=False),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('RELEASE', 'RETURN', 'WRITE_OFF')", name=op.f("ck_quarantine_disposition_action")
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_quarantine_disposition_positive")),
        sa.CheckConstraint(
            "action <> 'RETURN' OR supplier_id IS NOT NULL",
            name=op.f("ck_quarantine_disposition_return_has_supplier"),
        ),
        sa.ForeignKeyConstraint(
            ["factory_id"], ["factory.id"], name=op.f("fk_quarantine_disposition_factory_id")
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_quarantine_disposition_material_id")
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name=op.f("fk_quarantine_disposition_supplier_id")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_quarantine_disposition_requested_by")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quarantine_disposition")),
    )
    op.create_index(op.f("ix_quarantine_disposition_factory_id"), "quarantine_disposition", ["factory_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_quarantine_disposition_factory_id"), table_name="quarantine_disposition")
    op.drop_table("quarantine_disposition")
    op.drop_constraint(op.f("ck_inventory_movement_movement_type"), "inventory_movement", type_="check")
    op.create_check_constraint(op.f("ck_inventory_movement_movement_type"), "inventory_movement", OLD)
