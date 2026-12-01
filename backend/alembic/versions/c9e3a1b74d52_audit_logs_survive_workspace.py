"""audit trail survives the deletion of its workspace

Revision ID: c9e3a1b74d52
Revises: b7c1e4a9d210
Create Date: 2026-11-28

Objectif O5 (piste d'audit complete) : le journal d'audit doit survivre a la
suppression du workspace qu'il decrit. La cle etrangere `audit_logs ->
workspaces` (ON DELETE CASCADE) est donc supprimee ; `workspace_id` reste une
reference simple (non nulle) vers l'identifiant du workspace supprime.

Cette modification permet aussi a `DELETE /api/workspaces/{id}` de reussir :
la suppression du workspace ne peut plus entrainer l'effacement de la piste
d'audit.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "c9e3a1b74d52"
down_revision: Union[str, None] = "b7c1e4a9d210"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CONSTRAINT_NAME = "audit_logs_workspace_id_fkey"


def upgrade() -> None:
    op.drop_constraint(CONSTRAINT_NAME, "audit_logs", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        CONSTRAINT_NAME,
        "audit_logs",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
