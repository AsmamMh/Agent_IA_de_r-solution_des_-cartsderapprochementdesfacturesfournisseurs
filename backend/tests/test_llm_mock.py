"""Tests du mode LLM simule (``LLM_MODE=mock``).

Le mode simule permet d'executer la chaine complete (agent -> outils ->
decision -> validation -> audit) sans cle API ni reseau. Ces tests
verifient :

* que la boucle d'appel d'outils se deroule (lecture puis decision) ;
* que la decision simulee suit la meme politique que le moteur de regles
  (reference de l'evaluation) ;
* que le mode simule refuse explicitement l'extraction de documents, qui
  requiert un LLM multimodal reel.
"""
from decimal import Decimal

import pytest

from src.core.config import settings
from src.core.database import SessionLocal
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.document import Document, DocumentType
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.workspace import Workspace
from src.services.agent import AgentRunner
from src.services.llm.client import LLMClient, LLMNotConfiguredError
from src.services.llm.mock import MOCK_MODEL_NAME
from src.services.reconciliation import RuleEngine


@pytest.fixture()
def mock_mode(monkeypatch):
    """Active le mode simule pour la duree du test."""
    monkeypatch.setattr(settings, "LLM_MODE", "mock")
    yield
    monkeypatch.setattr(settings, "LLM_MODE", "real")


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _document(db, workspace_id, document_type, name):
    document = Document(
        workspace_id=workspace_id,
        document_type=document_type,
        file_name=name,
        file_path=f"{workspace_id}/{name}",
        file_size=1,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document


@pytest.fixture()
def partial_reconciliation(db):
    """Livraison partielle : 8 livres sur 10, 10 facturees (100 EUR l'un)."""
    workspace = Workspace(name="test-mock", is_temporary=True)
    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    po_document = _document(db, workspace.id, DocumentType.PURCHASE_ORDER, "po.pdf")
    po = PurchaseOrder(
        document_id=po_document.id,
        workspace_id=workspace.id,
        number="PO-1",
        vendor_name="Acme",
        currency_code="EUR",
        total_amount=Decimal("1000.00"),
    )
    po.lines.append(
        PurchaseOrderLine(
            line_number=1,
            item_number="A-100",
            description="Widget",
            quantity=Decimal("10"),
            unit_price=Decimal("100"),
            line_total=Decimal("1000"),
        )
    )
    db.add(po)
    db.commit()
    db.refresh(po)

    dn_document = _document(db, workspace.id, DocumentType.DELIVERY_NOTE, "bl.pdf")
    dn = DeliveryNote(
        document_id=dn_document.id,
        workspace_id=workspace.id,
        number="BL-1",
        vendor_name="Acme",
        currency_code="EUR",
        po_reference="PO-1",
        total_amount=Decimal("800"),
    )
    dn.lines.append(
        DeliveryNoteLine(
            line_number=1,
            item_number="A-100",
            description="Widget",
            quantity=Decimal("8"),
            unit_price=Decimal("100"),
            line_total=Decimal("800"),
        )
    )
    db.add(dn)
    db.commit()
    db.refresh(dn)

    inv_document = _document(db, workspace.id, DocumentType.INVOICE, "invoice.pdf")
    invoice = Invoice(
        document_id=inv_document.id,
        workspace_id=workspace.id,
        number="FA-1",
        vendor_name="Acme",
        currency_code="EUR",
        po_reference="PO-1",
        total_amount=Decimal("1000.00"),
    )
    invoice.lines.append(
        InvoiceLine(
            line_number=1,
            item_number="A-100",
            description="Widget",
            quantity=Decimal("10"),
            unit_price=Decimal("100"),
            line_total=Decimal("1000"),
        )
    )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    engine = RuleEngine(db)
    rec = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(rec)

    yield rec

    db.delete(rec)
    db.delete(po)
    db.delete(dn)
    db.delete(invoice)
    db.delete(workspace)
    db.commit()


def test_mock_client_needs_no_api_key(mock_mode):
    """En mode simule, aucune cle API n'est requise."""
    client = LLMClient()
    assert client.is_configured is True


def test_mock_agent_decides_like_the_rule_engine(db, partial_reconciliation, mock_mode):
    """La decision simulee suit la politique du moteur de regles (reference)."""
    engine = RuleEngine(db)
    reference = engine.decide(partial_reconciliation)

    outcome = AgentRunner(db).run(partial_reconciliation)

    assert outcome.action == reference.action, outcome.rationale
    assert outcome.proposed_amount == reference.proposed_amount
    assert outcome.requires_human is reference.requires_human
    assert outcome.model == MOCK_MODEL_NAME
    # La justification est bien produite (c'est l'apport de l'agent).
    assert outcome.rationale
    assert "livraison" in outcome.rationale.lower() or "recu" in outcome.rationale.lower()


def test_mock_agent_calls_the_read_tools_then_decides(db, partial_reconciliation, mock_mode):
    """La boucle simulee appelle les outils de lecture puis l'appel final."""
    outcome = AgentRunner(db).run(partial_reconciliation)

    tools_used = [step["tool"] for step in outcome.steps]
    assert "get_reconciliation_lines" in tools_used
    assert "get_discrepancies" in tools_used
    assert "compute_payable_amount" in tools_used
    assert tools_used[-1] == "propose_decision"


def test_mock_mode_refuses_document_extraction(mock_mode):
    """L'extraction n'est pas simulee : le mode le dit explicitement."""
    client = LLMClient()
    with pytest.raises(LLMNotConfiguredError):
        client.chat(
            [{"role": "user", "content": "Extrais ce document."}],
            tools=[
                {
                    "type": "function",
                    "function": {"name": "extract_document", "parameters": {}},
                }
            ],
        )
