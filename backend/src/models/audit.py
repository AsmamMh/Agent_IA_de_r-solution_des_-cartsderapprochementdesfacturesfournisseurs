from datetime import datetime
from sqlalchemy import Column, String, DateTime, JSON
import uuid

from src.core.database import Base


class AuditLog(Base):
    """Append-only audit trail (O5).

    Every state-changing operation on a document, a reconciliation, a decision
    or a validation writes one row here: which entity was touched, by whom,
    what changed, and when.
    """

    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # No foreign key on purpose: the audit trail must outlive the workspace it
    # describes (the workspace id is kept as a plain reference).
    workspace_id = Column(String, nullable=False)

    entity_type = Column(String, nullable=False)   # document | reconciliation | decision | validation | ...
    entity_id = Column(String, nullable=False)
    action = Column(String, nullable=False)        # e.g. "reconciliation.created"

    actor = Column(String, default="system")       # user | agent | rules | system
    actor_role = Column(String)
    payload = Column(JSON)                         # before/after, details, justification
    trace_id = Column(String)                      # Langfuse trace id when actor == "agent"

    created_at = Column(DateTime, default=datetime.utcnow)
    # No `workspace` relationship: without a foreign key there is no join
    # condition. The workspace is reached by its id, which is enough for the
    # trail and keeps it independent from the workspace lifecycle.
