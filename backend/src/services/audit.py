"""Audit trail service (objective O5: complete audit trail for every decision).

Every state-changing operation writes one append-only row: which entity was
touched, by whom, what changed and when. Auditing must never break the
business operation it describes, so failures are logged and swallowed.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from src.models.audit import AuditLog

logger = logging.getLogger(__name__)


def record(
    db: Session,
    *,
    workspace_id: str,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str = "system",
    actor_role: Optional[str] = None,
    payload: Optional[dict] = None,
    trace_id: Optional[str] = None,
) -> Optional[AuditLog]:
    """Append an audit entry and commit.

    Returns the persisted AuditLog, or None if the write failed (the error is
    logged; the caller operation is never rolled back by an audit failure).
    """
    try:
        entry = AuditLog(
            workspace_id=workspace_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor=actor,
            actor_role=actor_role,
            payload=_json_safe(payload),
            trace_id=trace_id,
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry
    except Exception as exc:  # pragma: no cover - auditing must not break the flow
        db.rollback()
        logger.warning("Failed to write audit log (%s/%s): %s", entity_type, action, exc)
        return None


def _json_safe(payload: Any) -> Any:
    """Make a payload JSON-serialisable (decimals, dates, enums)."""
    if payload is None:
        return None
    if isinstance(payload, dict):
        return {str(k): _json_safe(v) for k, v in payload.items()}
    if isinstance(payload, (list, tuple, set)):
        return [_json_safe(v) for v in payload]
    if isinstance(payload, (str, int, float, bool)):
        return payload
    if hasattr(payload, "value"):  # enum
        return payload.value
    if hasattr(payload, "isoformat"):  # datetime / date
        return payload.isoformat()
    return str(payload)
