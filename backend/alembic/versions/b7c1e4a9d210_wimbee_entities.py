"""wimbee entities: BL, invoice, reconciliation lines, decisions, audit, evaluation

Revision ID: b7c1e4a9d210
Revises: af5c77765af1
Create Date: 2026-11-28

Aligns the data model with the subject sheet (fiche sujet PFE - Wimbee):
  - BL (bon de livraison) becomes a first-class entity, not a document-type flag
  - business documents get their own header + line tables
  - line-by-line reconciliation (reconciliation_lines) is the core artifact (O1)
  - decisions / validations / audit_logs back the agent and the audit trail (O2, O5)
  - annotated_cases / evaluation_runs / evaluation_results back the evaluation protocol (O3, O4)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'b7c1e4a9d210'
down_revision: Union[str, None] = 'af5c77765af1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Bon de commande (BC)
    # ------------------------------------------------------------------
    op.create_table(
        'purchase_orders',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('number', sa.String(), nullable=False),
        sa.Column('vendor_name', sa.String(), nullable=True),
        sa.Column('vendor_address', sa.String(), nullable=True),
        sa.Column('date', sa.DateTime(), nullable=True),
        sa.Column('currency_code', sa.String(), nullable=True),
        sa.Column('subtotal', sa.Numeric(12, 2), nullable=True),
        sa.Column('tax_rate', sa.Numeric(5, 2), nullable=True),
        sa.Column('tax_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('document_id'),
    )
    op.create_table(
        'purchase_order_lines',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('purchase_order_id', sa.String(), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('item_number', sa.String(), nullable=True),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('unit_price', sa.Numeric(12, 4), nullable=True),
        sa.Column('line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Bon de livraison (BL) - entité propre
    # ------------------------------------------------------------------
    op.create_table(
        'delivery_notes',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('number', sa.String(), nullable=False),
        sa.Column('vendor_name', sa.String(), nullable=True),
        sa.Column('date', sa.DateTime(), nullable=True),
        sa.Column('delivery_date', sa.DateTime(), nullable=True),
        sa.Column('currency_code', sa.String(), nullable=True),
        sa.Column('total_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('po_reference', sa.String(), nullable=True),
        sa.Column('received_by', sa.String(), nullable=True),
        sa.Column('carrier', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('document_id'),
    )
    op.create_table(
        'delivery_note_lines',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('delivery_note_id', sa.String(), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('item_number', sa.String(), nullable=True),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('unit_price', sa.Numeric(12, 4), nullable=True),
        sa.Column('line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['delivery_note_id'], ['delivery_notes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Facture
    # ------------------------------------------------------------------
    op.create_table(
        'invoices',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('document_id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('number', sa.String(), nullable=False),
        sa.Column('vendor_name', sa.String(), nullable=True),
        sa.Column('vendor_address', sa.String(), nullable=True),
        sa.Column('date', sa.DateTime(), nullable=True),
        sa.Column('due_date', sa.DateTime(), nullable=True),
        sa.Column('currency_code', sa.String(), nullable=True),
        sa.Column('subtotal', sa.Numeric(12, 2), nullable=True),
        sa.Column('tax_rate', sa.Numeric(5, 2), nullable=True),
        sa.Column('tax_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('po_reference', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('document_id'),
    )
    op.create_table(
        'invoice_lines',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('invoice_id', sa.String(), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('item_number', sa.String(), nullable=True),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('unit_price', sa.Numeric(12, 4), nullable=True),
        sa.Column('line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Rapprochement + lignes de rapprochement + écarts
    # ------------------------------------------------------------------
    op.create_table(
        'reconciliations',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('purchase_order_id', sa.String(), nullable=True),
        sa.Column('delivery_note_id', sa.String(), nullable=True),
        sa.Column('invoice_id', sa.String(), nullable=True),
        sa.Column(
            'status',
            sa.Enum('PENDING', 'MATCHED', 'DISCREPANCY', 'RESOLVED', name='reconciliationstatus'),
            nullable=True,
        ),
        sa.Column(
            'matched_by',
            sa.Enum('PO_NUMBER', 'VENDOR_NAME', 'MANUAL', name='matchmethod'),
            nullable=True,
        ),
        sa.Column('match_confidence', sa.JSON(), nullable=True),
        sa.Column('total_po_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_delivery_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_invoice_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_difference', sa.Numeric(12, 2), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['delivery_note_id'], ['delivery_notes.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'reconciliation_lines',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('reconciliation_id', sa.String(), nullable=False),
        sa.Column('line_number', sa.Integer(), nullable=False),
        sa.Column('purchase_order_line_id', sa.String(), nullable=True),
        sa.Column('delivery_note_line_id', sa.String(), nullable=True),
        sa.Column('invoice_line_id', sa.String(), nullable=True),
        sa.Column('item_number', sa.String(), nullable=True),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('po_quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('delivered_quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('invoiced_quantity', sa.Numeric(12, 3), nullable=True),
        sa.Column('po_unit_price', sa.Numeric(12, 4), nullable=True),
        sa.Column('invoice_unit_price', sa.Numeric(12, 4), nullable=True),
        sa.Column('po_line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('delivered_line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('invoice_line_total', sa.Numeric(12, 2), nullable=True),
        sa.Column('quantity_variance', sa.Numeric(12, 3), nullable=True),
        sa.Column('price_variance', sa.Numeric(12, 4), nullable=True),
        sa.Column('amount_variance', sa.Numeric(12, 2), nullable=True),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('currency_code', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['reconciliation_id'], ['reconciliations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['purchase_order_line_id'], ['purchase_order_lines.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['delivery_note_line_id'], ['delivery_note_lines.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['invoice_line_id'], ['invoice_lines.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'discrepancies',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('reconciliation_id', sa.String(), nullable=False),
        sa.Column('reconciliation_line_id', sa.String(), nullable=True),
        sa.Column(
            'type',
            sa.Enum(
                'QUANTITY_MISMATCH', 'PRICE_CHANGE', 'MISSING_ITEM', 'EXTRA_ITEM',
                'UNDELIVERED_ITEM', 'PARTIAL_DELIVERY', 'TAX_MISMATCH',
                'CURRENCY_MISMATCH', 'UNEXPECTED_FEE', 'MISSING_DELIVERY_NOTE',
                'AMOUNT_MISMATCH',
                name='discrepancytype',
            ),
            nullable=False,
        ),
        sa.Column(
            'severity',
            sa.Enum('LOW', 'MEDIUM', 'HIGH', 'CRITICAL', name='discrepancyseverity'),
            nullable=True,
        ),
        sa.Column('item_number', sa.String(), nullable=True),
        sa.Column('description', sa.String(), nullable=True),
        sa.Column('message', sa.String(), nullable=True),
        sa.Column('po_value', sa.JSON(), nullable=True),
        sa.Column('invoice_value', sa.JSON(), nullable=True),
        sa.Column('delivery_value', sa.JSON(), nullable=True),
        sa.Column('detected_by', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['reconciliation_id'], ['reconciliations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reconciliation_line_id'], ['reconciliation_lines.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Décisions + validation humaine + piste d'audit
    # ------------------------------------------------------------------
    op.create_table(
        'decisions',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('reconciliation_id', sa.String(), nullable=False),
        sa.Column(
            'action',
            sa.Enum('PAY', 'PAY_PARTIALLY', 'REQUEST_CORRECTION', 'ESCALATE', name='decisionaction'),
            nullable=False,
        ),
        sa.Column('rationale', sa.String(), nullable=True),
        sa.Column('proposed_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('invoiced_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('confidence', sa.Numeric(4, 3), nullable=True),
        sa.Column(
            'status',
            sa.Enum('PROPOSED', 'VALIDATED', 'REJECTED', 'SUPERSEDED', 'AUTO_APPROVED', name='decisionstatus'),
            nullable=True,
        ),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('prompt_version', sa.String(), nullable=True),
        sa.Column('tokens_in', sa.Integer(), nullable=True),
        sa.Column('tokens_out', sa.Integer(), nullable=True),
        sa.Column('cost_usd', sa.Numeric(10, 6), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('trace_id', sa.String(), nullable=True),
        sa.Column('rationale_steps', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reconciliation_id'], ['reconciliations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'validations',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('decision_id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column(
            'action',
            sa.Enum('APPROVED', 'REJECTED', 'MODIFIED', name='validationaction'),
            nullable=False,
        ),
        sa.Column(
            'final_action',
            sa.Enum('PAY', 'PAY_PARTIALLY', 'REQUEST_CORRECTION', 'ESCALATE', name='decisionaction'),
            nullable=True,
        ),
        sa.Column('final_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('comment', sa.String(), nullable=True),
        sa.Column('validator', sa.String(), nullable=True),
        sa.Column('validator_role', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['decision_id'], ['decisions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'audit_logs',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=False),
        sa.Column('entity_type', sa.String(), nullable=False),
        sa.Column('entity_id', sa.String(), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('actor', sa.String(), nullable=True),
        sa.Column('actor_role', sa.String(), nullable=True),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('trace_id', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Jeu de données annoté + protocole d'évaluation
    # ------------------------------------------------------------------
    op.create_table(
        'annotated_cases',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('case_key', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('scenario', sa.String(), nullable=True),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('purchase_order_path', sa.String(), nullable=True),
        sa.Column('delivery_note_path', sa.String(), nullable=True),
        sa.Column('invoice_path', sa.String(), nullable=True),
        sa.Column('expected_decision', sa.String(), nullable=False),
        sa.Column('expected_discrepancy_types', sa.JSON(), nullable=True),
        sa.Column('expected_explanation', sa.String(), nullable=True),
        sa.Column('expected_payable_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('notes', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('case_key'),
    )
    op.create_table(
        'evaluation_runs',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column(
            'mode',
            sa.Enum('RULES_ONLY', 'RULES_PLUS_AGENT', name='evaluationmode'),
            nullable=False,
        ),
        sa.Column('model', sa.String(), nullable=True),
        sa.Column('prompt_version', sa.String(), nullable=True),
        sa.Column('tolerances', sa.JSON(), nullable=True),
        sa.Column('dataset_version', sa.String(), nullable=True),
        sa.Column(
            'status',
            sa.Enum('RUNNING', 'COMPLETED', 'FAILED', name='evaluationrunstatus'),
            nullable=True,
        ),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('total_cases', sa.Integer(), nullable=True),
        sa.Column('correct_decisions', sa.Integer(), nullable=True),
        sa.Column('false_approvals', sa.Integer(), nullable=True),
        sa.Column('human_intervention_cases', sa.Integer(), nullable=True),
        sa.Column('total_cost_usd', sa.Numeric(12, 6), nullable=True),
        sa.Column('total_latency_ms', sa.Integer(), nullable=True),
        sa.Column('metrics', sa.JSON(), nullable=True),
        sa.Column('error', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'evaluation_results',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('run_id', sa.String(), nullable=False),
        sa.Column('annotated_case_id', sa.String(), nullable=False),
        sa.Column('predicted_decision', sa.String(), nullable=True),
        sa.Column('expected_decision', sa.String(), nullable=True),
        sa.Column('decision_correct', sa.Boolean(), nullable=True),
        sa.Column('detected_discrepancy_types', sa.JSON(), nullable=True),
        sa.Column('expected_discrepancy_types', sa.JSON(), nullable=True),
        sa.Column('discrepancy_recall', sa.Numeric(4, 3), nullable=True),
        sa.Column('discrepancy_precision', sa.Numeric(4, 3), nullable=True),
        sa.Column('approved', sa.Boolean(), nullable=True),
        sa.Column('false_approval', sa.Boolean(), nullable=True),
        sa.Column('requires_human', sa.Boolean(), nullable=True),
        sa.Column('escalated', sa.Boolean(), nullable=True),
        sa.Column('explanation', sa.String(), nullable=True),
        sa.Column('proposed_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('expected_payable_amount', sa.Numeric(12, 2), nullable=True),
        sa.Column('cost_usd', sa.Numeric(10, 6), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('tokens_in', sa.Integer(), nullable=True),
        sa.Column('tokens_out', sa.Integer(), nullable=True),
        sa.Column('trace_id', sa.String(), nullable=True),
        sa.Column('error', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['run_id'], ['evaluation_runs.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['annotated_case_id'], ['annotated_cases.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # Indexes
    # ------------------------------------------------------------------
    op.create_index('ix_purchase_orders_workspace_id', 'purchase_orders', ['workspace_id'])
    op.create_index('ix_purchase_order_lines_po_id', 'purchase_order_lines', ['purchase_order_id'])
    op.create_index('ix_delivery_notes_workspace_id', 'delivery_notes', ['workspace_id'])
    op.create_index('ix_delivery_note_lines_dn_id', 'delivery_note_lines', ['delivery_note_id'])
    op.create_index('ix_invoices_workspace_id', 'invoices', ['workspace_id'])
    op.create_index('ix_invoice_lines_invoice_id', 'invoice_lines', ['invoice_id'])
    op.create_index('ix_reconciliations_workspace_id', 'reconciliations', ['workspace_id'])
    op.create_index('ix_reconciliation_lines_reconciliation_id', 'reconciliation_lines', ['reconciliation_id'])
    op.create_index('ix_discrepancies_reconciliation_id', 'discrepancies', ['reconciliation_id'])
    op.create_index('ix_decisions_reconciliation_id', 'decisions', ['reconciliation_id'])
    op.create_index('ix_decisions_workspace_id', 'decisions', ['workspace_id'])
    op.create_index('ix_validations_decision_id', 'validations', ['decision_id'])
    op.create_index('ix_audit_logs_workspace_id', 'audit_logs', ['workspace_id'])
    op.create_index('ix_evaluation_results_run_id', 'evaluation_results', ['run_id'])

    # ------------------------------------------------------------------
    # Legacy matching_results is superseded by reconciliations
    # ------------------------------------------------------------------
    op.drop_table('matching_results')
    op.execute('DROP TYPE IF EXISTS matchingstatus')


def downgrade() -> None:
    op.create_table(
        'matching_results',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('workspace_id', sa.String(), nullable=True),
        sa.Column('po_document_id', sa.String(), nullable=True),
        sa.Column('invoice_document_id', sa.String(), nullable=True),
        sa.Column('delivery_note_document_id', sa.String(), nullable=True),
        sa.Column('match_confidence', sa.String(), nullable=True),
        sa.Column('matched_by', sa.String(), nullable=True),
        sa.Column('total_po_amount', sa.String(), nullable=True),
        sa.Column('total_invoice_amount', sa.String(), nullable=True),
        sa.Column('total_delivery_amount', sa.String(), nullable=True),
        sa.Column('total_difference', sa.String(), nullable=True),
        sa.Column('discrepancies', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.drop_index('ix_evaluation_results_run_id', table_name='evaluation_results')
    op.drop_index('ix_audit_logs_workspace_id', table_name='audit_logs')
    op.drop_index('ix_validations_decision_id', table_name='validations')
    op.drop_index('ix_decisions_workspace_id', table_name='decisions')
    op.drop_index('ix_decisions_reconciliation_id', table_name='decisions')
    op.drop_index('ix_discrepancies_reconciliation_id', table_name='discrepancies')
    op.drop_index('ix_reconciliation_lines_reconciliation_id', table_name='reconciliation_lines')
    op.drop_index('ix_reconciliations_workspace_id', table_name='reconciliations')
    op.drop_index('ix_invoice_lines_invoice_id', table_name='invoice_lines')
    op.drop_index('ix_invoices_workspace_id', table_name='invoices')
    op.drop_index('ix_delivery_note_lines_dn_id', table_name='delivery_note_lines')
    op.drop_index('ix_delivery_notes_workspace_id', table_name='delivery_notes')
    op.drop_index('ix_purchase_order_lines_po_id', table_name='purchase_order_lines')
    op.drop_index('ix_purchase_orders_workspace_id', table_name='purchase_orders')

    op.drop_table('evaluation_results')
    op.drop_table('evaluation_runs')
    op.drop_table('annotated_cases')
    op.drop_table('audit_logs')
    op.drop_table('validations')
    op.drop_table('decisions')
    op.drop_table('discrepancies')
    op.drop_table('reconciliation_lines')
    op.drop_table('reconciliations')
    op.drop_table('invoice_lines')
    op.drop_table('invoices')
    op.drop_table('delivery_note_lines')
    op.drop_table('delivery_notes')
    op.drop_table('purchase_order_lines')
    op.drop_table('purchase_orders')
