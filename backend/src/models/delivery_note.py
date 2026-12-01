from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Numeric
from sqlalchemy.orm import relationship
import uuid

from src.core.database import Base


class DeliveryNote(Base):
    """Bon de livraison (BL) - what was physically received.

    Modelled as a first-class entity (not a document type flag) because the
    delivery note carries its own quantities, its own reference and its own
    lifecycle: an invoice can legitimately be paid against a partial delivery.
    """

    __tablename__ = "delivery_notes"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True)
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)

    number = Column(String, nullable=False)          # e.g. "BL-2026-0042"
    vendor_name = Column(String)
    date = Column(DateTime)
    delivery_date = Column(DateTime)
    currency_code = Column(String, default="EUR")
    total_amount = Column(Numeric(12, 2))

    po_reference = Column(String)                    # BC number referenced on the BL
    received_by = Column(String)                     # who received the goods
    carrier = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    document = relationship("Document", back_populates="delivery_note")
    lines = relationship(
        "DeliveryNoteLine", back_populates="delivery_note", cascade="all, delete-orphan",
        order_by="DeliveryNoteLine.line_number",
    )


class DeliveryNoteLine(Base):
    """A single delivered line of a delivery note."""

    __tablename__ = "delivery_note_lines"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    delivery_note_id = Column(
        String, ForeignKey("delivery_notes.id", ondelete="CASCADE"), nullable=False
    )

    line_number = Column(Integer, nullable=False)
    item_number = Column(String)
    description = Column(String)
    quantity = Column(Numeric(12, 3), default=0)
    unit_price = Column(Numeric(12, 4), default=0)
    line_total = Column(Numeric(12, 2), default=0)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    delivery_note = relationship("DeliveryNote", back_populates="lines")
