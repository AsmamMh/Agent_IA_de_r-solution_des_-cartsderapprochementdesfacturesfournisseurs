"""Decision review queue and human validation (objective O2)."""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.models.decision import (
    Decision,
    DecisionAction,
    DecisionStatus,
    Validation,
    ValidationAction,
)
from src.services import audit

router = APIRouter()


class ValidationResponse(BaseModel):
    id: str
    decision_id: str
    action: str
    final_action: str | None
    final_amount: Decimal | None
    comment: str | None
    validator: str | None
    validator_role: str | None
    created_at: datetime

    @field_serializer("created_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    @field_serializer("action", "final_action")
    def serialize_enum(self, v) -> str:
        return getattr(v, "name", v) if v is not None else None

    class Config:
        from_attributes = True


class DecisionResponse(BaseModel):
    id: str
    reconciliation_id: str
    workspace_id: str
    action: str
    rationale: str | None
    proposed_amount: Decimal | None
    invoiced_amount: Decimal | None
    confidence: Decimal | None
    status: str
    model: str | None
    prompt_version: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal | None
    latency_ms: int
    trace_id: str | None
    rationale_steps: list | None
    created_at: datetime
    validations: List[ValidationResponse] = []

    @field_serializer("created_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    @field_serializer("action", "status")
    def serialize_enum(self, v) -> str:
        return getattr(v, "name", v) if v is not None else None

    class Config:
        from_attributes = True


class ValidationCreate(BaseModel):
    action: ValidationAction
    final_action: Optional[DecisionAction] = None
    final_amount: Optional[Decimal] = None
    comment: Optional[str] = None
    validator: str = "utilisateur"
    validator_role: Optional[str] = None


@router.get("", response_model=List[DecisionResponse])
async def list_decisions(
    workspace_id: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
):
    """List the proposed decisions (the human review queue)."""
    query = db.query(Decision)
    if workspace_id:
        query = query.filter(Decision.workspace_id == workspace_id)
    if status:
        query = query.filter(Decision.status == DecisionStatus[status.upper()])
    return query.order_by(Decision.created_at.desc()).all()


@router.get("/{decision_id}", response_model=DecisionResponse)
async def get_decision(decision_id: str, db: Session = Depends(get_db)):
    """Get a decision with its validations."""
    decision = db.query(Decision).filter(Decision.id == decision_id).first()
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found")
    return decision


@router.post("/{decision_id}/validate", response_model=DecisionResponse)
async def validate_decision(
    decision_id: str, payload: ValidationCreate, db: Session = Depends(get_db)
):
    """Validate (or reject / modify) a proposed decision. This is the human
    validation step required by objective O2."""
    decision = db.query(Decision).filter(Decision.id == decision_id).first()
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found")
    if decision.status not in (DecisionStatus.PROPOSED,):
        raise HTTPException(
            status_code=409,
            detail=f"Decision is already {decision.status.value.lower()} and cannot be validated again",
        )

    final_action = payload.final_action or decision.action
    final_amount = payload.final_amount if payload.final_amount is not None else decision.proposed_amount

    validation = Validation(
        decision_id=decision.id,
        workspace_id=decision.workspace_id,
        action=payload.action,
        final_action=final_action,
        final_amount=final_amount,
        comment=payload.comment,
        validator=payload.validator,
        validator_role=payload.validator_role,
    )
    db.add(validation)

    if payload.action == ValidationAction.APPROVED:
        decision.status = DecisionStatus.VALIDATED
    elif payload.action == ValidationAction.REJECTED:
        decision.status = DecisionStatus.REJECTED
    else:  # MODIFIED
        decision.status = DecisionStatus.VALIDATED
        decision.action = final_action
        decision.proposed_amount = final_amount

    db.commit()
    db.refresh(decision)

    audit.record(
        db,
        workspace_id=decision.workspace_id,
        entity_type="decision",
        entity_id=decision.id,
        action=f"decision.{payload.action.value.lower()}",
        actor="user",
        actor_role=payload.validator_role,
        payload={
            "reconciliation_id": decision.reconciliation_id,
            "proposed_action": decision.action.value,
            "final_action": final_action.value,
            "final_amount": str(final_amount),
            "comment": payload.comment,
            "validator": payload.validator,
        },
    )

    return decision
