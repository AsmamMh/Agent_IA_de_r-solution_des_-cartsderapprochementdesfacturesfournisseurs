from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Numeric
from sqlalchemy.orm import relationship
import uuid

from src.core.database import Base


class PurchaseOrder(Base):
    """Bon de commande (BC) - what was ordered."""

    __tablename__ = "purchase_orders"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True)
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)

    number = Column(String, nullable=False)          # e.g. "PO-2026-0042"
    vendor_name = Column(String)
    vendor_address = Column(String)
    date = Column(DateTime)
    currency_code = Column(String, default="EUR")

    subtotal = Column(Numeric(12, 2))
    tax_rate = Column(Numeric(5, 2))
    tax_amount = Column(Numeric(12, 2))
    total_amount = Column(Numeric(12, 2))

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    document = relationship("Document", back_populates="purchase_order")
    lines = relationship(
        "PurchaseOrderLine", back_populates="purchase_order", cascade="all, delete-orphan",
        order_by="PurchaseOrderLine.line_number",
    )


class PurchaseOrderLine(Base):
    """A single ordered line of a purchase order."""

    __tablename__ = "purchase_order_lines"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    purchase_order_id = Column(
        String, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
    )

    line_number = Column(Integer, nullable=False)
    item_number = Column(String)
    description = Column(String)
    quantity = Column(Numeric(12, 3), default=0)
    unit_price = Column(Numeric(12, 4), default=0)
    line_total = Column(Numeric(12, 2), default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    purchase_order = relationship("PurchaseOrder", back_populates="lines")
