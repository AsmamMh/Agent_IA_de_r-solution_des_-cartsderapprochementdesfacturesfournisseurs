from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import List
from datetime import datetime
from pydantic import BaseModel, field_serializer, field_validator
import io
import logging

from src.core.database import get_db
from src.models.document import Document, DocumentType
from src.services.document_processor import DocumentProcessor
from src.services.llm.client import LLMNotConfiguredError

logger = logging.getLogger(__name__)

router = APIRouter()


class DocumentResponse(BaseModel):
    id: str
    workspace_id: str
    document_type: str
    status: str
    file_name: str
    file_size: int
    page_count: int | None
    created_at: datetime
    updated_at: datetime

    @field_validator("status", mode="before")
    @classmethod
    def serialize_status(cls, v):
        # The ORM stores the enum by name (UPLOADED/PROCESSING/PROCESSED/FAILED).
        # A 'before' validator is required: by the time a field_serializer runs,
        # pydantic has already coerced the enum to a plain str (its *value*).
        if v is None:
            return None
        return getattr(v, "name", v)

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    workspace_id: str = Query(..., description="Workspace ID"),
    document_type: DocumentType = Query(..., description="Document type"),
    file: UploadFile = File(..., description="Document file (PDF or DOCX)"),
    db: Session = Depends(get_db),
):
    """Upload a document, extract it with the multimodal LLM and persist the
    matching business entity (purchase order / delivery note / invoice)."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required")

    file_ext = file.filename.split(".")[-1].lower()
    if file_ext not in ["pdf", "docx"]:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported")

    processor = DocumentProcessor(db)
    try:
        document = await processor.process_document(workspace_id, document_type, file)
        db.refresh(document)
        return document
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LLMNotConfiguredError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.error("Failed to process document: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to process document: {str(e)}")


@router.get("/workspace/{workspace_id}", response_model=List[DocumentResponse])
async def list_documents(workspace_id: str, db: Session = Depends(get_db)):
    """List all documents in a workspace."""
    return db.query(Document).filter(Document.workspace_id == workspace_id).all()


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(document_id: str, db: Session = Depends(get_db)):
    """Get a document by ID."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@router.get("/{document_id}/download")
async def download_document(document_id: str, db: Session = Depends(get_db)):
    """Download the document file."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    processor = DocumentProcessor(db)
    try:
        file_content = processor.get_document_file(document)
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if document.file_name.lower().endswith(".docx")
            else "application/pdf"
        )
        return StreamingResponse(
            io.BytesIO(file_content),
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{document.file_name}"'},
        )
    except Exception as e:
        logger.error("Failed to download document %s: %s", document_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to download document: {str(e)}")


@router.delete("/{document_id}")
async def delete_document(document_id: str, db: Session = Depends(get_db)):
    """Delete a document."""
    document = db.query(Document).filter(Document.id == document_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    processor = DocumentProcessor(db)
    try:
        processor.delete_document(document)
        return {"message": "Document deleted successfully"}
    except Exception as e:
        logger.error("Failed to delete document %s: %s", document_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to delete document: {str(e)}")
