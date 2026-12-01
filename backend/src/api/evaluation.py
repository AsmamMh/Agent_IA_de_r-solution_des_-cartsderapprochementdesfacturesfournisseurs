"""Evaluation endpoints: annotated dataset and comparative protocol (O3, O4)."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from src.core.config import settings
from src.core.database import get_db
from src.models.evaluation import (
    AnnotatedCase,
    EvaluationMode,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# backend/eval/cases/<case_key>/annotation.json
EVAL_CASES_DIR = Path(__file__).resolve().parents[2] / "eval" / "cases"


class AnnotatedCaseResponse(BaseModel):
    id: str
    case_key: str
    title: str
    scenario: str | None
    category: str | None
    purchase_order_path: str | None
    delivery_note_path: str | None
    invoice_path: str | None
    expected_decision: str
    expected_discrepancy_types: list | None
    expected_explanation: str | None
    expected_payable_amount: float | None
    notes: str | None

    class Config:
        from_attributes = True


class EvaluationResultResponse(BaseModel):
    id: str
    annotated_case_id: str
    predicted_decision: str | None
    expected_decision: str | None
    decision_correct: bool
    detected_discrepancy_types: list | None
    expected_discrepancy_types: list | None
    discrepancy_recall: float | None
    discrepancy_precision: float | None
    approved: bool
    false_approval: bool
    requires_human: bool
    escalated: bool
    explanation: str | None
    proposed_amount: float | None
    expected_payable_amount: float | None
    cost_usd: float | None
    latency_ms: int
    error: str | None

    class Config:
        from_attributes = True


class EvaluationRunResponse(BaseModel):
    id: str
    name: str
    mode: str
    model: str | None
    prompt_version: str | None
    tolerances: dict | None
    dataset_version: str | None
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    total_cases: int
    correct_decisions: int
    false_approvals: int
    human_intervention_cases: int
    total_cost_usd: float | None
    total_latency_ms: int
    metrics: dict | None
    error: str | None
    created_at: datetime

    @field_serializer("started_at", "finished_at", "created_at")
    def serialize_datetime(self, dt: datetime) -> str:
        return dt.isoformat() if dt else None

    @field_serializer("mode", "status")
    def serialize_enum(self, v) -> str:
        return getattr(v, "name", v) if v is not None else None

    class Config:
        from_attributes = True


class EvaluationRunDetail(EvaluationRunResponse):
    results: List[EvaluationResultResponse] = []


class RunRequest(BaseModel):
    mode: EvaluationMode
    name: Optional[str] = None
    model: Optional[str] = None


def _seed_cases(db: Session) -> int:
    """Load the annotated dataset from disk into the database."""
    if not EVAL_CASES_DIR.exists():
        return 0

    created = 0
    for annotation_path in sorted(EVAL_CASES_DIR.glob("*/annotation.json")):
        try:
            payload = json.loads(annotation_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Skipping invalid annotation %s: %s", annotation_path, exc)
            continue

        case_key = payload.get("case_key") or annotation_path.parent.name
        existing = db.query(AnnotatedCase).filter(AnnotatedCase.case_key == case_key).first()
        if existing:
            continue

        case = AnnotatedCase(
            case_key=case_key,
            title=payload.get("title", case_key),
            scenario=payload.get("scenario"),
            category=payload.get("category"),
            purchase_order_path=payload.get("purchase_order_path"),
            delivery_note_path=payload.get("delivery_note_path"),
            invoice_path=payload.get("invoice_path"),
            expected_decision=payload.get("expected_decision", "escalate"),
            expected_discrepancy_types=payload.get("expected_discrepancy_types", []),
            expected_explanation=payload.get("expected_explanation"),
            expected_payable_amount=payload.get("expected_payable_amount"),
            notes=payload.get("notes"),
        )
        db.add(case)
        created += 1

    if created:
        db.commit()
    return created


@router.get("/cases", response_model=List[AnnotatedCaseResponse])
async def list_cases(db: Session = Depends(get_db)):
    """List the annotated evaluation cases (objective O3)."""
    _seed_cases(db)
    return db.query(AnnotatedCase).order_by(AnnotatedCase.case_key).all()


@router.post("/cases/seed")
async def seed_cases(db: Session = Depends(get_db)):
    """Seed the annotated dataset from backend/eval/cases."""
    created = _seed_cases(db)
    return {"created": created, "total": db.query(AnnotatedCase).count()}


@router.get("/runs", response_model=List[EvaluationRunResponse])
async def list_runs(db: Session = Depends(get_db)):
    """List the evaluation campaigns."""
    return db.query(EvaluationRun).order_by(EvaluationRun.created_at.desc()).all()


@router.post("/runs", response_model=EvaluationRunDetail)
async def create_run(payload: RunRequest, db: Session = Depends(get_db)):
    """Run the evaluation protocol in the requested arm."""
    _seed_cases(db)
    cases = db.query(AnnotatedCase).order_by(AnnotatedCase.case_key).all()
    if not cases:
        raise HTTPException(status_code=404, detail="No annotated cases available")

    try:
        from src.services.evaluation.runner import EvaluationRunner
    except Exception as exc:
        logger.error("Evaluation runner unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=f"Evaluation runner unavailable: {exc}")

    name = payload.name or f"{payload.mode.value} - {settings.PROMPT_VERSION}"
    try:
        runner = EvaluationRunner(
            db,
            mode=payload.mode.value,
            model=payload.model or settings.LLM_MODEL,
            tolerances=settings.tolerances,
        )
        run = runner.run(cases)
    except Exception as exc:
        logger.error("Evaluation run failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Evaluation run failed: {exc}")

    db.refresh(run)
    return run


@router.get("/runs/{run_id}", response_model=EvaluationRunDetail)
async def get_run(run_id: str, db: Session = Depends(get_db)):
    """Get an evaluation campaign with its per-case results."""
    run = db.query(EvaluationRun).filter(EvaluationRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    return run


@router.get("/compare")
async def compare_runs(rules_run_id: str, agent_run_id: str, db: Session = Depends(get_db)):
    """Compare the two arms: rules alone vs rules + agent (objective O4)."""
    rules_run = db.query(EvaluationRun).filter(EvaluationRun.id == rules_run_id).first()
    agent_run = db.query(EvaluationRun).filter(EvaluationRun.id == agent_run_id).first()
    if not rules_run or not agent_run:
        raise HTTPException(status_code=404, detail="Both runs must exist")

    try:
        from src.services.evaluation.metrics import compare_runs as compare_metrics
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Comparison unavailable: {exc}")

    return {
        "rules_only": rules_run.metrics or {},
        "rules_plus_agent": agent_run.metrics or {},
        "gain": compare_metrics(rules_run.metrics or {}, agent_run.metrics or {}),
    }
