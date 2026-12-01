"""Reconciliation endpoints: three-way matching, line-by-line results, agent run."""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from src.core.database import get_db
from src.core.config import settings
from src.models.decision import Decision, DecisionAction, DecisionStatus
from src.models.reconciliation import (
    Reconciliation,
    ReconciliationLine,
    Discrepancy,
    DiscrepancyType,
    DiscrepancySeverity,
)
from src.services import audit
from src.services.agent import AgentOutcome, AgentRunner
from src.services.llm.client import LLMNotConfiguredError
from src.services.reconciliation import reconcile_workspace

router = APIRouter()


class ReconciliationLineResponse(BaseModel):
    id: str
    line_number: int
    item_number: str | None
    description: str | None
    po_quantity: Decimal | None
    delivered_quantity: Decimal | None
    invoiced_quantity: Decimal | None
    po_unit_price: Decimal | None
    invoice_unit_price: Decimal | None
    po_line_total: Decimal | None
    delivered_line_total: Decimal | None
    invoice_line_total: Decimal | None
    quantity_variance: Decimal | None
    price_variance: Decimal | None
    amount_variance: Decimal | None
    status: str | None
    currency_code: str | None

    class Config:
        from_attributes = True


class DiscrepancyResponse(BaseModel):
    id: str
    reconciliation_line_id: str | None
    type: str
    severity: str
    item_number: str | None
    description: str | None
    message: str | None
    po_value: dict | None
    invoice_value: dict | None
    delivery_value: dict | None
    detected_by: str | None

    class Config:
        from_attributes = True


class ReconciliationResponse(BaseModel):
    id: str
    workspace_id: str
    purchase_order_id: str | None
    delivery_note_id: str | None
    invoice_id: str | None
    status: str
    matched_by: str
    match_confidence: dict | None
    total_po_amount: Decimal | None
    total_delivery_amount: Decimal | None
    total_invoice_amount: Decimal | None
    total_difference: Decimal | None
    created_at: datetime
    updated_at: datetime
    lines: List[ReconciliationLineResponse] = []
    discrepancies: List[DiscrepancyResponse] = []

    @field_serializer("created_at", "updated_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    @field_serializer("status", "matched_by")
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

    @field_serializer("created_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    @field_serializer("action", "status")
    def serialize_enum(self, v) -> str:
        return getattr(v, "name", v) if v is not None else None

    class Config:
        from_attributes = True


@router.post("/workspace/{workspace_id}", response_model=List[ReconciliationResponse])
async def run_reconciliation(workspace_id: str, db: Session = Depends(get_db)):
    """Run the rule engine on a workspace and persist the reconciliations."""
    try:
        results = reconcile_workspace(db, workspace_id)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Reconciliation failed: {str(e)}")
    return results


@router.get("/workspace/{workspace_id}", response_model=List[ReconciliationResponse])
async def list_reconciliations(workspace_id: str, db: Session = Depends(get_db)):
    """List the reconciliations of a workspace."""
    return (
        db.query(Reconciliation)
        .filter(Reconciliation.workspace_id == workspace_id)
        .order_by(Reconciliation.created_at.desc())
        .all()
    )


@router.get("/{reconciliation_id}", response_model=ReconciliationResponse)
async def get_reconciliation(reconciliation_id: str, db: Session = Depends(get_db)):
    """Get a reconciliation with its lines and discrepancies."""
    reconciliation = (
        db.query(Reconciliation).filter(Reconciliation.id == reconciliation_id).first()
    )
    if not reconciliation:
        raise HTTPException(status_code=404, detail="Reconciliation not found")
    return reconciliation


@router.post("/{reconciliation_id}/agent", response_model=DecisionResponse)
async def run_agent(reconciliation_id: str, db: Session = Depends(get_db)):
    """Run the AI agent on a reconciliation: it explains each écart and proposes
    a decision, which a human then validates."""
    reconciliation = (
        db.query(Reconciliation).filter(Reconciliation.id == reconciliation_id).first()
    )
    if not reconciliation:
        raise HTTPException(status_code=404, detail="Reconciliation not found")

    runner = AgentRunner(db)
    try:
        outcome: AgentOutcome = runner.run(reconciliation)
    except LLMNotConfiguredError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent run failed: {str(e)}")

    decision = Decision(
        workspace_id=reconciliation.workspace_id,
        reconciliation_id=reconciliation.id,
        action=DecisionAction[outcome.action.upper()],
        rationale=outcome.rationale,
        proposed_amount=outcome.proposed_amount,
        invoiced_amount=reconciliation.total_invoice_amount,
        confidence=outcome.confidence,
        status=DecisionStatus.PROPOSED,
        model=outcome.model,
        prompt_version=settings.PROMPT_VERSION,
        tokens_in=outcome.tokens_in,
        tokens_out=outcome.tokens_out,
        cost_usd=outcome.cost_usd,
        latency_ms=outcome.latency_ms,
        trace_id=outcome.trace_id,
        rationale_steps=outcome.steps,
    )
    db.add(decision)
    db.commit()
    db.refresh(decision)

    reconciliation.status = reconciliation.status.__class__.RESOLVED
    db.commit()

    audit.record(
        db,
        workspace_id=reconciliation.workspace_id,
        entity_type="decision",
        entity_id=decision.id,
        action="decision.proposed",
        actor="agent",
        payload={
            "reconciliation_id": reconciliation.id,
            "action": decision.action.value,
            "proposed_amount": str(outcome.proposed_amount),
            "confidence": outcome.confidence,
            "requires_human": outcome.requires_human,
        },
        trace_id=outcome.trace_id,
    )

    return decision
