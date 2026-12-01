"""Tests du moteur de rapprochement ligne a ligne (objectif O1).

Le moteur de regles est la *reference* de l'evaluation : ces tests verrouillent
son comportement (variances, types d'ecarts, decision) pour que le bras
"regles + agent" soit compare a une base stable.
"""
from datetime import datetime
from decimal import Decimal

import pytest

from src.core.database import SessionLocal
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.document import Document, DocumentType
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.workspace import Workspace
from src.services.reconciliation import RuleEngine


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _make_document(db, workspace_id, document_type, name):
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


def _make_purchase_order(db, workspace_id, lines):
    document = _make_document(db, workspace_id, DocumentType.PURCHASE_ORDER, "po.pdf")
    po = PurchaseOrder(
        document_id=document.id,
        workspace_id=workspace_id,
        number="PO-1",
        vendor_name="Acme",
        currency_code="EUR",
        total_amount=Decimal("1000.00"),
    )
    for index, (item, qty, price) in enumerate(lines, start=1):
        po.lines.append(
            PurchaseOrderLine(
                line_number=index,
                item_number=item,
                description="Widget",
                quantity=Decimal(str(qty)),
                unit_price=Decimal(str(price)),
                line_total=Decimal(str(qty * price)),
            )
        )
    db.add(po)
    db.commit()
    db.refresh(po)
    return po


def _make_delivery_note(db, workspace_id, lines):
    document = _make_document(db, workspace_id, DocumentType.DELIVERY_NOTE, "bl.pdf")
    dn = DeliveryNote(
        document_id=document.id,
        workspace_id=workspace_id,
        number="BL-1",
        vendor_name="Acme",
        currency_code="EUR",
        po_reference="PO-1",
        total_amount=Decimal("800"),
    )
    for index, (item, qty, price) in enumerate(lines, start=1):
        dn.lines.append(
            DeliveryNoteLine(
                line_number=index,
                item_number=item,
                description="Widget",
                quantity=Decimal(str(qty)),
                unit_price=Decimal(str(price)),
                line_total=Decimal(str(qty * price)),
            )
        )
    db.add(dn)
    db.commit()
    db.refresh(dn)
    return dn


def _make_invoice(db, workspace_id, lines, total=Decimal("1200.00")):
    document = _make_document(db, workspace_id, DocumentType.INVOICE, "invoice.pdf")
    invoice = Invoice(
        document_id=document.id,
        workspace_id=workspace_id,
        number="FA-1",
        vendor_name="Acme",
        currency_code="EUR",
        po_reference="PO-1",
        total_amount=total,
    )
    for index, (item, qty, price) in enumerate(lines, start=1):
        invoice.lines.append(
            InvoiceLine(
                line_number=index,
                item_number=item,
                description="Widget",
                quantity=Decimal(str(qty)),
                unit_price=Decimal(str(price)),
                line_total=Decimal(str(qty * price)),
            )
        )
    db.add(invoice)
    db.commit()
    db.refresh(invoice)
    return invoice


def test_partial_delivery_is_detected_and_partially_payable(db):
    """8 livres sur 10 commandees, 10 facturees -> ecart + paiement partiel."""
    workspace = Workspace(name="test-partial", is_temporary=True)
    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100)])
    dn = _make_delivery_note(db, workspace.id, [("A-100", 8, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(reconciliation)

    assert len(reconciliation.lines) == 1
    line = reconciliation.lines[0]
    assert line.po_quantity == Decimal("10")
    assert line.delivered_quantity == Decimal("8")
    assert line.invoiced_quantity == Decimal("10")
    assert line.quantity_variance == Decimal("0")
    assert line.amount_variance == Decimal("0")
    assert line.status != "ok"

    types = {d.type.name for d in reconciliation.discrepancies}
    assert "PARTIAL_DELIVERY" in types

    decision = engine.decide(reconciliation)
    assert decision.action == "pay_partially"
    assert decision.requires_human is True
    assert decision.proposed_amount == Decimal("800.00")

    # cleanup
    db.delete(reconciliation)
    db.delete(po)
    db.delete(dn)
    db.delete(invoice)
    db.delete(workspace)
    db.commit()


def test_perfect_match_pays_the_full_invoice(db):
    workspace = Workspace(name="test-perfect", is_temporary=True)
    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100)])
    dn = _make_delivery_note(db, workspace.id, [("A-100", 10, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(reconciliation)

    assert reconciliation.lines[0].status == "ok"
    assert reconciliation.discrepancies == []

    decision = engine.decide(reconciliation)
    assert decision.action == "pay"
    assert decision.requires_human is False
    assert decision.confidence == pytest.approx(1.0)

    db.delete(reconciliation)
    db.delete(po)
    db.delete(dn)
    db.delete(invoice)
    db.delete(workspace)
    db.commit()


def test_extra_item_triggers_correction(db):
    """Un article facture qui n'a pas ete commande -> demander une correction."""
    workspace = Workspace(name="test-extra", is_temporary=True)
    db.add(workspace)
    db.commit()
    db.refresh(workspace)

    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100)])
    dn = _make_delivery_note(db, workspace.id, [("A-100", 10, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100), ("B-999", 2, 50)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(reconciliation)

    types = {d.type.name for d in reconciliation.discrepancies}
    assert "EXTRA_ITEM" in types

    decision = engine.decide(reconciliation)
    assert decision.action == "request_correction"

    db.delete(reconciliation)
    db.delete(po)
    db.delete(dn)
    db.delete(invoice)
    db.delete(workspace)
    db.commit()
