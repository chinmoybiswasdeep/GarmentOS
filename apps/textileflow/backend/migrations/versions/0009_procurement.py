"""procurement: requisitions with their ranking, receipts that wait for inspection"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

OLD = "qty_received = qty_accepted + qty_rejected"
NEW = (
    "(inspection_status = 'DONE' AND qty_received = qty_accepted + qty_rejected) OR "
    "(inspection_status = 'PENDING' AND qty_accepted = 0 AND qty_rejected = 0)"
)


def upgrade() -> None:
    op.create_table(
        "purchase_requisition",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_id", sa.Integer(), nullable=False),
        sa.Column("req_no", sa.String(length=20), nullable=False),
        sa.Column("material_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Numeric(16, 4), nullable=False),
        sa.Column("needed_by", sa.Date(), nullable=False),
        sa.Column("supplier_id", sa.Integer(), nullable=False),
        sa.Column("quotation_id", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(16, 4), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("weights", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("ranking", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_purchase_requisition_quantity")),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CHANGES_REQUESTED')",
            name=op.f("ck_purchase_requisition_status"),
        ),
        sa.ForeignKeyConstraint(
            ["factory_id"], ["factory.id"], name=op.f("fk_purchase_requisition_factory_id")
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_purchase_requisition_material_id")
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"], name=op.f("fk_purchase_requisition_supplier_id")
        ),
        sa.ForeignKeyConstraint(
            ["quotation_id"], ["supplier_quotation.id"], name=op.f("fk_purchase_requisition_quotation_id")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["app_user.id"], name=op.f("fk_purchase_requisition_requested_by")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_requisition")),
        sa.UniqueConstraint("factory_id", "req_no", name=op.f("uq_purchase_requisition_factory_id_req_no")),
    )
    op.create_index(op.f("ix_purchase_requisition_factory_id"), "purchase_requisition", ["factory_id"])
    op.create_index(op.f("ix_purchase_requisition_material_id"), "purchase_requisition", ["material_id"])
    op.add_column("supplier_po", sa.Column("requisition_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_supplier_po_requisition_id"),
        "supplier_po",
        "purchase_requisition",
        ["requisition_id"],
        ["id"],
    )
    op.add_column(
        "goods_receipt",
        sa.Column("inspection_status", sa.String(length=8), server_default="DONE", nullable=False),
    )
    op.add_column("goods_receipt", sa.Column("received_by", sa.Integer(), nullable=True))
    op.add_column("goods_receipt", sa.Column("inspected_by", sa.Integer(), nullable=True))
    op.add_column("goods_receipt", sa.Column("inspected_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("goods_receipt", sa.Column("inspection_note", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f("fk_goods_receipt_received_by"), "goods_receipt", "app_user", ["received_by"], ["id"]
    )
    op.create_foreign_key(
        op.f("fk_goods_receipt_inspected_by"), "goods_receipt", "app_user", ["inspected_by"], ["id"]
    )
    op.drop_constraint(op.f("ck_goods_receipt_quantities"), "goods_receipt", type_="check")
    op.create_check_constraint(op.f("ck_goods_receipt_quantities"), "goods_receipt", NEW)
    op.create_check_constraint(
        op.f("ck_goods_receipt_inspection_status"),
        "goods_receipt",
        "inspection_status IN ('PENDING', 'DONE')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_goods_receipt_inspection_status"), "goods_receipt", type_="check")
    op.drop_constraint(op.f("ck_goods_receipt_quantities"), "goods_receipt", type_="check")
    op.execute("DELETE FROM goods_receipt WHERE inspection_status = 'PENDING'")
    op.create_check_constraint(op.f("ck_goods_receipt_quantities"), "goods_receipt", OLD)
    op.drop_constraint(op.f("fk_goods_receipt_inspected_by"), "goods_receipt", type_="foreignkey")
    op.drop_constraint(op.f("fk_goods_receipt_received_by"), "goods_receipt", type_="foreignkey")
    for column in ("inspection_note", "inspected_at", "inspected_by", "received_by", "inspection_status"):
        op.drop_column("goods_receipt", column)
    op.drop_constraint(op.f("fk_supplier_po_requisition_id"), "supplier_po", type_="foreignkey")
    op.drop_column("supplier_po", "requisition_id")
    op.drop_index(op.f("ix_purchase_requisition_material_id"), table_name="purchase_requisition")
    op.drop_index(op.f("ix_purchase_requisition_factory_id"), table_name="purchase_requisition")
    op.drop_table("purchase_requisition")
