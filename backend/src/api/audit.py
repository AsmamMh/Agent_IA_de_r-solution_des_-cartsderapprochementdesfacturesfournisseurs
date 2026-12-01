"""Audit trail endpoints (objective O5)."""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.models.audit import AuditLog

router = APIRouter()


class AuditLogResponse(BaseModel):
    id: str
    workspace_id: str
    entity_type: str
    entity_id: str
    action: str
    actor: str | None
    actor_role: str | None
    payload: dict | None
    trace_id: str | None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    class Config:
        from_attributes = True


@router.get("", response_model=List[AuditLogResponse])
async def list_audit_logs(
    workspace_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
):
    """List the audit trail, most recent first."""
    query = db.query(AuditLog)
    if workspace_id:
        query = query.filter(AuditLog.workspace_id == workspace_id)
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.filter(AuditLog.entity_id == entity_id)
    return query.order_by(AuditLog.created_at.desc()).limit(min(limit, 1000)).all()
