from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Numeric, JSON, Boolean, Enum as SQLEnum
from sqlalchemy.orm import relationship
import uuid
import enum

from src.core.database import Base


class EvaluationMode(str, enum.Enum):
    """The two arms compared in the evaluation report (O4)."""

    RULES_ONLY = "rules_only"            # reference baseline: classic ERP rules
    RULES_PLUS_AGENT = "rules_plus_agent"  # rules + AI agent decision


class EvaluationRunStatus(str, enum.Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AnnotatedCase(Base):
    """A hand-annotated exception case - the evaluation dataset (O3).

    `expected_decision` is the ground truth a human agreed on, and
    `expected_discrepancy_types` lists the écarts the case is meant to contain.
    """

    __tablename__ = "annotated_cases"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    case_key = Column(String, nullable=False, unique=True)   # e.g. "partial-delivery"
    title = Column(String, nullable=False)
    scenario = Column(String)                                # free-text description
    category = Column(String)                                # e.g. "quantity", "price", "extra_item"

    # Source documents (paths relative to backend/eval/cases/<case_key>/)
    purchase_order_path = Column(String)
    delivery_note_path = Column(String)
    invoice_path = Column(String)

    # Ground truth
    expected_decision = Column(String, nullable=False)       # pay | pay_partially | request_correction | escalate
    expected_discrepancy_types = Column(JSON, default=list)
    expected_explanation = Column(String)                    # reference justification
    expected_payable_amount = Column(Numeric(12, 2))
    notes = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    results = relationship("EvaluationResult", back_populates="annotated_case")


class EvaluationRun(Base):
    """One execution of the evaluation protocol."""

    __tablename__ = "evaluation_runs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)
    mode = Column(SQLEnum(EvaluationMode), nullable=False)

    model = Column(String)
    prompt_version = Column(String)
    tolerances = Column(JSON)            # tolerance config used for the run
    dataset_version = Column(String)

    status = Column(SQLEnum(EvaluationRunStatus), default=EvaluationRunStatus.RUNNING)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)

    total_cases = Column(Integer, default=0)
    correct_decisions = Column(Integer, default=0)
    false_approvals = Column(Integer, default=0)
    human_intervention_cases = Column(Integer, default=0)
    total_cost_usd = Column(Numeric(12, 6), default=0)
    total_latency_ms = Column(Integer, default=0)

    metrics = Column(JSON)               # full metric snapshot
    error = Column(String)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    results = relationship(
        "EvaluationResult", back_populates="run", cascade="all, delete-orphan",
        order_by="EvaluationResult.created_at",
    )


class EvaluationResult(Base):
    """Per-case outcome of an evaluation run."""

    __tablename__ = "evaluation_results"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    run_id = Column(String, ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False)
    annotated_case_id = Column(
        String, ForeignKey("annotated_cases.id", ondelete="CASCADE"), nullable=False
    )

    predicted_decision = Column(String)
    expected_decision = Column(String)
    decision_correct = Column(Boolean, default=False)

    detected_discrepancy_types = Column(JSON, default=list)
    expected_discrepancy_types = Column(JSON, default=list)
    discrepancy_recall = Column(Numeric(4, 3))
    discrepancy_precision = Column(Numeric(4, 3))

    # An "approval" is a decision that releases money without escalation.
    approved = Column(Boolean, default=False)
    false_approval = Column(Boolean, default=False)   # approved when it should not be
    requires_human = Column(Boolean, default=False)
    escalated = Column(Boolean, default=False)

    explanation = Column(String)
    proposed_amount = Column(Numeric(12, 2))
    expected_payable_amount = Column(Numeric(12, 2))

    cost_usd = Column(Numeric(10, 6), default=0)
    latency_ms = Column(Integer, default=0)
    tokens_in = Column(Integer, default=0)
    tokens_out = Column(Integer, default=0)
    trace_id = Column(String)

    error = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

    run = relationship("EvaluationRun", back_populates="results")
    annotated_case = relationship("AnnotatedCase", back_populates="results")
