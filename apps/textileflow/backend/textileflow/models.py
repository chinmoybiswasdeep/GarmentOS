"""TextileFlow's own tables. Other applications reach this data only through the API or events."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

Money = Numeric(16, 4)
Qty = Numeric(16, 4)


class Role(StrEnum):
    OWNER = "FACTORY_OWNER"
    ADMIN = "ADMINISTRATOR"
    MERCHANDISER = "MERCHANDISER"
    PROCUREMENT = "PROCUREMENT_OFFICER"
    PRODUCTION = "PRODUCTION_MANAGER"
    FINANCE = "FINANCE_OFFICER"
    QUALITY = "QUALITY_INSPECTOR"
    WAREHOUSE = "WAREHOUSE_OPERATOR"
    LOGISTICS = "LOGISTICS_OPERATOR"
    AUDITOR = "READ_ONLY_AUDITOR"


class OrderStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATION_REQUIRED = "VALIDATION_REQUIRED"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    APPROVED = "APPROVED"
    MATERIAL_PENDING = "MATERIAL_PENDING"
    PRODUCTION_READY = "PRODUCTION_READY"
    IN_PRODUCTION = "IN_PRODUCTION"
    QUALITY_CONTROL = "QUALITY_CONTROL"
    PACKAGING = "PACKAGING"
    READY_TO_SHIP = "READY_TO_SHIP"
    SHIPPED = "SHIPPED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class Location(StrEnum):
    RAW = "RAW"
    WIP = "WIP"
    FINISHED = "FINISHED"
    QUARANTINE = "QUARANTINE"


class MovementType(StrEnum):
    RECEIPT = "RECEIPT"
    ISSUE = "ISSUE"  # paired: RAW out, WIP in
    CONSUME = "CONSUME"
    PRODUCE = "PRODUCE"
    SHIP = "SHIP"
    TRANSFER = "TRANSFER"  # paired: one location out, another in
    ADJUST = "ADJUST"
    RETURN = "RETURN"  # out of quarantine, back to the supplier
    SCRAP = "SCRAP"  # out of quarantine, written off


class Disposition(StrEnum):
    """What may happen to quarantined material, each only after a second person approves."""

    RELEASE = "RELEASE"  # back to the raw store, usable again
    RETURN = "RETURN"  # sent back to the supplier
    WRITE_OFF = "WRITE_OFF"  # destroyed or unusable


class DocStatus(StrEnum):
    NEEDS_REVIEW = "NEEDS_REVIEW"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    COMMITTED = "COMMITTED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    STORED = "STORED"  # recognised, but no extraction schema exists for this type yet


class FieldStatus(StrEnum):
    VALID = "VALID"
    UNCERTAIN = "UNCERTAIN"
    MISSING = "MISSING"
    INVALID = "INVALID"


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    STALE = "STALE"


def _in(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(str(v)) for v in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
        str: String(255),
    }


class Factory(Base):
    __tablename__ = "factory"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    # The demo dataset ends on a fixed day. When set, metrics use it instead of the wall clock.
    business_date: Mapped[date | None]
    labour_cost_per_minute_usd: Mapped[Decimal] = mapped_column(Money)
    overhead_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    # IANA zone used to display times. Storage is always UTC.
    timezone: Mapped[str] = mapped_column(server_default="Asia/Dhaka")


class Scoped:
    """Every business row belongs to one factory, and every query filters on it."""

    factory_id: Mapped[int] = mapped_column(ForeignKey("factory.id"), index=True)


class User(Scoped, Base):
    __tablename__ = "app_user"
    __table_args__ = (CheckConstraint(_in("role", Role), name="role"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)
    full_name: Mapped[str]
    role: Mapped[str]
    password_hash: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)


class AuditLog(Scoped, Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[str]
    detail: Mapped[dict[str, Any]]
    correlation_id: Mapped[str]
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class FxRate(Base):
    __tablename__ = "fx_rate"
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    usd_per_unit: Mapped[Decimal] = mapped_column(Numeric(16, 8))
    source: Mapped[str]


class Buyer(Scoped, Base):
    __tablename__ = "buyer"
    __table_args__ = (UniqueConstraint("factory_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    name: Mapped[str]
    country: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    payment_terms_days: Mapped[int]
    contact_email: Mapped[str | None]


class Supplier(Scoped, Base):
    __tablename__ = "supplier"
    __table_args__ = (UniqueConstraint("factory_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    name: Mapped[str]
    country: Mapped[str]
    category: Mapped[str]


class Material(Scoped, Base):
    __tablename__ = "material"
    __table_args__ = (UniqueConstraint("factory_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    name: Mapped[str]
    category: Mapped[str]
    uom: Mapped[str] = mapped_column(String(8))
    standard_cost_usd: Mapped[Decimal] = mapped_column(Money)
    safety_stock: Mapped[Decimal] = mapped_column(Qty)


class SupplierQuotation(Scoped, Base):
    __tablename__ = "supplier_quotation"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("supplier.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    lead_time_days: Mapped[int]
    min_order_qty: Mapped[Decimal] = mapped_column(Qty)
    valid_until: Mapped[date]


class Product(Scoped, Base):
    __tablename__ = "product"
    __table_args__ = (UniqueConstraint("factory_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    name: Mapped[str]
    category: Mapped[str]
    standard_minutes: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    list_price_usd: Mapped[Decimal] = mapped_column(Money)
    specification: Mapped[dict[str, Any]]
    skus: Mapped[list[Sku]] = relationship(back_populates="product", order_by="Sku.id")
    bom: Mapped[list[BomItem]] = relationship(order_by="BomItem.id")


class Sku(Scoped, Base):
    __tablename__ = "sku"
    __table_args__ = (UniqueConstraint("factory_id", "code"), UniqueConstraint("product_id", "color", "size"))
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    code: Mapped[str]
    color: Mapped[str]
    size: Mapped[str] = mapped_column(String(8))
    product: Mapped[Product] = relationship(back_populates="skus")


class BomItem(Base):
    __tablename__ = "bom_item"
    __table_args__ = (
        UniqueConstraint("product_id", "material_id"),
        CheckConstraint("qty_per_unit > 0", name="qty"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id"))
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    qty_per_unit: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    wastage_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))
    material: Mapped[Material] = relationship()


class SalesOrder(Scoped, Base):
    """A buyer's purchase order. ``version`` rises on every change, and approvals are tied to it."""

    __tablename__ = "sales_order"
    __table_args__ = (
        UniqueConstraint("factory_id", "order_no"),
        UniqueConstraint("buyer_id", "buyer_po_ref"),
        CheckConstraint(_in("status", OrderStatus), name="status"),
        CheckConstraint("delivery_date >= order_date", name="dates"),
        Index("ix_sales_order_status_delivery", "factory_id", "status", "delivery_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str]
    buyer_id: Mapped[int] = mapped_column(ForeignKey("buyer.id"), index=True)
    buyer_po_ref: Mapped[str]
    status: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    order_date: Mapped[date]
    delivery_date: Mapped[date]
    shipped_date: Mapped[date | None]
    version: Mapped[int] = mapped_column(default=1)
    source_document_id: Mapped[int | None] = mapped_column(ForeignKey("document.id"))
    buyer: Mapped[Buyer] = relationship()
    lines: Mapped[list[SalesOrderLine]] = relationship(
        order_by="SalesOrderLine.line_no", cascade="all, delete-orphan"
    )


class SalesOrderLine(Base):
    __tablename__ = "sales_order_line"
    __table_args__ = (
        UniqueConstraint("order_id", "line_no"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("unit_price >= 0", name="unit_price"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"))
    line_no: Mapped[int]
    sku_id: Mapped[int] = mapped_column(ForeignKey("sku.id"), index=True)
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Money)
    delivery_date: Mapped[date]
    sku: Mapped[Sku] = relationship()


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"), index=True)
    from_status: Mapped[str | None]
    to_status: Mapped[str]
    user_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    reason: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime]


class OrderAmendment(Base):
    __tablename__ = "order_amendment"
    __table_args__ = (UniqueConstraint("order_id", "to_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"))
    to_version: Mapped[int]
    changes: Mapped[list[Any]]
    reason: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class SupplierPO(Scoped, Base):
    __tablename__ = "supplier_po"
    __table_args__ = (UniqueConstraint("factory_id", "po_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    po_no: Mapped[str]
    supplier_id: Mapped[int] = mapped_column(ForeignKey("supplier.id"), index=True)
    status: Mapped[str]
    currency: Mapped[str] = mapped_column(String(3))
    order_date: Mapped[date]
    expected_date: Mapped[date]
    # Set when the order came from an approved requisition. GarmentOS never sends it; a person does.
    requisition_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_requisition.id"))


class SupplierPOLine(Base):
    __tablename__ = "supplier_po_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_po_id: Mapped[int] = mapped_column(ForeignKey("supplier_po.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)


class GoodsReceipt(Scoped, Base):
    """Material received against a supplier order line. It waits in quarantine until inspected."""

    __tablename__ = "goods_receipt"
    __table_args__ = (
        UniqueConstraint("factory_id", "grn_no"),
        CheckConstraint(
            "(inspection_status = 'DONE' AND qty_received = qty_accepted + qty_rejected) OR "
            "(inspection_status = 'PENDING' AND qty_accepted = 0 AND qty_rejected = 0)",
            name="quantities",
        ),
        CheckConstraint("inspection_status IN ('PENDING', 'DONE')", name="inspection_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    grn_no: Mapped[str]
    supplier_po_line_id: Mapped[int] = mapped_column(ForeignKey("supplier_po_line.id"), index=True)
    batch_no: Mapped[str]
    received_date: Mapped[date]
    qty_received: Mapped[Decimal] = mapped_column(Qty)
    qty_accepted: Mapped[Decimal] = mapped_column(Qty)
    qty_rejected: Mapped[Decimal] = mapped_column(Qty)
    inspection_status: Mapped[str] = mapped_column(String(8), default="DONE", server_default="DONE")
    received_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    inspected_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    inspected_at: Mapped[datetime | None]
    inspection_note: Mapped[str | None] = mapped_column(Text)


class PurchaseRequisition(Scoped, Base):
    """A proposal to buy material from one supplier, with the ranking it was chosen from.

    Approval creates an internal supplier order. Nothing is sent to the supplier by GarmentOS."""

    __tablename__ = "purchase_requisition"
    __table_args__ = (
        UniqueConstraint("factory_id", "req_no"),
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED', 'CHANGES_REQUESTED')", name="status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    req_no: Mapped[str] = mapped_column(String(20))
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(Qty)
    needed_by: Mapped[date]
    supplier_id: Mapped[int] = mapped_column(ForeignKey("supplier.id"))
    quotation_id: Mapped[int] = mapped_column(ForeignKey("supplier_quotation.id"))
    unit_price: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    weights: Mapped[dict[str, Any]]
    ranking: Mapped[list[Any]]  # the ranked options as the requester saw them
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    version: Mapped[int] = mapped_column(default=1)
    requested_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime]
    correlation_id: Mapped[str] = mapped_column(String(64))


class Invoice(Scoped, Base):
    """``invoice_no`` is deliberately not unique: a repeated supplier invoice has to be stored to be flagged."""

    __tablename__ = "invoice"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'SALES' AND order_id IS NOT NULL AND supplier_po_id IS NULL) OR "
            "(kind = 'SUPPLIER' AND supplier_po_id IS NOT NULL AND order_id IS NULL)",
            name="party",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_no: Mapped[str] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(8))
    order_id: Mapped[int | None] = mapped_column(ForeignKey("sales_order.id"), index=True)
    supplier_po_id: Mapped[int | None] = mapped_column(ForeignKey("supplier_po.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3))
    issue_date: Mapped[date]
    due_date: Mapped[date]
    total: Mapped[Decimal] = mapped_column(Money)


class InvoiceMatch(Scoped, Base):
    """The latest three-way match of a supplier invoice, and a finance reviewer's decision on it."""

    __tablename__ = "invoice_match"
    __table_args__ = (
        CheckConstraint("status IN ('MATCHED', 'DISCREPANCY')", name="status"),
        CheckConstraint("review IS NULL OR review IN ('ACCEPTED', 'DISPUTED')", name="review"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"), unique=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    issues: Mapped[dict[str, Any]]  # {"items": [issue, ...]}
    amount_at_risk: Mapped[Decimal] = mapped_column(Money)
    rules_version: Mapped[str]
    checked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    review: Mapped[str | None] = mapped_column(String(16))
    review_comment: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    reviewed_at: Mapped[datetime | None]


class InvoiceLine(Base):
    __tablename__ = "invoice_line"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id"), index=True)
    description: Mapped[str]
    material_id: Mapped[int | None] = mapped_column(ForeignKey("material.id"))
    sku_id: Mapped[int | None] = mapped_column(ForeignKey("sku.id"))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    amount: Mapped[Decimal] = mapped_column(Money)


class OperationalExpense(Scoped, Base):
    __tablename__ = "operational_expense"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[date]
    category: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))


class ProductionLine(Scoped, Base):
    __tablename__ = "production_line"
    __table_args__ = (UniqueConstraint("factory_id", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    name: Mapped[str]
    operators: Mapped[int]
    hours_per_day: Mapped[int]
    # Product categories the line can sew; empty means every category.
    capabilities: Mapped[list[Any] | None]


class ProductionSchedule(Scoped, Base):
    """A proposed production plan: the inputs it was built from, three methods' results, and its state.

    Approval binds to `version`; release refuses if any order changed after the plan was made."""

    __tablename__ = "production_schedule"
    __table_args__ = (
        UniqueConstraint("factory_id", "schedule_no"),
        CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED', 'RELEASED', 'STALE')", name="status"),
        CheckConstraint("method IN ('CP_SAT', 'FIFO', 'EDD')", name="method"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_no: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(8))  # the plan proposed for release
    status: Mapped[str] = mapped_column(String(10), default="PENDING")
    starts_on: Mapped[date]
    params: Mapped[dict[str, Any]]
    inputs: Mapped[dict[str, Any]]  # orders with their versions, lines, downtime, release times
    results: Mapped[dict[str, Any]]  # per method: status, metrics, violations, runtime, assignments
    version: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime]
    released_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    released_at: Mapped[datetime | None]


class ProductionRecord(Scoped, Base):
    """One hour of one sewing line."""

    __tablename__ = "production_record"
    __table_args__ = (UniqueConstraint("line_id", "work_date", "hour_slot"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("production_line.id"))
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"), index=True)
    work_date: Mapped[date] = mapped_column(index=True)
    hour_slot: Mapped[int]
    qty_good: Mapped[int]
    qty_defect: Mapped[int]
    labour_minutes: Mapped[int]
    downtime_minutes: Mapped[int]


class InventoryMovement(Scoped, Base):
    """Append-only ledger. A database trigger refuses UPDATE and DELETE; balances are always sums."""

    __tablename__ = "inventory_movement"
    __table_args__ = (
        CheckConstraint("(material_id IS NULL) <> (sku_id IS NULL)", name="one_item"),
        CheckConstraint("quantity <> 0", name="non_zero"),
        CheckConstraint(_in("location", Location), name="location"),
        CheckConstraint(_in("movement_type", MovementType), name="movement_type"),
        Index("ix_inventory_movement_material", "factory_id", "material_id", "location"),
        Index("ix_inventory_movement_sku", "factory_id", "sku_id", "location"),
        Index("ix_inventory_movement_ref", "ref_type", "ref_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("material.id"))
    sku_id: Mapped[int | None] = mapped_column(ForeignKey("sku.id"))
    location: Mapped[str] = mapped_column(String(16))
    movement_type: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    uom: Mapped[str] = mapped_column(String(8))
    unit_cost_usd: Mapped[Decimal] = mapped_column(Money)
    batch_no: Mapped[str | None]
    ref_type: Mapped[str]
    ref_id: Mapped[int | None]
    reason: Mapped[str | None] = mapped_column(Text)
    source_system: Mapped[str]
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    occurred_at: Mapped[datetime]


class MaterialReservation(Scoped, Base):
    __tablename__ = "material_reservation"
    __table_args__ = (
        UniqueConstraint("order_id", "material_id"),
        CheckConstraint("quantity > 0", name="quantity"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_order.id"))
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(Qty)


class StockCount(Scoped, Base):
    """A physical count. The difference is computed against the ledger as it stood at ``counted_at``."""

    __tablename__ = "stock_count"
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"), index=True)
    location: Mapped[str] = mapped_column(String(16))
    counted_qty: Mapped[Decimal] = mapped_column(Qty)
    counted_at: Mapped[datetime]
    counted_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))


class StockAdjustment(Scoped, Base):
    """A proposed correction. It reaches the ledger only when its approval is granted."""

    __tablename__ = "stock_adjustment"
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"))
    location: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    reason: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)
    posted: Mapped[bool] = mapped_column(default=False)
    requested_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))


class QuarantineDisposition(Scoped, Base):
    """A request to take material out of quarantine. It reaches the ledger only when approved."""

    __tablename__ = "quarantine_disposition"
    __table_args__ = (
        CheckConstraint(_in("action", Disposition), name="action"),
        CheckConstraint("quantity > 0", name="positive"),
        CheckConstraint("action <> 'RETURN' OR supplier_id IS NOT NULL", name="return_has_supplier"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("material.id"))
    action: Mapped[str] = mapped_column(String(16))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("supplier.id"))
    reason: Mapped[str] = mapped_column(Text)
    # Which evidence led here, e.g. "inspection:46" or "batch:RB-1". Free text; shown to the reviewer.
    evidence: Mapped[str | None] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(default=1)
    posted: Mapped[bool] = mapped_column(default=False)
    requested_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    requested_at: Mapped[datetime]


class Document(Scoped, Base):
    __tablename__ = "document"
    __table_args__ = (
        UniqueConstraint("factory_id", "sha256"),
        CheckConstraint(_in("status", DocStatus), name="status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str]
    media_type: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    doc_type: Mapped[str]
    status: Mapped[str]
    extraction_method: Mapped[str]
    text_content: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    uploaded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    fields: Mapped[list[ExtractedField]] = relationship(
        order_by="ExtractedField.id", back_populates="document"
    )


class ExtractedField(Base):
    """``extracted_value`` is what the parser read and is never changed; ``value`` is the working value."""

    __tablename__ = "extracted_field"
    __table_args__ = (
        UniqueConstraint("document_id", "path"),
        CheckConstraint(_in("status", FieldStatus), name="status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("document.id"))
    path: Mapped[str]
    extracted_value: Mapped[str | None] = mapped_column(Text)
    value: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None]
    source: Mapped[str | None] = mapped_column(Text)
    read_note: Mapped[str | None] = mapped_column(
        Text
    )  # a doubt from reading, valid until the value is corrected
    status: Mapped[str]
    message: Mapped[str | None] = mapped_column(Text)
    confirmed: Mapped[bool] = mapped_column(default=False)  # a person checked an UNCERTAIN value
    document: Mapped[Document] = relationship(back_populates="fields")
    corrections: Mapped[list[FieldCorrection]] = relationship(order_by="FieldCorrection.id")


class FieldCorrection(Base):
    __tablename__ = "field_correction"
    id: Mapped[int] = mapped_column(primary_key=True)
    field_id: Mapped[int] = mapped_column(ForeignKey("extracted_field.id"), index=True)
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class ApprovalRequest(Scoped, Base):
    """An approval covers exactly one version of one record."""

    __tablename__ = "approval_request"
    __table_args__ = (
        CheckConstraint(_in("status", ApprovalStatus), name="status"),
        Index(
            "uq_approval_request_open",
            "entity_type",
            "entity_id",
            unique=True,
            postgresql_where="status = 'PENDING'",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    entity_type: Mapped[str]
    entity_id: Mapped[int]
    entity_version: Mapped[int]
    title: Mapped[str]
    status: Mapped[str]
    requested_by: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    events: Mapped[list[ApprovalEvent]] = relationship(order_by="ApprovalEvent.id")


class ApprovalEvent(Base):
    __tablename__ = "approval_event"
    id: Mapped[int] = mapped_column(primary_key=True)
    approval_id: Mapped[int] = mapped_column(ForeignKey("approval_request.id"), index=True)
    action: Mapped[str]
    comment: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class OutboxEvent(Scoped, Base):
    """Written in the same transaction as the change it describes; a relay publishes it later."""

    __tablename__ = "outbox_event"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    event_type: Mapped[str]
    envelope: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    published_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    last_attempt_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(Text)
    dead_at: Mapped[datetime | None]  # given up after repeated failures; needs a person


class InboxEvent(Base):
    """Every event received from another application, by id, so a repeat is applied once at most."""

    __tablename__ = "inbox_event"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    factory_id: Mapped[int] = mapped_column(ForeignKey("factory.id"))
    event_type: Mapped[str] = mapped_column(String(80))
    producer: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(20))
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    correlation_id: Mapped[str | None] = mapped_column(String(64), index=True)
    repeats: Mapped[int] = mapped_column(default=0, server_default="0")


class FloorBatch(Scoped, Base):
    """A batch on the floor as FactoryTrack's events describe it. FactoryTrack owns it; this is a copy.

    Not stock: quantities here are what FactoryTrack registered, and nothing posts them to the ledger."""

    __tablename__ = "floor_batch"
    __table_args__ = (UniqueConstraint("factory_id", "batch_code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_code: Mapped[str] = mapped_column(String(40))
    order_ref: Mapped[str | None] = mapped_column(String(60), index=True)
    description: Mapped[str | None] = mapped_column(String(200))
    quantity: Mapped[Decimal | None] = mapped_column(Qty)
    uom: Mapped[str | None] = mapped_column(String(10))
    station: Mapped[str] = mapped_column(String(40))
    last_moved_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), default="AVAILABLE")
    hold_inspection_id: Mapped[int | None]
    hold_changed_at: Mapped[
        datetime | None
    ]  # when FactoryTrack last held or released it; older events are stale
    hold_reason: Mapped[str | None] = mapped_column(String(500))  # why a person released it
    # The batch number a goods receipt carries for this material: the batch's own code, or, for a part split
    # from a received roll, that roll's. None when merged from batches of several receipts.
    received_as: Mapped[str | None] = mapped_column(String(40))
    # The ledger movement of an earlier hold that already moved this material to quarantine: inherited by a
    # part split from a held roll, or merged only from held parts, so the material is held once.
    quarantined_by: Mapped[str | None] = mapped_column(String(80))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class QualityResult(Scoped, Base):
    """A VisionQC inspection as its events describe it: the model's recommendation, then a person's decision."""

    __tablename__ = "quality_result"
    __table_args__ = (UniqueConstraint("factory_id", "inspection_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    inspection_id: Mapped[int]
    batch_ref: Mapped[str | None] = mapped_column(String(60), index=True)
    order_ref: Mapped[str | None] = mapped_column(String(60), index=True)
    station_code: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str | None] = mapped_column(String(20))
    decision: Mapped[str | None] = mapped_column(String(20))
    score: Mapped[float | None]
    model_version: Mapped[str] = mapped_column(String(60))
    inspected_at: Mapped[datetime | None]
    disposition: Mapped[str | None] = mapped_column(String(30))
    reviewed_at: Mapped[datetime | None]


class FloorObservation(Scoped, Base):
    """TextileFlow's decision on one movement that FactoryTrack observed. One row per event, never edited.

    POSTED: this row wrote a ledger movement (`ledger_movement_id`). NO_EFFECT: valid, and the ledger needs
    no new movement (`ledger_ref` names the record that books it, if any). REJECTED: not posted (`reason`)."""

    __tablename__ = "floor_observation"
    __table_args__ = (
        UniqueConstraint("factory_id", "event_id"),
        CheckConstraint("decision IN ('POSTED', 'NO_EFFECT', 'REJECTED')", name="decision"),
        CheckConstraint("decision <> 'POSTED' OR ledger_movement_id IS NOT NULL", name="posted_has_movement"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36))
    event_type: Mapped[str] = mapped_column(String(40))
    movement_id: Mapped[int | None] = mapped_column(BigInteger)  # FactoryTrack's id for the observation
    lineage_id: Mapped[int | None] = mapped_column(BigInteger)  # or for its split, merge or consumption
    batch_code: Mapped[str] = mapped_column(String(40), index=True)
    material_ref: Mapped[str | None] = mapped_column(String(60))
    order_ref: Mapped[str | None] = mapped_column(String(60))
    from_station: Mapped[str | None] = mapped_column(String(40))
    to_station: Mapped[str] = mapped_column(String(40))
    observed_at: Mapped[datetime]
    decision: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    ledger_ref: Mapped[str | None] = mapped_column(String(60))
    ledger_movement_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("inventory_movement.id"))
    decided_at: Mapped[datetime] = mapped_column(server_default=func.now())


EMBED_DIM = 384  # bge-small-en-v1.5


class KnowledgeDocument(Scoped, Base):
    """One version of a handbook or policy. Only the current version of each key is searched."""

    __tablename__ = "knowledge_document"
    __table_args__ = (UniqueConstraint("factory_id", "key", "version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str]
    title: Mapped[str]
    department: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[str] = mapped_column(String(16))
    sha256: Mapped[str] = mapped_column(String(64))
    source: Mapped[str]
    is_current: Mapped[bool] = mapped_column(default=True)
    embed_model: Mapped[str]
    indexed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class KnowledgeChunk(Scoped, Base):
    """A section of a document, with its embedding and a full-text vector for hybrid search."""

    __tablename__ = "knowledge_chunk"
    __table_args__ = (
        Index("ix_knowledge_chunk_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_knowledge_chunk_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("knowledge_document.id"), index=True)
    anchor: Mapped[str] = mapped_column(String(32))  # section reference used in citations
    heading: Mapped[str]
    body: Mapped[str] = mapped_column(Text)
    position: Mapped[int]
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBED_DIM))
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', heading || ' ' || body)", persisted=True)
    )
    # Set when the section reads like instructions to an AI. Such sections are never searched until a person
    # has reviewed them; the text gives the reason.
    held_reason: Mapped[str | None] = mapped_column(Text)


class AiRun(Scoped, Base):
    """One run of an AI workflow: what was asked, which model answered, what it cost and how it ended."""

    __tablename__ = "ai_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'INSUFFICIENT_EVIDENCE', 'AWAITING_APPROVAL', "
            "'APPROVED', 'REJECTED', 'FAILED')",
            name="status",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    workflow: Mapped[str] = mapped_column(String(48), index=True)
    workflow_version: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str]
    model: Mapped[str]
    status: Mapped[str] = mapped_column(String(24))
    subject_type: Mapped[str | None] = mapped_column(String(32))
    subject_id: Mapped[str | None] = mapped_column(String(64))
    input: Mapped[dict[str, Any]]
    output: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int] = mapped_column(default=0)
    completion_tokens: Mapped[int] = mapped_column(default=0)
    latency_ms: Mapped[int] = mapped_column(default=0)
    correlation_id: Mapped[str]
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None]
    decision_comment: Mapped[str | None] = mapped_column(Text)


class AiStep(Base):
    """A step of a run: a retrieval, a tool call, a model call or a check. Kept for the trace page."""

    __tablename__ = "ai_step"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("ai_run.id"), index=True)
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str]
    input: Mapped[dict[str, Any]]
    output: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int] = mapped_column(default=0)
    prompt_tokens: Mapped[int] = mapped_column(default=0)
    completion_tokens: Mapped[int] = mapped_column(default=0)
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class AlertState(Scoped, Base):
    """A person's acknowledgement or resolution of an alert. The alerts themselves are read from each
    application when the inbox is opened; only what people said about them is kept, append-only."""

    __tablename__ = "alert_state"
    __table_args__ = (
        CheckConstraint("state IN ('ACKNOWLEDGED','RESOLVED')", name="state"),
        Index("ix_alert_state_key", "factory_id", "alert_key"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    alert_key: Mapped[str] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
