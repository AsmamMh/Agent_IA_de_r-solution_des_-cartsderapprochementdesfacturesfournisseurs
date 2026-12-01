"""Appariement des documents d'un workspace puis rapprochement (O1).

`reconcile_workspace` :

1. charge les BC, BL et factures d'un workspace ;
2. apparie chaque facture à son BC (par `po_reference` exact, sinon par nom de
   fournisseur avec rapidfuzz, seuil 80) ;
3. apparie le BL correspondant (même logique) ;
4. délègue le rapprochement ligne à ligne à `RuleEngine.reconcile` ;
5. commit le rapprochement et écrit une ligne d'audit.

Une facture sans BC apparié n'est pas rapprochée (aucune `Reconciliation`).
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models import DeliveryNote, Invoice, MatchMethod, PurchaseOrder, Reconciliation
from src.services.audit import record
from src.services.reconciliation.rule_engine import RuleDecision, RuleEngine, normalize_key

logger = logging.getLogger(__name__)

#: Seuil de similarité du nom de fournisseur pour un appariement flou.
FUZZY_VENDOR_THRESHOLD = 80

_NON_ALNUM = re.compile(r"[^0-9a-z]+")

__all__ = ["reconcile_workspace", "normalize_key", "RuleEngine", "RuleDecision"]


def _normalize_vendor(value: Optional[str]) -> str:
    """Normalise un nom de fournisseur pour la comparaison floue."""
    if not value:
        return ""
    return " ".join(_NON_ALNUM.sub(" ", str(value).strip().lower()).split())


def _vendor_score(left: Optional[str], right: Optional[str]) -> int:
    """Score de similarité (0-100) entre deux noms de fournisseur."""
    left_norm, right_norm = _normalize_vendor(left), _normalize_vendor(right)
    if not left_norm or not right_norm:
        return 0
    return int(fuzz.token_set_ratio(left_norm, right_norm))


def reconcile_workspace(db: Session, workspace_id: str) -> list[Reconciliation]:
    """Rapproche les BC / BL / factures d'un workspace.

    Renvoie la liste des `Reconciliation` persistées (une par facture
    appariée à un BC).
    """
    engine = RuleEngine(db)

    purchase_orders = list(
        db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.workspace_id == workspace_id)
            .order_by(PurchaseOrder.number)
        )
        .scalars()
        .all()
    )
    delivery_notes = list(
        db.execute(
            select(DeliveryNote)
            .where(DeliveryNote.workspace_id == workspace_id)
            .order_by(DeliveryNote.number)
        )
        .scalars()
        .all()
    )
    invoices = list(
        db.execute(
            select(Invoice)
            .where(Invoice.workspace_id == workspace_id)
            .order_by(Invoice.number)
        )
        .scalars()
        .all()
    )

    used_delivery_notes: set[str] = set()
    reconciliations: list[Reconciliation] = []

    for invoice in invoices:
        purchase_order, method, confidence = _match_purchase_order(invoice, purchase_orders)
        if purchase_order is None:
            logger.info(
                "Facture %s sans BC apparié (référence %r, fournisseur %r) : pas de rapprochement.",
                invoice.number,
                invoice.po_reference,
                invoice.vendor_name,
            )
            continue

        delivery_note = _match_delivery_note(
            purchase_order, invoice, delivery_notes, used_delivery_notes
        )
        if delivery_note is not None:
            used_delivery_notes.add(delivery_note.id)

        reconciliation = engine.reconcile(purchase_order, delivery_note, invoice)
        reconciliation.matched_by = method
        reconciliation.match_confidence = confidence
        db.add(reconciliation)
        db.commit()
        db.refresh(reconciliation)

        record(
            db,
            workspace_id=workspace_id,
            entity_type="reconciliation",
            entity_id=reconciliation.id,
            action="reconciliation.created",
            actor="rules",
            payload={
                "purchase_order_number": purchase_order.number,
                "delivery_note_number": delivery_note.number if delivery_note is not None else None,
                "invoice_number": invoice.number,
                "status": reconciliation.status.value if reconciliation.status is not None else None,
                "matched_by": method.value,
                "match_confidence": confidence,
                "total_po_amount": str(reconciliation.total_po_amount),
                "total_delivery_amount": str(reconciliation.total_delivery_amount),
                "total_invoice_amount": str(reconciliation.total_invoice_amount),
                "total_difference": str(reconciliation.total_difference),
                "discrepancy_count": len(reconciliation.discrepancies or []),
            },
        )
        reconciliations.append(reconciliation)

    logger.info(
        "Workspace %s : %d facture(s) traitée(s), %d rapprochement(s) créé(s).",
        workspace_id,
        len(invoices),
        len(reconciliations),
    )
    return reconciliations


def _match_purchase_order(
    invoice: Invoice,
    purchase_orders: list[PurchaseOrder],
) -> tuple[Optional[PurchaseOrder], MatchMethod, dict]:
    """Apparie une facture à son BC (référence exacte, puis nom de fournisseur)."""
    reference = normalize_key(invoice.po_reference)

    if reference:
        for purchase_order in purchase_orders:
            if normalize_key(purchase_order.number) == reference:
                vendor_score = _vendor_score(invoice.vendor_name, purchase_order.vendor_name)
                return purchase_order, MatchMethod.PO_NUMBER, {
                    "po_number_match": 100,
                    "vendor_name_match": vendor_score,
                    "overall": round(100 * 0.7 + vendor_score * 0.3),
                }

    best: Optional[PurchaseOrder] = None
    best_score = 0
    for purchase_order in purchase_orders:
        score = _vendor_score(invoice.vendor_name, purchase_order.vendor_name)
        if score > best_score:
            best, best_score = purchase_order, score

    if best is not None and best_score >= FUZZY_VENDOR_THRESHOLD:
        return best, MatchMethod.VENDOR_NAME, {
            "po_number_match": 0,
            "vendor_name_match": best_score,
            "overall": best_score,
        }

    return None, MatchMethod.VENDOR_NAME, {
        "po_number_match": 0,
        "vendor_name_match": best_score,
        "overall": best_score,
    }


def _match_delivery_note(
    purchase_order: PurchaseOrder,
    invoice: Invoice,
    delivery_notes: list[DeliveryNote],
    used: set[str],
) -> Optional[DeliveryNote]:
    """Apparie un BL au triplet (BC, facture) : référence BC exacte d'abord."""
    reference = normalize_key(purchase_order.number)

    if reference:
        for delivery_note in delivery_notes:
            if delivery_note.id in used:
                continue
            if normalize_key(delivery_note.po_reference) == reference:
                return delivery_note

    best: Optional[DeliveryNote] = None
    best_score = 0
    for delivery_note in delivery_notes:
        if delivery_note.id in used:
            continue
        score = max(
            _vendor_score(delivery_note.vendor_name, purchase_order.vendor_name),
            _vendor_score(delivery_note.vendor_name, invoice.vendor_name),
        )
        if score > best_score:
            best, best_score = delivery_note, score

    if best is not None and best_score >= FUZZY_VENDOR_THRESHOLD:
        return best
    return None
