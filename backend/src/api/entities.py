"""Typed business entities: purchase order (BC), delivery note (BL), invoice."""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.document import Document, DocumentStatus, DocumentType
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.workspace import Workspace

purchase_orders_router = APIRouter()
delivery_notes_router = APIRouter()
invoices_router = APIRouter()


class LineResponse(BaseModel):
    id: str
    line_number: int
    item_number: str | None
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    line_total: Decimal | None

    class Config:
        from_attributes = True


class PurchaseOrderResponse(BaseModel):
    id: str
    document_id: str
    workspace_id: str
    number: str
    vendor_name: str | None
    vendor_address: str | None
    date: datetime | None
    currency_code: str | None
    subtotal: Decimal | None
    tax_rate: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal | None
    created_at: datetime
    updated_at: datetime
    lines: List[LineResponse] = []

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


class DeliveryNoteResponse(BaseModel):
    id: str
    document_id: str
    workspace_id: str
    number: str
    vendor_name: str | None
    date: datetime | None
    delivery_date: datetime | None
    currency_code: str | None
    total_amount: Decimal | None
    po_reference: str | None
    received_by: str | None
    carrier: str | None
    created_at: datetime
    updated_at: datetime
    lines: List[LineResponse] = []

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


class InvoiceResponse(BaseModel):
    id: str
    document_id: str
    workspace_id: str
    number: str
    vendor_name: str | None
    vendor_address: str | None
    date: datetime | None
    due_date: datetime | None
    currency_code: str | None
    subtotal: Decimal | None
    tax_rate: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal | None
    po_reference: str | None
    created_at: datetime
    updated_at: datetime
    lines: List[LineResponse] = []

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


@purchase_orders_router.get("/workspace/{workspace_id}", response_model=List[PurchaseOrderResponse])
async def list_purchase_orders(workspace_id: str, db: Session = Depends(get_db)):
    """List the purchase orders of a workspace."""
    return (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.workspace_id == workspace_id)
        .order_by(PurchaseOrder.created_at.desc())
        .all()
    )


@purchase_orders_router.get("/{purchase_order_id}", response_model=PurchaseOrderResponse)
async def get_purchase_order(purchase_order_id: str, db: Session = Depends(get_db)):
    """Get a purchase order with its lines."""
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == purchase_order_id).first()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return po


@purchase_orders_router.get("/{purchase_order_id}/lines", response_model=List[LineResponse])
async def get_purchase_order_lines(purchase_order_id: str, db: Session = Depends(get_db)):
    """Get the lines of a purchase order."""
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == purchase_order_id).first()
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return po.lines


@delivery_notes_router.get("/workspace/{workspace_id}", response_model=List[DeliveryNoteResponse])
async def list_delivery_notes(workspace_id: str, db: Session = Depends(get_db)):
    """List the delivery notes (BL) of a workspace."""
    return (
        db.query(DeliveryNote)
        .filter(DeliveryNote.workspace_id == workspace_id)
        .order_by(DeliveryNote.created_at.desc())
        .all()
    )


@delivery_notes_router.get("/{delivery_note_id}", response_model=DeliveryNoteResponse)
async def get_delivery_note(delivery_note_id: str, db: Session = Depends(get_db)):
    """Get a delivery note with its lines."""
    note = db.query(DeliveryNote).filter(DeliveryNote.id == delivery_note_id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Delivery note not found")
    return note


@delivery_notes_router.get("/{delivery_note_id}/lines", response_model=List[LineResponse])
async def get_delivery_note_lines(delivery_note_id: str, db: Session = Depends(get_db)):
    """Get the lines of a delivery note."""
    note = db.query(DeliveryNote).filter(DeliveryNote.id == delivery_note_id).first()
    if not note:
        raise HTTPException(status_code=404, detail="Delivery note not found")
    return note.lines


@invoices_router.get("/workspace/{workspace_id}", response_model=List[InvoiceResponse])
async def list_invoices(workspace_id: str, db: Session = Depends(get_db)):
    """List the invoices of a workspace."""
    return (
        db.query(Invoice)
        .filter(Invoice.workspace_id == workspace_id)
        .order_by(Invoice.created_at.desc())
        .all()
    )


@invoices_router.get("/{invoice_id}", response_model=InvoiceResponse)
async def get_invoice(invoice_id: str, db: Session = Depends(get_db)):
    """Get an invoice with its lines."""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


@invoices_router.get("/{invoice_id}/lines", response_model=List[LineResponse])
async def get_invoice_lines(invoice_id: str, db: Session = Depends(get_db)):
    """Get the lines of an invoice."""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice.lines


# --------------------------------------------------------------------------- #
# Creation from structured data
# --------------------------------------------------------------------------- #
# The subject sheet authorises two extraction paths: a multimodal LLM, or
# already-structured data. These endpoints implement the second one: the
# business entities are created directly from JSON, without any OCR and
# without any LLM call. They are the ingestion path used by the annotated
# evaluation dataset and the way to feed the application offline.


class LineInput(BaseModel):
    """A document line, as provided by the caller."""

    item_number: str | None = None
    description: str | None = None
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal | None = None


class PurchaseOrderCreate(BaseModel):
    """Structured purchase order (bon de commande)."""

    workspace_id: str
    number: str
    vendor_name: str | None = None
    vendor_address: str | None = None
    date: datetime | None = None
    currency_code: str = "EUR"
    tax_rate: Decimal | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    lines: List[LineInput] = []


class DeliveryNoteCreate(BaseModel):
    """Structured delivery note (bon de livraison)."""

    workspace_id: str
    number: str
    vendor_name: str | None = None
    date: datetime | None = None
    delivery_date: datetime | None = None
    currency_code: str = "EUR"
    total_amount: Decimal | None = None
    po_reference: str | None = None
    received_by: str | None = None
    carrier: str | None = None
    lines: List[LineInput] = []


class InvoiceCreate(BaseModel):
    """Structured invoice (facture fournisseur)."""

    workspace_id: str
    number: str
    vendor_name: str | None = None
    vendor_address: str | None = None
    date: datetime | None = None
    due_date: datetime | None = None
    currency_code: str = "EUR"
    tax_rate: Decimal | None = None
    subtotal: Decimal | None = None
    tax_amount: Decimal | None = None
    total_amount: Decimal | None = None
    po_reference: str | None = None
    lines: List[LineInput] = []


def _check_workspace(db: Session, workspace_id: str) -> Workspace:
    """Renvoie le workspace ou leve une 404 explicite."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return workspace


def _structured_document(
    db: Session,
    workspace_id: str,
    document_type: DocumentType,
    number: str,
) -> Document:
    """Cree le document parent d'une entite saisie en donnees structurees.

    Aucun fichier n'est stocke : le document materialise la source, et son
    statut est ``PROCESSED`` (les donnees sont deja structurees).
    """
    document = Document(
        workspace_id=workspace_id,
        document_type=document_type,
        status=DocumentStatus.PROCESSED,
        file_name=f"{document_type.value}:{number}",
        file_path=f"structured/{workspace_id}/{document_type.value}/{number}",
        file_size=0,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


def _line_total(line: LineInput) -> Decimal:
    """Montant de ligne : fourni, ou recalcule (quantite x prix unitaire)."""
    if line.line_total is not None:
        return Decimal(str(line.line_total))
    return (Decimal(str(line.quantity)) * Decimal(str(line.unit_price))).quantize(
        Decimal("0.01")
    )


@purchase_orders_router.post("", response_model=PurchaseOrderResponse, status_code=201)
async def create_purchase_order(payload: PurchaseOrderCreate, db: Session = Depends(get_db)):
    """Create a purchase order from structured data (no OCR, no LLM)."""
    _check_workspace(db, payload.workspace_id)
    document = _structured_document(
        db, payload.workspace_id, DocumentType.PURCHASE_ORDER, payload.number
    )
    purchase_order = PurchaseOrder(
        document_id=document.id,
        workspace_id=payload.workspace_id,
        number=payload.number,
        vendor_name=payload.vendor_name,
        vendor_address=payload.vendor_address,
        date=payload.date,
        currency_code=payload.currency_code,
        tax_rate=payload.tax_rate,
        subtotal=payload.subtotal,
        tax_amount=payload.tax_amount,
        total_amount=payload.total_amount,
    )
    for index, line in enumerate(payload.lines, start=1):
        purchase_order.lines.append(
            PurchaseOrderLine(
                line_number=index,
                item_number=line.item_number,
                description=line.description,
                quantity=Decimal(str(line.quantity)),
                unit_price=Decimal(str(line.unit_price)),
                line_total=_line_total(line),
            )
        )
    db.add(purchase_order)
    db.commit()
    db.refresh(purchase_order)
    return purchase_order


@delivery_notes_router.post("", response_model=DeliveryNoteResponse, status_code=201)
async def create_delivery_note(payload: DeliveryNoteCreate, db: Session = Depends(get_db)):
    """Create a delivery note (BL) from structured data (no OCR, no LLM)."""
    _check_workspace(db, payload.workspace_id)
    document = _structured_document(
        db, payload.workspace_id, DocumentType.DELIVERY_NOTE, payload.number
    )
    delivery_note = DeliveryNote(
        document_id=document.id,
        workspace_id=payload.workspace_id,
        number=payload.number,
        vendor_name=payload.vendor_name,
        date=payload.date,
        delivery_date=payload.delivery_date,
        currency_code=payload.currency_code,
        total_amount=payload.total_amount,
        po_reference=payload.po_reference,
        received_by=payload.received_by,
        carrier=payload.carrier,
    )
    for index, line in enumerate(payload.lines, start=1):
        delivery_note.lines.append(
            DeliveryNoteLine(
                line_number=index,
                item_number=line.item_number,
                description=line.description,
                quantity=Decimal(str(line.quantity)),
                unit_price=Decimal(str(line.unit_price)),
                line_total=_line_total(line),
            )
        )
    db.add(delivery_note)
    db.commit()
    db.refresh(delivery_note)
    return delivery_note


@invoices_router.post("", response_model=InvoiceResponse, status_code=201)
async def create_invoice(payload: InvoiceCreate, db: Session = Depends(get_db)):
    """Create an invoice from structured data (no OCR, no LLM)."""
    _check_workspace(db, payload.workspace_id)
    document = _structured_document(
        db, payload.workspace_id, DocumentType.INVOICE, payload.number
    )
    invoice = Invoice(
        document_id=document.id,
        workspace_id=payload.workspace_id,
        number=payload.number,
        vendor_name=payload.vendor_name,
        vendor_address=payload.vendor_address,
        date=payload.date,
        due_date=payload.due_date,
        currency_code=payload.currency_code,
        tax_rate=payload.tax_rate,
        subtotal=payload.subtotal,
        tax_amount=payload.tax_amount,
        total_amount=payload.total_amount,
        po_reference=payload.po_reference,
    )
    for index, line in enumerate(payload.lines, start=1):
        invoice.lines.append(
            InvoiceLine(
                line_number=index,
                item_number=line.item_number,
                description=line.description,
                quantity=Decimal(str(line.quantity)),
                unit_price=Decimal(str(line.unit_price)),
                line_total=_line_total(line),
            )
        )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice
