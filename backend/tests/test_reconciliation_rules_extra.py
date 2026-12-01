"""Tests complementaires du moteur de rapprochement (O1) - semantique "partie recue".

Ces cas verrouillent la regle ERP « on ne paie que la partie recue » :

* livraison partielle  : min(facture, livre) x prix unitaire facture ;
* aucune BL            : le rapprochement a trois voies est impossible, la
                         reception n'est pas prouvee, la facture est bloquee
                         (correction a demander) et rien n'est payable ;
* BL existante mais ligne absente du BL : rien n'a ete recu, ligne non payable.

Ces tests ne remplacent pas `tests/test_reconciliation_rules.py` (proprietaire
du referentiel) : ils les completent sur la semantique du montant payable.
"""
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
        file_path=name,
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


def _make_invoice(db, workspace_id, lines):
    document = _make_document(db, workspace_id, DocumentType.INVOICE, "invoice.pdf")
    invoice = Invoice(
        document_id=document.id,
        workspace_id=workspace_id,
        number="FA-1",
        vendor_name="Acme",
        currency_code="EUR",
        po_reference="PO-1",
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


def _workspace(db, name):
    workspace = Workspace(name=name, is_temporary=True)
    db.add(workspace)
    db.commit()
    db.refresh(workspace)
    return workspace


def test_partial_delivery_pays_the_received_part_only(db):
    """8 livres sur 10 commandees et facturees -> on paie 8 x 100 = 800."""
    workspace = _workspace(db, "test-extra-partial")
    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100)])
    dn = _make_delivery_note(db, workspace.id, [("A-100", 8, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(reconciliation)

    decision = engine.decide(reconciliation)
    assert decision.action == "pay_partially", decision.rationale
    assert decision.proposed_amount == Decimal("800.00"), decision.proposed_amount
    assert decision.requires_human is True
    assert "800.00" in decision.rationale, decision.rationale

    db.delete(workspace)
    db.commit()


def test_reconciliation_without_delivery_note_is_blocked(db):
    """Aucune BL : la reception n'est pas prouvee, rien n'est payable.

    Le rapprochement a trois voies (BC / BL / facture) est incomplet : le
    moteur signale MISSING_DELIVERY_NOTE et UNDELIVERED_ITEM, demande une
    correction et ne libere aucun paiement.
    """
    workspace = _workspace(db, "test-extra-two-way")
    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, None, invoice)
    db.commit()
    db.refresh(reconciliation)

    assert reconciliation.delivery_note_id is None
    assert reconciliation.total_invoice_amount == Decimal("1000.00")

    types = {d.type.name for d in reconciliation.discrepancies}
    assert "MISSING_DELIVERY_NOTE" in types, types
    assert "UNDELIVERED_ITEM" in types, types

    decision = engine.decide(reconciliation)
    assert decision.action == "request_correction", decision.rationale
    assert decision.proposed_amount == Decimal("0.00"), decision.proposed_amount
    assert decision.requires_human is True

    db.delete(workspace)
    db.commit()


def test_line_missing_from_delivery_note_is_not_payable(db):
    """BL existante mais ligne absente du BL : rien n'a ete recu -> non payable."""
    workspace = _workspace(db, "test-extra-not-delivered")
    po = _make_purchase_order(db, workspace.id, [("A-100", 10, 100), ("B-200", 2, 50)])
    dn = _make_delivery_note(db, workspace.id, [("A-100", 8, 100)])
    invoice = _make_invoice(db, workspace.id, [("A-100", 10, 100), ("B-200", 2, 50)])

    engine = RuleEngine(db)
    reconciliation = engine.reconcile(po, dn, invoice)
    db.commit()
    db.refresh(reconciliation)

    types = {d.type.name for d in reconciliation.discrepancies}
    assert "UNDELIVERED_ITEM" in types, types
    assert "PARTIAL_DELIVERY" in types, types

    decision = engine.decide(reconciliation)
    # 8 x 100 pour la ligne partiellement livree, 0 pour la ligne non livree.
    assert decision.action == "pay_partially", decision.rationale
    assert decision.proposed_amount == Decimal("800.00"), decision.proposed_amount

    db.delete(workspace)
    db.commit()
