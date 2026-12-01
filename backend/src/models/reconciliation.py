from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, JSON, Numeric, Enum as SQLEnum
from sqlalchemy.orm import relationship
import uuid
import enum

from src.core.database import Base


class ReconciliationStatus(str, enum.Enum):
    PENDING = "pending"              # lines computed, no decision yet
    MATCHED = "matched"              # every line within tolerance
    DISCREPANCY = "discrepancy"      # at least one line out of tolerance
    RESOLVED = "resolved"            # a decision has been validated by a human


class MatchMethod(str, enum.Enum):
    PO_NUMBER = "po_number"
    VENDOR_NAME = "vendor_name"
    MANUAL = "manual"


class DiscrepancyType(str, enum.Enum):
    QUANTITY_MISMATCH = "quantity_mismatch"
    PRICE_CHANGE = "price_change"
    MISSING_ITEM = "missing_item"          # ordered but neither delivered nor invoiced
    EXTRA_ITEM = "extra_item"              # invoiced without being ordered
    UNDELIVERED_ITEM = "undelivered_item"  # invoiced but not received
    PARTIAL_DELIVERY = "partial_delivery"  # delivered < ordered, invoiced in full
    TAX_MISMATCH = "tax_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    UNEXPECTED_FEE = "unexpected_fee"
    MISSING_DELIVERY_NOTE = "missing_delivery_note"
    AMOUNT_MISMATCH = "amount_mismatch"


class DiscrepancySeverity(str, enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Reconciliation(Base):
    """Three-way reconciliation between a BC, a BL and a facture."""

    __tablename__ = "reconciliations"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)

    purchase_order_id = Column(String, ForeignKey("purchase_orders.id", ondelete="SET NULL"))
    delivery_note_id = Column(String, ForeignKey("delivery_notes.id", ondelete="SET NULL"))
    invoice_id = Column(String, ForeignKey("invoices.id", ondelete="SET NULL"))

    status = Column(SQLEnum(ReconciliationStatus), default=ReconciliationStatus.PENDING)
    matched_by = Column(SQLEnum(MatchMethod), default=MatchMethod.PO_NUMBER)
    match_confidence = Column(JSON)  # {"po_number_match": 100, "vendor_name_match": 90, ...}

    total_po_amount = Column(Numeric(12, 2))
    total_delivery_amount = Column(Numeric(12, 2))
    total_invoice_amount = Column(Numeric(12, 2))
    total_difference = Column(Numeric(12, 2))

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    purchase_order = relationship("PurchaseOrder")
    delivery_note = relationship("DeliveryNote")
    invoice = relationship("Invoice")
    lines = relationship(
        "ReconciliationLine", back_populates="reconciliation",
        cascade="all, delete-orphan", order_by="ReconciliationLine.line_number",
    )
    discrepancies = relationship(
        "Discrepancy", back_populates="reconciliation", cascade="all, delete-orphan",
    )
    decisions = relationship(
        "Decision", back_populates="reconciliation", cascade="all, delete-orphan",
        order_by="Decision.created_at.desc()",
    )


class ReconciliationLine(Base):
    """Line-by-line reconciliation - the core artifact of O1.

    One row per reconciled business line. It carries the ordered, delivered and
    invoiced quantities/prices side by side plus the computed variances, so a
    human or an agent can reason about a single line without re-reading the
    source documents.
    """

    __tablename__ = "reconciliation_lines"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reconciliation_id = Column(
        String, ForeignKey("reconciliations.id", ondelete="CASCADE"), nullable=False
    )

    line_number = Column(Integer, nullable=False)

    purchase_order_line_id = Column(String, ForeignKey("purchase_order_lines.id", ondelete="SET NULL"))
    delivery_note_line_id = Column(String, ForeignKey("delivery_note_lines.id", ondelete="SET NULL"))
    invoice_line_id = Column(String, ForeignKey("invoice_lines.id", ondelete="SET NULL"))

    item_number = Column(String)
    description = Column(String)

    po_quantity = Column(Numeric(12, 3))
    delivered_quantity = Column(Numeric(12, 3))
    invoiced_quantity = Column(Numeric(12, 3))

    po_unit_price = Column(Numeric(12, 4))
    invoice_unit_price = Column(Numeric(12, 4))

    po_line_total = Column(Numeric(12, 2))
    delivered_line_total = Column(Numeric(12, 2))
    invoice_line_total = Column(Numeric(12, 2))

    quantity_variance = Column(Numeric(12, 3))     # invoiced - ordered
    price_variance = Column(Numeric(12, 4))        # invoice unit price - po unit price
    amount_variance = Column(Numeric(12, 2))       # invoice total - po total

    status = Column(String, default="ok")           # ok | discrepancy | unmatched_po | unmatched_invoice
    currency_code = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    reconciliation = relationship("Reconciliation", back_populates="lines")
    purchase_order_line = relationship("PurchaseOrderLine")
    delivery_note_line = relationship("DeliveryNoteLine")
    invoice_line = relationship("InvoiceLine")


class Discrepancy(Base):
    """A single écart detected on a reconciliation (by the rules engine or the agent)."""

    __tablename__ = "discrepancies"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    reconciliation_id = Column(
        String, ForeignKey("reconciliations.id", ondelete="CASCADE"), nullable=False
    )
    reconciliation_line_id = Column(
        String, ForeignKey("reconciliation_lines.id", ondelete="CASCADE")
    )

    type = Column(SQLEnum(DiscrepancyType), nullable=False)
    severity = Column(SQLEnum(DiscrepancySeverity), default=DiscrepancySeverity.MEDIUM)

    item_number = Column(String)
    description = Column(String)
    message = Column(String)

    po_value = Column(JSON)
    invoice_value = Column(JSON)
    delivery_value = Column(JSON)

    detected_by = Column(String, default="rules")   # rules | agent

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    reconciliation = relationship("Reconciliation", back_populates="discrepancies")
    reconciliation_line = relationship("ReconciliationLine")
