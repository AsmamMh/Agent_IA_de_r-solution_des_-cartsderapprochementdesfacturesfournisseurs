from datetime import datetime
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Numeric, JSON, Enum as SQLEnum
from sqlalchemy.orm import relationship
import uuid
import enum

from src.core.database import Base


class DecisionAction(str, enum.Enum):
    """The decision vocabulary required by O2 of the subject sheet."""

    PAY = "pay"                          # pay the invoice as billed
    PAY_PARTIALLY = "pay_partially"      # pay only what was received
    REQUEST_CORRECTION = "request_correction"  # ask the vendor for a corrected invoice
    ESCALATE = "escalate"                # human/buyer arbitration


class DecisionStatus(str, enum.Enum):
    PROPOSED = "proposed"        # proposed by the agent, not yet reviewed
    VALIDATED = "validated"      # approved by a human
    REJECTED = "rejected"        # rejected by a human
    SUPERSEDED = "superseded"    # replaced by a newer decision
    AUTO_APPROVED = "auto_approved"  # auto-approved by the rules engine (no exception)


class ValidationAction(str, enum.Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    MODIFIED = "modified"    # human kept a different action or amount


class Decision(Base):
    """A proposed resolution for a reconciliation, produced by the AI agent."""

    __tablename__ = "decisions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)
    reconciliation_id = Column(
        String, ForeignKey("reconciliations.id", ondelete="CASCADE"), nullable=False
    )

    action = Column(SQLEnum(DecisionAction), nullable=False)
    rationale = Column(String)                    # why this action - the explanation (O2)
    proposed_amount = Column(Numeric(12, 2))      # what the agent proposes to pay
    invoiced_amount = Column(Numeric(12, 2))
    confidence = Column(Numeric(4, 3))            # 0.000 - 1.000

    status = Column(SQLEnum(DecisionStatus), default=DecisionStatus.PROPOSED)

    # Provenance / cost accounting (O4 + Langfuse)
    model = Column(String)
    prompt_version = Column(String)
    tokens_in = Column(Integer, default=0)
    tokens_out = Column(Integer, default=0)
    cost_usd = Column(Numeric(10, 6), default=0)
    latency_ms = Column(Integer, default=0)
    trace_id = Column(String)                     # Langfuse trace id
    rationale_steps = Column(JSON)                # agent's reasoning trace / tool calls

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    reconciliation = relationship("Reconciliation", back_populates="decisions")
    validations = relationship(
        "Validation", back_populates="decision", cascade="all, delete-orphan",
        order_by="Validation.created_at.desc()",
    )


class Validation(Base):
    """Human validation of a proposed decision (O2 - validée par un humain)."""

    __tablename__ = "validations"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    decision_id = Column(String, ForeignKey("decisions.id", ondelete="CASCADE"), nullable=False)
    workspace_id = Column(String, ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)

    action = Column(SQLEnum(ValidationAction), nullable=False)
    final_action = Column(SQLEnum(DecisionAction))   # set when the human overrides
    final_amount = Column(Numeric(12, 2))
    comment = Column(String)

    validator = Column(String)          # identity of the reviewer
    validator_role = Column(String)      # e.g. "achats", "réception", "finance"

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    decision = relationship("Decision", back_populates="validations")
