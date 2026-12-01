"""Non-regression : suppression d'un workspace et survie de la piste d'audit.

La suppression d'un workspace doit :

* supprimer les rapprochements, leurs lignes, leurs ecarts, les decisions et
  les validations, les BC / BL / factures et **leurs lignes** ;
* ne pas echouer (les tables de lignes n'ont pas de ``workspace_id`` : elles
  sont atteignues par les identifiants de leurs en-tetes) ;
* **conserver** la piste d'audit (O5) : le journal reference le workspace
  supprime, il ne disparait pas avec lui.
"""
import asyncio
from decimal import Decimal

import pytest

from src.api.workspaces import delete_workspace
from src.core.database import SessionLocal
from src.models.audit import AuditLog
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.document import Document, DocumentType
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.reconciliation import Reconciliation
from src.models.workspace import Workspace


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


def _build_workspace(db, name="test-delete"):
    """Workspace complet : BC + BL + facture avec lignes, et une trace d'audit."""
    workspace = Workspace(name=name, is_temporary=True)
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

    audit = AuditLog(
        workspace_id=workspace.id,
        entity_type="workspace",
        entity_id=workspace.id,
        action="workspace.created",
        actor="user",
    )
    db.add(audit)
    db.commit()
    db.refresh(audit)

    return workspace, audit


def test_delete_workspace_removes_children_and_keeps_audit_trail(db):
    """La suppression reussit, nettoie les enfants et preserve l'audit."""
    workspace, audit = _build_workspace(db)
    workspace_id = workspace.id

    # Identifiants des enfants a verifier (les lignes sont orphelines de
    # workspace_id : elles sont atteignues par leur en-tete).
    po_id = db.query(PurchaseOrder.id).filter_by(workspace_id=workspace_id).scalar()
    dn_id = db.query(DeliveryNote.id).filter_by(workspace_id=workspace_id).scalar()
    invoice_id = db.query(Invoice.id).filter_by(workspace_id=workspace_id).scalar()
    assert po_id and dn_id and invoice_id

    result = asyncio.run(delete_workspace(workspace_id=workspace_id, db=db))

    assert result["documents"] == 3
    assert db.query(Workspace).filter(Workspace.id == workspace_id).first() is None
    assert db.query(PurchaseOrder).filter_by(workspace_id=workspace_id).count() == 0
    assert db.query(DeliveryNote).filter_by(workspace_id=workspace_id).count() == 0
    assert db.query(Invoice).filter_by(workspace_id=workspace_id).count() == 0
    assert db.query(PurchaseOrderLine).filter_by(purchase_order_id=po_id).count() == 0
    assert db.query(DeliveryNoteLine).filter_by(delivery_note_id=dn_id).count() == 0
    assert db.query(InvoiceLine).filter_by(invoice_id=invoice_id).count() == 0
    assert db.query(Document).filter_by(workspace_id=workspace_id).count() == 0
    assert db.query(Reconciliation).filter_by(workspace_id=workspace_id).count() == 0

    # La piste d'audit, elle, doit survivre.
    surviving = db.query(AuditLog).filter(AuditLog.id == audit.id).first()
    assert surviving is not None
    assert surviving.workspace_id == workspace_id

    db.delete(surviving)
    db.commit()


def test_delete_unknown_workspace_returns_404(db):
    """Un identifiant inconnu leve une 404 explicite."""
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(delete_workspace(workspace_id="inexistant", db=db))
    assert excinfo.value.status_code == 404
