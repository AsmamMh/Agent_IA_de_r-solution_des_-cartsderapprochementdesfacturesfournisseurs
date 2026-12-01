"""Document ingestion pipeline.

Upload -> object storage -> rendering -> multimodal LLM extraction -> typed
business entity (PurchaseOrder / DeliveryNote / Invoice) -> audit trail.

The extraction is done by a multimodal LLM with tool calling (the Azure Form
Recognizer dependency has been removed - see the project subject sheet).
"""
from __future__ import annotations

import io
import logging
import uuid
from datetime import datetime
from typing import Optional

from fastapi import UploadFile
from sqlalchemy.orm import Session

from src.core.config import settings
from src.models.document import Document, DocumentStatus, DocumentType
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.services import audit
from src.services.extraction import ExtractionResult, extract_document
from src.services.llm.client import LLMClient, LLMNotConfiguredError
from src.services.storage import storage_service

logger = logging.getLogger(__name__)

# Rendered pages are downscaled to stay within the provider's image size limit.
_MAX_RENDER_WIDTH = 1600


class DocumentProcessor:
    def __init__(self, db: Session, llm_client: Optional[LLMClient] = None):
        self.db = db
        self.llm_client = llm_client

    # ------------------------------------------------------------------
    # Upload
    # ------------------------------------------------------------------
    async def process_document(
        self,
        workspace_id: str,
        document_type: DocumentType,
        file: UploadFile,
    ) -> Document:
        """Ingest, extract and persist a document. Returns the Document."""
        file_content = await file.read()
        if not file_content:
            raise ValueError("Uploaded file is empty")

        file_name = file.filename or "document"
        file_ext = file_name.split(".")[-1].lower()
        if file_ext not in ["pdf", "docx"]:
            raise ValueError("Only PDF and DOCX files are supported")

        document = Document(
            workspace_id=workspace_id,
            document_type=document_type,
            status=DocumentStatus.PROCESSING,
            file_name=file_name,
            file_path=f"{workspace_id}/{uuid.uuid4()}.{file_ext}",
            file_size=len(file_content),
        )
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)

        try:
            storage_service.upload_file(file_content, document.file_path)
        except Exception as exc:
            logger.error("Failed to store document %s: %s", document.id, exc)
            self._mark_failed(document, f"Storage error: {exc}")
            raise

        try:
            pages = self._render_pages(file_content, file_ext)
            if not pages:
                raise ValueError("Could not render any page from the document")

            result = extract_document(
                pages[0],
                document_type=document_type.value,
                client=self.llm_client,
            )
            self._persist_entity(document, document_type, result)
            document.status = DocumentStatus.PROCESSED
            self.db.commit()
            self.db.refresh(document)

            audit.record(
                self.db,
                workspace_id=workspace_id,
                entity_type="document",
                entity_id=document.id,
                action="document.processed",
                actor="agent" if result.model else "system",
                payload={
                    "file_name": file_name,
                    "document_type": document_type.value,
                    "extraction_model": result.model,
                    "confidence": result.confidence,
                    "number": result.number,
                    "vendor": result.vendor_name,
                    "total_amount": result.total_amount,
                    "lines": len(result.lines),
                },
            )
            return document

        except LLMNotConfiguredError as exc:
            logger.warning("LLM not configured, cannot extract %s: %s", document.id, exc)
            self._mark_failed(document, str(exc))
            raise
        except Exception as exc:
            logger.error("Failed to process document %s: %s", document.id, exc, exc_info=True)
            self._mark_failed(document, str(exc))
            raise

    def _mark_failed(self, document: Document, reason: str) -> None:
        document.status = DocumentStatus.FAILED
        self.db.commit()
        audit.record(
            self.db,
            workspace_id=document.workspace_id,
            entity_type="document",
            entity_id=document.id,
            action="document.failed",
            actor="system",
            payload={"reason": reason[:500]},
        )

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _render_pages(self, file_content: bytes, file_ext: str) -> list[bytes]:
        """Render the document to PNG page images for the multimodal LLM."""
        try:
            import fitz  # PyMuPDF
        except ImportError:  # pragma: no cover
            logger.error("PyMuPDF is not installed")
            return []

        try:
            if file_ext == "pdf":
                doc = fitz.open(stream=file_content, filetype="pdf")
            else:
                doc = self._docx_to_pdf(file_content)
                if doc is None:
                    return []

            pages: list[bytes] = []
            limit = min(doc.page_count, settings.MAX_PAGES)
            for index in range(limit):
                page = doc.load_page(index)
                zoom = _MAX_RENDER_WIDTH / max(page.rect.width, 1)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                pages.append(pixmap.tobytes("png"))
            doc.close()
            return pages
        except Exception as exc:
            logger.error("Failed to render document pages: %s", exc)
            return []

    def _docx_to_pdf(self, file_content: bytes):
        """Render a DOCX into a single-page PDF so it can be sent as an image."""
        try:
            import fitz
            import docx
        except ImportError:  # pragma: no cover
            logger.error("python-docx or PyMuPDF missing, cannot render DOCX")
            return None

        try:
            source = docx.Document(io.BytesIO(file_content))
            paragraphs = [p.text for p in source.paragraphs if p.text.strip()]
            for table in source.tables:
                for row in table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        paragraphs.append(" | ".join(cells))

            pdf = fitz.open()
            page = pdf.new_page()
            text = "\n".join(paragraphs) or "(document vide)"
            page.insert_textbox(
                fitz.Rect(40, 40, page.rect.width - 40, page.rect.height - 40),
                text,
                fontsize=10,
            )
            return pdf
        except Exception as exc:
            logger.error("Failed to render DOCX: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Entity persistence
    # ------------------------------------------------------------------
    def _persist_entity(
        self, document: Document, document_type: DocumentType, result: ExtractionResult
    ) -> None:
        """Create the typed business entity (and its lines) from the extraction."""
        date = _parse_date(result.date)
        due_date = _parse_date(result.due_date)

        if document_type == DocumentType.PURCHASE_ORDER:
            entity = PurchaseOrder(
                document_id=document.id,
                workspace_id=document.workspace_id,
                number=result.number or f"PO-{document.id[:8]}",
                vendor_name=result.vendor_name,
                vendor_address=result.vendor_address,
                date=date,
                currency_code=result.currency_code or "EUR",
                subtotal=result.subtotal,
                tax_rate=result.tax_rate,
                tax_amount=result.tax_amount,
                total_amount=result.total_amount,
            )
            for index, line in enumerate(result.lines, start=1):
                entity.lines.append(
                    PurchaseOrderLine(
                        line_number=index,
                        item_number=line.item_number,
                        description=line.description,
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        line_total=line.line_total,
                    )
                )
            self.db.add(entity)

        elif document_type == DocumentType.DELIVERY_NOTE:
            entity = DeliveryNote(
                document_id=document.id,
                workspace_id=document.workspace_id,
                number=result.number or f"DN-{document.id[:8]}",
                vendor_name=result.vendor_name,
                date=date,
                delivery_date=date,
                currency_code=result.currency_code or "EUR",
                total_amount=result.total_amount,
                po_reference=result.po_reference,
            )
            for index, line in enumerate(result.lines, start=1):
                entity.lines.append(
                    DeliveryNoteLine(
                        line_number=index,
                        item_number=line.item_number,
                        description=line.description,
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        line_total=line.line_total,
                    )
                )
            self.db.add(entity)

        else:  # INVOICE
            entity = Invoice(
                document_id=document.id,
                workspace_id=document.workspace_id,
                number=result.number or f"INV-{document.id[:8]}",
                vendor_name=result.vendor_name,
                vendor_address=result.vendor_address,
                date=date,
                due_date=due_date,
                currency_code=result.currency_code or "EUR",
                subtotal=result.subtotal,
                tax_rate=result.tax_rate,
                tax_amount=result.tax_amount,
                total_amount=result.total_amount,
                po_reference=result.po_reference,
            )
            for index, line in enumerate(result.lines, start=1):
                entity.lines.append(
                    InvoiceLine(
                        line_number=index,
                        item_number=line.item_number,
                        description=line.description,
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        line_total=line.line_total,
                    )
                )
            self.db.add(entity)

    # ------------------------------------------------------------------
    # Read / delete
    # ------------------------------------------------------------------
    def get_document_file(self, document: Document) -> bytes:
        return storage_service.get_file(document.file_path)

    def delete_document(self, document: Document) -> None:
        try:
            storage_service.delete_file(document.file_path)
        except Exception as exc:
            logger.warning("Could not delete stored file %s: %s", document.file_path, exc)

        entity = (
            getattr(document, "purchase_order", None)
            or getattr(document, "delivery_note", None)
            or getattr(document, "invoice", None)
        )
        if entity is not None:
            self.db.delete(entity)

        self.db.delete(document)
        self.db.commit()

        audit.record(
            self.db,
            workspace_id=document.workspace_id,
            entity_type="document",
            entity_id=document.id,
            action="document.deleted",
            actor="system",
            payload={"file_name": document.file_name},
        )


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None
