from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Numeric
from sqlalchemy.orm import relationship
import uuid

from src.core.database import Base


class Invoice(Base):
    """Facture fournisseur - what is being billed."""

    __tablename__ = "invoices"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True)
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)

    number = Column(String, nullable=False)          # e.g. "FA-2026-0042"
    vendor_name = Column(String)
    vendor_address = Column(String)
    date = Column(DateTime)
    due_date = Column(DateTime)
    currency_code = Column(String, default="EUR")

    subtotal = Column(Numeric(12, 2))
    tax_rate = Column(Numeric(5, 2))
    tax_amount = Column(Numeric(12, 2))
    total_amount = Column(Numeric(12, 2))

    po_reference = Column(String)                    # BC number referenced on the invoice
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    document = relationship("Document", back_populates="invoice")
    lines = relationship(
        "InvoiceLine", back_populates="invoice", cascade="all, delete-orphan",
        order_by="InvoiceLine.line_number",
    )


class InvoiceLine(Base):
    """A single billed line of an invoice."""

    __tablename__ = "invoice_lines"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    invoice_id = Column(String, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False)

    line_number = Column(Integer, nullable=False)
    item_number = Column(String)
    description = Column(String)
    quantity = Column(Numeric(12, 3), default=0)
    unit_price = Column(Numeric(12, 4), default=0)
    line_total = Column(Numeric(12, 2), default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    invoice = relationship("Invoice", back_populates="lines")
