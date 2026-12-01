from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete
from sqlalchemy.orm import Session
from pydantic import BaseModel, field_serializer
from typing import List
from datetime import datetime

from src.core.database import get_db
from src.models.workspace import Workspace
from src.models.document import Document
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.invoice import Invoice, InvoiceLine
from src.models.reconciliation import Reconciliation, ReconciliationLine, Discrepancy
from src.models.decision import Decision, Validation
from src.services import audit

router = APIRouter()


class WorkspaceCreate(BaseModel):
    name: str
    is_temporary: bool = True


class WorkspaceResponse(BaseModel):
    id: str
    name: str
    is_temporary: bool
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


@router.post("", response_model=WorkspaceResponse)
async def create_workspace(workspace: WorkspaceCreate, db: Session = Depends(get_db)):
    """Create a new workspace."""
    db_workspace = Workspace(name=workspace.name, is_temporary=workspace.is_temporary)
    db.add(db_workspace)
    db.commit()
    db.refresh(db_workspace)

    audit.record(
        db,
        workspace_id=db_workspace.id,
        entity_type="workspace",
        entity_id=db_workspace.id,
        action="workspace.created",
        actor="user",
        payload={"name": db_workspace.name},
    )
    return db_workspace


@router.get("", response_model=List[WorkspaceResponse])
async def list_workspaces(db: Session = Depends(get_db)):
    """List all workspaces."""
    return db.query(Workspace).all()


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
async def get_workspace(workspace_id: str, db: Session = Depends(get_db)):
    """Get a workspace by ID."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return workspace


@router.delete("/{workspace_id}")
async def delete_workspace(workspace_id: str, db: Session = Depends(get_db)):
    """Delete a workspace and all associated data."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise HTTPException(status_code=404, detail="Workspace not found")

    try:
        deleted = {
            "documents": db.query(Document).filter(Document.workspace_id == workspace_id).count(),
            "reconciliations": db.query(Reconciliation).filter(
                Reconciliation.workspace_id == workspace_id
            ).count(),
            "decisions": db.query(Decision).filter(Decision.workspace_id == workspace_id).count(),
        }

        # Children first: SQLAlchemy cascades would handle most of it, but the
        # audit trail must survive the workspace deletion.
        # (The audit logs reference the workspace by its id only — there is no
        # foreign key — precisely so that the trail outlives the workspace.)
        reconciliation_ids = [
            row[0]
            for row in db.query(Reconciliation.id)
            .filter(Reconciliation.workspace_id == workspace_id)
            .all()
        ]
        if reconciliation_ids:
            for model in (Discrepancy, ReconciliationLine):
                db.query(model).filter(
                    model.reconciliation_id.in_(reconciliation_ids)
                ).delete(synchronize_session=False)
        db.query(Reconciliation).filter(
            Reconciliation.workspace_id == workspace_id
        ).delete(synchronize_session=False)

        for model in (Validation, Decision):
            db.query(model).filter(model.workspace_id == workspace_id).delete(
                synchronize_session=False
            )

        # The line tables have no workspace_id: their lines are reached through
        # the header ids of the workspace.
        for line_model, header_model, header_fk in (
            (PurchaseOrderLine, PurchaseOrder, "purchase_order_id"),
            (DeliveryNoteLine, DeliveryNote, "delivery_note_id"),
            (InvoiceLine, Invoice, "invoice_id"),
        ):
            header_ids = [
                row[0]
                for row in db.query(header_model.id)
                .filter(header_model.workspace_id == workspace_id)
                .all()
            ]
            if header_ids:
                db.query(line_model).filter(
                    getattr(line_model, header_fk).in_(header_ids)
                ).delete(synchronize_session=False)

        for model in (PurchaseOrder, DeliveryNote, Invoice):
            db.query(model).filter(model.workspace_id == workspace_id).delete(
                synchronize_session=False
            )

        db.query(Document).filter(Document.workspace_id == workspace_id).delete(
            synchronize_session=False
        )
        db.delete(workspace)
        db.commit()

        return {
            "message": "Workspace deleted successfully",
            **deleted,
        }
    except Exception as e:
        db.rollback()
        logger_msg = f"Failed to delete workspace {workspace_id}: {e}"
        raise HTTPException(status_code=500, detail=logger_msg)
