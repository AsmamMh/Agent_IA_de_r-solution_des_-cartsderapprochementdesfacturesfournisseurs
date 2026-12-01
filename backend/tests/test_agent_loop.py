"""Tests de la boucle d'appel d'outils de l'agent (objectif O2).

Aucun appel reseau : un faux client LLM est injecte dans `AgentRunner`.
On verifie le deroulement de la boucle, la collecte des types d'ecarts,
la reprise du montant propose par l'outil `compute_payable_amount`, et le
repli sur securite quand l'agent ne conclut pas.
"""
from decimal import Decimal

import pytest

from src.core.database import SessionLocal
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.document import Document, DocumentType
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.workspace import Workspace
from src.services.agent import AgentRunner
from src.services.llm.client import LLMResponse, ToolCall
from src.services.reconciliation import RuleEngine


class FakeLLM:
    """Faux client LLM qui rejoue une sequence de reponses."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.model = "fake-model"
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        if not self._responses:
            raise AssertionError("Le faux LLM a ete sollicite plus de fois que prevu")
        return self._responses.pop(0)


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
def reconciliation(db):
    """Rapprochement avec livraison partielle : 8 livres sur 10, 10 facturees."""
    workspace = Workspace(name="test-agent", is_temporary=True)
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
        total_amount=Decimal("1200.00"),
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


def test_agent_proposes_partial_payment_using_the_tool_amount(db, reconciliation):
    """L'agent lit les ecarts, calcule le montant via l'outil et propose un
    paiement partiel du montant reellement recu (800)."""
    fake = FakeLLM(
        [
            LLMResponse(
                content="Je regarde les ecarts et le montant payable.",
                tool_calls=[
                    ToolCall(id="1", name="get_discrepancies", arguments={}),
                    ToolCall(id="2", name="compute_payable_amount", arguments={}),
                ],
                model="fake-model",
                tokens_in=100,
                tokens_out=20,
                cost_usd=0.001,
                latency_ms=10,
            ),
            LLMResponse(
                content="Conclusion.",
                tool_calls=[
                    ToolCall(
                        id="3",
                        name="propose_decision",
                        arguments={
                            "action": "pay_partially",
                            "rationale": "Livraison partielle : 8 unites recues sur 10.",
                            "proposed_amount": 800.0,
                            "confidence": 0.85,
                            "requires_human": True,
                            "detected_types": ["partial_delivery"],
                        },
                    )
                ],
                model="fake-model",
                tokens_in=150,
                tokens_out=40,
                cost_usd=0.002,
                latency_ms=12,
            ),
        ]
    )

    outcome = AgentRunner(db, client=fake).run(reconciliation)

    assert outcome.action == "pay_partially"
    assert outcome.proposed_amount == Decimal("800.0")
    assert outcome.requires_human is True
    assert outcome.confidence == pytest.approx(0.85)
    assert "partial_delivery" in outcome.detected_types
    assert outcome.tokens_in == 250
    assert outcome.tokens_out == 60
    assert outcome.cost_usd == pytest.approx(0.003)

    # La trace de raisonnement contient les deux appels d'outils + la decision.
    tools_used = [step["tool"] for step in outcome.steps]
    assert "get_discrepancies" in tools_used
    assert "compute_payable_amount" in tools_used
    assert "propose_decision" in tools_used

    # L'outil compute_payable_amount doit appliquer la meme formule que le
    # moteur de regles : payer la seule partie recue (8 x 100 = 800).
    observation = next(
        step["observation"] for step in outcome.steps if step["tool"] == "compute_payable_amount"
    )
    assert '"payable_amount": 800.0' in observation


def test_agent_falls_back_to_escalation_when_it_does_not_conclude(db, reconciliation):
    """Sans decision exploitable, l'agent escalade sans inventer de montant."""
    fake = FakeLLM(
        [
            LLMResponse(
                content="Je ne sais pas.",
                tool_calls=[],
                model="fake-model",
                tokens_in=10,
                tokens_out=5,
                cost_usd=0.0,
                latency_ms=3,
            )
        ]
        * 7  # boucle jusqu'a epuisement des iterations
    )

    outcome = AgentRunner(db, client=fake).run(reconciliation)

    assert outcome.action == "escalate"
    assert outcome.requires_human is True
    assert outcome.confidence == pytest.approx(0.3)
    # Le montant de repli est repris du total facture, jamais invente.
    assert outcome.proposed_amount == Decimal(reconciliation.total_invoice_amount)
