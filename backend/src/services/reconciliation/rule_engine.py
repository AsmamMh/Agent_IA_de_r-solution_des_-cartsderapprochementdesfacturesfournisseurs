"""Moteur de règles de rapprochement ligne à ligne (objectif O1).

Ce module est la **référence de l'évaluation** : il est entièrement
déterministe (aucun appel LLM, aucune dépendance réseau), configurable par
les tolérances de `src.core.config.settings.tolerances` et documenté.

Il produit, pour un triplet (BC, BL, Facture) :

* une `Reconciliation` (totaux + statut global),
* une `ReconciliationLine` par ligne métier appariée (quantités, prix,
  totaux et variances côte à côte),
* une `Discrepancy` par écart hors tolérance (`detected_by = "rules"`),
* une `RuleDecision` (action proposée) calculée par `RuleEngine.decide`.

Aucun commit n'est effectué par `RuleEngine.reconcile` : c'est l'appelant
(voir `matcher.reconcile_workspace`) qui commit.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional, Sequence

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.config import ToleranceConfig, settings
from src.models import (
    DeliveryNote,
    Discrepancy,
    DiscrepancySeverity,
    DiscrepancyType,
    Invoice,
    PurchaseOrder,
    Reconciliation,
    ReconciliationLine,
    ReconciliationStatus,
)
from src.models.delivery_note import DeliveryNoteLine
from src.models.invoice import InvoiceLine
from src.models.purchase_order import PurchaseOrderLine

logger = logging.getLogger(__name__)

#: Seuil de similarité (rapidfuzz) pour apparier deux lignes sur leur
#: description normalisée quand les `item_number` ne correspondent pas.
FUZZY_DESCRIPTION_THRESHOLD = 85

#: Statuts possibles d'une `ReconciliationLine`.
LINE_STATUS_OK = "ok"
LINE_STATUS_DISCREPANCY = "discrepancy"
LINE_STATUS_UNMATCHED_PO = "unmatched_po"
LINE_STATUS_UNMATCHED_INVOICE = "unmatched_invoice"
LINE_STATUS_UNMATCHED_DELIVERY = "unmatched_delivery"

#: Types d'écarts qui imposent une correction de la facture.
_CORRECTION_TYPES = frozenset(
    {
        DiscrepancyType.PRICE_CHANGE,
        DiscrepancyType.EXTRA_ITEM,
        DiscrepancyType.TAX_MISMATCH,
        DiscrepancyType.CURRENCY_MISMATCH,
        DiscrepancyType.AMOUNT_MISMATCH,
        DiscrepancyType.MISSING_DELIVERY_NOTE,
    }
)

#: Types d'écarts qui imposent un paiement partiel (livraison / quantité).
_PARTIAL_TYPES = frozenset(
    {
        DiscrepancyType.QUANTITY_MISMATCH,
        DiscrepancyType.PARTIAL_DELIVERY,
        DiscrepancyType.UNDELIVERED_ITEM,
        DiscrepancyType.MISSING_ITEM,
    }
)

_KEY_CHARS = (" ", "\t", "\n", "\r", ".", "-", "/", "_")
_NON_ALNUM = re.compile(r"[^0-9a-z]+")


# ---------------------------------------------------------------------------
# Utilitaires numériques
# ---------------------------------------------------------------------------
def _to_decimal(value: Any) -> Decimal:
    """Convertit n'importe quelle valeur numérique en `Decimal` (0 si None)."""
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _quantize(value: Decimal, places: int) -> Decimal:
    """Arrondit un `Decimal` à `places` décimales (ROUND_HALF_UP)."""
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _q2(value: Any) -> Decimal:
    """Montant : 2 décimales."""
    return _quantize(_to_decimal(value), 2)


def _q3(value: Any) -> Decimal:
    """Quantité : 3 décimales."""
    return _quantize(_to_decimal(value), 3)


def _q4(value: Any) -> Decimal:
    """Prix unitaire : 4 décimales."""
    return _quantize(_to_decimal(value), 4)


def _f(value: Any) -> float:
    """Convertit en float pour les colonnes JSON (snapshots)."""
    return float(_to_decimal(value))


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def normalize_key(value: Optional[str]) -> str:
    """Normalise une clé de rapprochement (numéro d'article, référence).

    Minuscules, suppression des espaces, points, tirets, slashes et
    underscores. Utilisable pour comparer des numéros d'articles ou des
    références de documents coming de sources différentes.

    >>> normalize_key("A-12.34/56")
    'a123456'
    """
    if not value:
        return ""
    cleaned = str(value).strip().lower()
    for char in _KEY_CHARS:
        cleaned = cleaned.replace(char, "")
    return cleaned


def _normalize_description(value: Optional[str]) -> str:
    """Normalise une description pour la comparaison floue (rapidfuzz)."""
    if not value:
        return ""
    lowered = str(value).strip().lower()
    lowered = _NON_ALNUM.sub(" ", lowered)
    return " ".join(lowered.split())


# ---------------------------------------------------------------------------
# Décision
# ---------------------------------------------------------------------------
@dataclass
class RuleDecision:
    """Décision issue des règles seules (référence de l'évaluation)."""

    action: str  # "pay" | "pay_partially" | "request_correction" | "escalate"
    rationale: str  # justification lisible
    proposed_amount: Decimal  # montant proposé au paiement
    requires_human: bool  # True => remontée humaine obligatoire
    confidence: float  # 0..1
    detected_types: list[str] = field(default_factory=list)  # types d'écarts


# ---------------------------------------------------------------------------
# Groupes de lignes
# ---------------------------------------------------------------------------
@dataclass
class _LineGroup:
    """Un ensemble de lignes appariées (BC / BL / Facture) pour un article."""

    po_line: Optional[PurchaseOrderLine] = None
    dn_line: Optional[DeliveryNoteLine] = None
    inv_line: Optional[InvoiceLine] = None


# ---------------------------------------------------------------------------
# Moteur de règles
# ---------------------------------------------------------------------------
class RuleEngine:
    """Moteur de règles déterministe de rapprochement ligne à ligne (O1)."""

    def __init__(self, db: Session, tolerances: Optional[ToleranceConfig] = None):
        self.db = db
        self.tolerances = tolerances if tolerances is not None else settings.tolerances

    # -- API publique ------------------------------------------------------
    def reconcile(
        self,
        po: PurchaseOrder,
        dn: Optional[DeliveryNote],
        inv: Invoice,
    ) -> Reconciliation:
        """Construit et PERSISTE la Reconciliation + ses ReconciliationLine
        + ses Discrepancy. Ne commit pas (l'appelant commit)."""
        groups = self._build_groups(po, dn, inv)

        reconciliation = Reconciliation(
            id=str(uuid.uuid4()),
            workspace_id=po.workspace_id or inv.workspace_id,
            purchase_order_id=po.id,
            delivery_note_id=dn.id if dn is not None else None,
            invoice_id=inv.id,
            status=ReconciliationStatus.PENDING,
        )
        self.db.add(reconciliation)

        discrepancies: list[Discrepancy] = []
        currency_code = (inv.currency_code or po.currency_code or "").strip().upper() or None
        for line_number, group in enumerate(groups, start=1):
            line, line_discrepancies = self._evaluate_line(
                reconciliation, line_number, group, currency_code
            )
            reconciliation.lines.append(line)
            discrepancies.extend(line_discrepancies)

        total_po, total_delivery, total_invoice = self._totals(po, dn, inv, groups)
        reconciliation.total_po_amount = total_po
        reconciliation.total_delivery_amount = total_delivery
        reconciliation.total_invoice_amount = total_invoice
        reconciliation.total_difference = _q2(total_invoice - total_po)

        discrepancies.extend(self._document_discrepancies(reconciliation, po, inv))
        if dn is None:
            # Rapprochement a trois voies incomplet : sans BL, la quantite
            # reellement recue ne peut pas etre prouvee.
            discrepancies.append(
                Discrepancy(
                    reconciliation_id=reconciliation.id,
                    reconciliation_line_id=None,
                    type=DiscrepancyType.MISSING_DELIVERY_NOTE,
                    severity=DiscrepancySeverity.MEDIUM,
                    item_number=None,
                    description="Bon de livraison absent",
                    message=(
                        "Aucun bon de livraison n'est rattache au rapprochement : la "
                        "quantite reellement recue ne peut pas etre prouvee. Le "
                        "rapprochement a trois voies (BC / BL / facture) est incomplet, "
                        "la facture ne peut etre libreee sans preuve de livraison."
                    ),
                    detected_by="rules",
                )
            )
        for discrepancy in discrepancies:
            reconciliation.discrepancies.append(discrepancy)

        reconciliation.status = (
            ReconciliationStatus.MATCHED if not discrepancies else ReconciliationStatus.DISCREPANCY
        )

        self.db.add(reconciliation)
        self.db.flush()  # persiste dans la transaction (sans commit)
        logger.info(
            "Rapprochement calculé %s : %d ligne(s), %d écart(s), écart total %s",
            reconciliation.id,
            len(reconciliation.lines),
            len(discrepancies),
            reconciliation.total_difference,
        )
        return reconciliation

    def decide(self, reconciliation: Reconciliation) -> RuleDecision:
        """Décision de référence calculée par les règles seules."""
        discrepancies = self._load_discrepancies(reconciliation)
        lines = self._load_lines(reconciliation)

        detected_types = sorted({d.type.name for d in discrepancies})
        total_invoice = _q2(reconciliation.total_invoice_amount)

        quantity_types = {d.type for d in discrepancies if d.type in _PARTIAL_TYPES}
        correction_types = {d.type for d in discrepancies if d.type in _CORRECTION_TYPES}

        # Un écart de total qui n'est que la somme des écarts de quantité /
        # livraison n'est pas bloquant : il ne fait pas double emploi.
        quantity_line_ids = {
            d.reconciliation_line_id
            for d in discrepancies
            if d.type in _PARTIAL_TYPES and d.reconciliation_line_id
        }
        explained = sum(
            (_q2(line.amount_variance) for line in lines if line.id in quantity_line_ids),
            Decimal("0"),
        )
        difference = total_invoice - _q2(reconciliation.total_po_amount)
        amount_explained = (
            abs(difference - explained) <= Decimal(str(self.tolerances.amount_tolerance))
        )
        blocking_types = {
            discrepancy_type
            for discrepancy_type in correction_types
            if discrepancy_type != DiscrepancyType.AMOUNT_MISMATCH or not amount_explained
        }

        discrepant_lines = {d.reconciliation_line_id for d in discrepancies if d.reconciliation_line_id}
        share = (len(discrepant_lines) / len(lines)) if lines else 1.0
        confidence = round(max(0.6, min(0.9, 0.9 - 0.3 * share)), 2)

        # Convention de montant : le montant proposé au paiement est exprimé
        # **hors taxes** (somme des lignes de facture). La TVA est un
        # impôt neutre : un écart de TVA est un écart à part entière
        # (DiscrepancyType.TAX_MISMATCH). Le total TTC reste disponible dans
        # `reconciliation.total_invoice_amount` pour la lecture financière.
        invoice_lines_total = sum(
            (_q2(line.invoice_line_total) for line in lines if line.invoice_line_total is not None),
            Decimal("0"),
        )

        if not discrepancies:
            action = "pay"
            amount = invoice_lines_total
            requires_human = False
            confidence = 1.0
            rationale = (
                f"Rapprochement conforme : les {len(lines)} ligne(s) sont dans les tolérances "
                f"(quantité, prix unitaire, TVA et devise). Montant intégral de "
                f"{self._fmt_money(amount)} proposé au paiement."
            )
        elif blocking_types:
            action = "request_correction"
            # Rien n'est libere tant que la correction n'est pas obtenue.
            amount = Decimal("0")
            requires_human = True
            rationale = self._rationale_correction(discrepancies, lines, total_invoice)
        elif quantity_types:
            action = "pay_partially"
            amount = self._partial_amount(
                lines, has_delivery_note=reconciliation.delivery_note_id is not None
            )
            requires_human = True
            rationale = self._rationale_partial(discrepancies, lines, amount, total_invoice)
        else:  # pragma: no cover - filet de sécurité
            action = "request_correction"
            amount = Decimal("0")
            requires_human = True
            rationale = self._rationale_correction(discrepancies, lines, total_invoice)

        threshold = Decimal(str(self.tolerances.escalation_threshold_amount))
        if total_invoice > threshold:
            action = "escalate"
            # Montant sous arbitrage : rien n'est libere en l'etat.
            amount = Decimal("0")
            requires_human = True
            confidence = min(confidence, 0.5)
            rationale = (
                f"{rationale} Le montant facturé ({self._fmt_money(total_invoice)}) dépasse le "
                f"seuil d'escalade ({self._fmt_money(threshold)}) : arbitrage humain obligatoire."
            )

        return RuleDecision(
            action=action,
            rationale=rationale,
            proposed_amount=_q2(amount),
            requires_human=requires_human,
            confidence=confidence,
            detected_types=detected_types,
        )

    # -- Appariement des lignes -------------------------------------------
    def _build_groups(
        self,
        po: PurchaseOrder,
        dn: Optional[DeliveryNote],
        inv: Invoice,
    ) -> list[_LineGroup]:
        """Construit les groupes de lignes appariées BC / BL / Facture."""
        po_lines = list(po.lines or [])
        dn_lines = list(dn.lines or []) if dn is not None else []
        inv_lines = list(inv.lines or [])

        po_to_dn = _match_lines(po_lines, dn_lines)
        po_to_inv = _match_lines(po_lines, inv_lines)

        dn_by_po = {i: j for i, j in po_to_dn.items()}
        inv_by_po = {i: j for i, j in po_to_inv.items()}

        # Lignes BL / facture non rattachées à un BC : appariement direct BL <-> facture.
        free_dn = [j for j in range(len(dn_lines)) if j not in dn_by_po.values()]
        free_inv = [j for j in range(len(inv_lines)) if j not in inv_by_po.values()]
        dn_to_inv = _match_lines(
            [dn_lines[j] for j in free_dn],
            [inv_lines[j] for j in free_inv],
        )

        groups: list[_LineGroup] = []
        used_dn = set(dn_by_po.values())
        used_inv = set(inv_by_po.values())

        # 1. Groupes ancrés sur une ligne de BC.
        for i, po_line in enumerate(po_lines):
            groups.append(
                _LineGroup(
                    po_line=po_line,
                    dn_line=dn_lines[dn_by_po[i]] if i in dn_by_po else None,
                    inv_line=inv_lines[inv_by_po[i]] if i in inv_by_po else None,
                )
            )

        # 2. Groupes "facture sans BC" (avec ou sans BL appariée).
        inv_to_dn_index = {free_inv[src]: free_dn[dst] for src, dst in dn_to_inv.items()}
        for j in range(len(inv_lines)):
            if j in used_inv:
                continue
            dn_index = inv_to_dn_index.get(j)
            groups.append(
                _LineGroup(
                    po_line=None,
                    dn_line=dn_lines[dn_index] if dn_index is not None else None,
                    inv_line=inv_lines[j],
                )
            )
            used_inv.add(j)
            if dn_index is not None:
                used_dn.add(dn_index)

        # 3. Groupes "BL sans BC ni facture".
        for j in range(len(dn_lines)):
            if j in used_dn:
                continue
            groups.append(_LineGroup(po_line=None, dn_line=dn_lines[j], inv_line=None))
            used_dn.add(j)

        return groups

    # -- Évaluation d'une ligne -------------------------------------------
    def _evaluate_line(
        self,
        reconciliation: Reconciliation,
        line_number: int,
        group: _LineGroup,
        currency_code: Optional[str] = None,
    ) -> tuple[ReconciliationLine, list[Discrepancy]]:
        """Construit la `ReconciliationLine` et ses `Discrepancy`."""
        po_line, dn_line, inv_line = group.po_line, group.dn_line, group.inv_line

        po_qty = _q3(po_line.quantity) if po_line is not None else None
        dn_qty = _q3(dn_line.quantity) if dn_line is not None else None
        inv_qty = _q3(inv_line.quantity) if inv_line is not None else None

        po_price = _q4(po_line.unit_price) if po_line is not None else None
        dn_price = _q4(dn_line.unit_price) if dn_line is not None else None
        inv_price = _q4(inv_line.unit_price) if inv_line is not None else None

        po_total = _q2(po_line.line_total) if po_line is not None else None
        dn_total = _q2(dn_line.line_total) if dn_line is not None else None
        inv_total = _q2(inv_line.line_total) if inv_line is not None else None

        quantity_variance = self._variance(inv_qty, po_qty)
        price_variance = self._variance(inv_price, po_price)
        amount_variance = self._variance(inv_total, po_total)

        item_number = (
            (po_line.item_number if po_line is not None else None)
            or (inv_line.item_number if inv_line is not None else None)
            or (dn_line.item_number if dn_line is not None else None)
        )
        description = (
            (po_line.description if po_line is not None else None)
            or (inv_line.description if inv_line is not None else None)
            or (dn_line.description if dn_line is not None else None)
        )

        line = ReconciliationLine(
            id=str(uuid.uuid4()),
            reconciliation_id=reconciliation.id,
            line_number=line_number,
            purchase_order_line_id=po_line.id if po_line is not None else None,
            delivery_note_line_id=dn_line.id if dn_line is not None else None,
            invoice_line_id=inv_line.id if inv_line is not None else None,
            item_number=item_number,
            description=description,
            po_quantity=po_qty,
            delivered_quantity=dn_qty,
            invoiced_quantity=inv_qty,
            po_unit_price=po_price,
            invoice_unit_price=inv_price,
            po_line_total=po_total,
            delivered_line_total=dn_total,
            invoice_line_total=inv_total,
            quantity_variance=quantity_variance,
            price_variance=price_variance,
            amount_variance=amount_variance,
            status=LINE_STATUS_OK,
            currency_code=currency_code,
        )

        discrepancies: list[Discrepancy] = []
        po_value = _snapshot(po_qty, po_price, po_total)
        dn_value = _snapshot(dn_qty, dn_price, dn_total)
        inv_value = _snapshot(inv_qty, inv_price, inv_total)

        # --- cas "sans BC" ------------------------------------------------
        if po_line is None:
            if inv_line is not None:
                discrepancies.append(
                    self._discrepancy(
                        reconciliation,
                        line,
                        DiscrepancyType.EXTRA_ITEM,
                        DiscrepancySeverity.HIGH,
                        f"Article facturé ({self._fmt_qty(inv_qty)} x {self._fmt_money(inv_price)}) "
                        "qui ne figure pas sur le bon de commande.",
                        item_number,
                        description,
                        po_value,
                        inv_value,
                        dn_value,
                    )
                )
            else:
                discrepancies.append(
                    self._discrepancy(
                        reconciliation,
                        line,
                        DiscrepancyType.UNDELIVERED_ITEM,
                        DiscrepancySeverity.MEDIUM,
                        "Article livré (bon de livraison) qui ne figure pas sur le bon de commande.",
                        item_number,
                        description,
                        po_value,
                        inv_value,
                        dn_value,
                    )
                )
            line.status = (
                LINE_STATUS_UNMATCHED_INVOICE
                if inv_line is not None
                else LINE_STATUS_UNMATCHED_DELIVERY
            )
            return line, discrepancies

        # --- cas "BC sans contrepartie" -----------------------------------
        if inv_line is None:
            if dn_line is None:
                discrepancies.append(
                    self._discrepancy(
                        reconciliation,
                        line,
                        DiscrepancyType.MISSING_ITEM,
                        DiscrepancySeverity.MEDIUM,
                        f"Article commandé ({self._fmt_qty(po_qty)}) ni livré ni facturé.",
                        item_number,
                        description,
                        po_value,
                        inv_value,
                        dn_value,
                    )
                )
            line.status = LINE_STATUS_UNMATCHED_PO
            return line, discrepancies

        # --- écarts quantité / livraison ----------------------------------
        quantity_exceeded = self._quantity_exceeded(quantity_variance, po_qty)
        partial_delivery = False
        if dn_line is not None and dn_qty < po_qty and not quantity_exceeded:
            partial_delivery = True
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    line,
                    DiscrepancyType.PARTIAL_DELIVERY,
                    DiscrepancySeverity.MEDIUM,
                    f"Livraison partielle : {self._fmt_qty(dn_qty)} livré(s) sur "
                    f"{self._fmt_qty(po_qty)} commandé(s), mais {self._fmt_qty(inv_qty)} facturé(s).",
                    item_number,
                    description,
                    po_value,
                    inv_value,
                    dn_value,
                )
            )
        elif quantity_exceeded:
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    line,
                    DiscrepancyType.QUANTITY_MISMATCH,
                    DiscrepancySeverity.MEDIUM,
                    f"Quantité facturée ({self._fmt_qty(inv_qty)}) différente de la quantité "
                    f"commandée ({self._fmt_qty(po_qty)}) : écart de {self._fmt_qty(quantity_variance)}.",
                    item_number,
                    description,
                    po_value,
                    inv_value,
                    dn_value,
                )
            )

        if dn_line is None:
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    line,
                    DiscrepancyType.UNDELIVERED_ITEM,
                    DiscrepancySeverity.MEDIUM,
                    "Article facturé sans bon de livraison correspondant (rien n'a été reçu).",
                    item_number,
                    description,
                    po_value,
                    inv_value,
                    dn_value,
                )
            )
        elif not partial_delivery and self._quantity_exceeded(inv_qty - dn_qty, po_qty):
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    line,
                    DiscrepancyType.UNDELIVERED_ITEM,
                    DiscrepancySeverity.MEDIUM,
                    f"Article facturé ({self._fmt_qty(inv_qty)}) alors que seulement "
                    f"{self._fmt_qty(dn_qty)} a été livré.",
                    item_number,
                    description,
                    po_value,
                    inv_value,
                    dn_value,
                )
            )

        # --- écart de prix -------------------------------------------------
        if self._price_exceeded(price_variance, po_price, amount_variance):
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    line,
                    DiscrepancyType.PRICE_CHANGE,
                    DiscrepancySeverity.MEDIUM,
                    f"Prix unitaire facturé ({self._fmt_money(inv_price)}) au lieu de "
                    f"{self._fmt_money(po_price)} commandé (écart de {self._fmt_money(price_variance)}).",
                    item_number,
                    description,
                    po_value,
                    inv_value,
                    dn_value,
                )
            )

        line.status = LINE_STATUS_DISCREPANCY if discrepancies else LINE_STATUS_OK
        return line, discrepancies

    # -- Écarts de niveau document ----------------------------------------
    def _document_discrepancies(
        self,
        reconciliation: Reconciliation,
        po: PurchaseOrder,
        inv: Invoice,
    ) -> list[Discrepancy]:
        """Écarts portant sur l'en-tête des documents (devise, TVA, total)."""
        discrepancies: list[Discrepancy] = []

        po_currency = (po.currency_code or "").strip().upper()
        inv_currency = (inv.currency_code or "").strip().upper()
        if po_currency and inv_currency and po_currency != inv_currency:
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    None,
                    DiscrepancyType.CURRENCY_MISMATCH,
                    DiscrepancySeverity.CRITICAL,
                    f"Devise facturée ({inv_currency}) différente de la devise du bon de "
                    f"commande ({po_currency}).",
                    None,
                    None,
                    {"currency_code": po_currency},
                    {"currency_code": inv_currency},
                    None,
                )
            )

        po_tax = _tax_fraction(po.tax_rate)
        inv_tax = _tax_fraction(inv.tax_rate)
        if po_tax is not None and inv_tax is not None:
            if abs(inv_tax - po_tax) > Decimal(str(self.tolerances.tax_tolerance_pct)):
                discrepancies.append(
                    self._discrepancy(
                        reconciliation,
                        None,
                        DiscrepancyType.TAX_MISMATCH,
                        DiscrepancySeverity.MEDIUM,
                        f"Taux de TVA facturé ({_fmt_rate(inv.tax_rate)}) différent du taux "
                        f"commandé ({_fmt_rate(po.tax_rate)}).",
                        None,
                        None,
                        {"tax_rate": _f(po_tax)},
                        {"tax_rate": _f(inv_tax)},
                        None,
                    )
                )

        total_po = _q2(reconciliation.total_po_amount)
        total_inv = _q2(reconciliation.total_invoice_amount)
        if abs(total_inv - total_po) > Decimal(str(self.tolerances.amount_tolerance)):
            discrepancies.append(
                self._discrepancy(
                    reconciliation,
                    None,
                    DiscrepancyType.AMOUNT_MISMATCH,
                    DiscrepancySeverity.HIGH,
                    f"Total facturé ({self._fmt_money(total_inv)}) différent du total commandé "
                    f"({self._fmt_money(total_po)}) : écart de {self._fmt_money(total_inv - total_po)}.",
                    None,
                    None,
                    {"line_total": _f(total_po)},
                    {"line_total": _f(total_inv)},
                    None,
                )
            )

        return discrepancies

    # -- Totaux ------------------------------------------------------------
    def _totals(
        self,
        po: PurchaseOrder,
        dn: Optional[DeliveryNote],
        inv: Invoice,
        groups: Sequence[_LineGroup],
    ) -> tuple[Decimal, Decimal, Decimal]:
        """Totaux HT calculés à partir des lignes (repli sur les en-têtes)."""
        po_total = sum((_q2(g.po_line.line_total) for g in groups if g.po_line is not None), Decimal("0"))
        dn_total = sum((_q2(g.dn_line.line_total) for g in groups if g.dn_line is not None), Decimal("0"))
        inv_total = sum((_q2(g.inv_line.line_total) for g in groups if g.inv_line is not None), Decimal("0"))

        if not po_total and po.total_amount is not None:
            po_total = _q2(po.total_amount)
        if not dn_total and dn is not None and dn.total_amount is not None:
            dn_total = _q2(dn.total_amount)
        if not inv_total and inv.total_amount is not None:
            inv_total = _q2(inv.total_amount)
        return _q2(po_total), _q2(dn_total), _q2(inv_total)

    # -- Tolérances --------------------------------------------------------
    @staticmethod
    def _variance(actual: Optional[Decimal], expected: Optional[Decimal]) -> Decimal:
        """Variance = (valeur réelle) - (valeur attendue), 0 si l'une manque."""
        if actual is None and expected is None:
            return Decimal("0")
        return _q4(actual or Decimal("0")) - _q4(expected or Decimal("0"))

    def _quantity_exceeded(self, variance: Decimal, po_quantity: Optional[Decimal]) -> bool:
        """Un écart de quantité est signalé s'il dépasse les deux tolérances."""
        if variance is None:
            return False
        absolute = Decimal(str(self.tolerances.quantity_tolerance))
        relative = Decimal(str(self.tolerances.quantity_tolerance_pct))
        reference = abs(po_quantity) if po_quantity is not None else Decimal("0")
        return abs(variance) > absolute and abs(variance) > reference * relative

    def _price_exceeded(
        self,
        price_variance: Decimal,
        po_unit_price: Optional[Decimal],
        amount_variance: Decimal,
    ) -> bool:
        """Un écart de prix est signalé si l'écart relatif ET l'écart absolu
        de total de ligne dépassent leurs tolérances."""
        if po_unit_price is None:
            return False
        relative = Decimal(str(self.tolerances.price_tolerance_pct))
        absolute = Decimal(str(self.tolerances.amount_tolerance))
        return abs(price_variance) > abs(po_unit_price) * relative and abs(amount_variance) > absolute

    # -- Accès aux données de la reconciliation ----------------------------
    def _load_discrepancies(self, reconciliation: Reconciliation) -> list[Discrepancy]:
        """Relit les écarts en base (état à jour, y compris après commit)."""
        rows = self.db.execute(
            select(Discrepancy).where(Discrepancy.reconciliation_id == reconciliation.id)
        ).scalars().all()
        if rows:
            return list(rows)
        return list(reconciliation.discrepancies or [])

    def _load_lines(self, reconciliation: Reconciliation) -> list[ReconciliationLine]:
        rows = self.db.execute(
            select(ReconciliationLine)
            .where(ReconciliationLine.reconciliation_id == reconciliation.id)
            .order_by(ReconciliationLine.line_number)
        ).scalars().all()
        if rows:
            return list(rows)
        return list(reconciliation.lines or [])

    # -- Utilitaires de décision ------------------------------------------
    def _partial_amount(
        self, lines: Sequence[ReconciliationLine], has_delivery_note: bool = False
    ) -> Decimal:
        """Montant payable partiellement.

        Règle ERP « payer la seule partie reçue » : pour chaque ligne facturée,
        on ne paie que la quantité effectivement livrée
        (``min(quantité facturée, quantité livrée)``), au prix unitaire de la
        facture.

        Cas particuliers :
        - aucune BL sur le rapprochement : c'est un rapprochement à deux voies,
          la ligne est payée telle que facturée (aucune preuve de livraison
          n'existe, la règle classique s'applique) ;
        - une BL existe mais la ligne n'y figure pas : rien n'a été reçu sur
          cette ligne, elle n'est donc pas payable.
        """
        total = Decimal("0")
        for line in lines:
            if line.invoice_line_id is None or line.invoice_line_total is None:
                continue
            invoiced = _q3(line.invoiced_quantity) if line.invoiced_quantity is not None else None
            delivered = (
                _q3(line.delivered_quantity) if line.delivered_quantity is not None else None
            )
            if invoiced is None:
                continue

            if delivered is None:
                if has_delivery_note:
                    # La ligne n'apparaît pas sur le BL : rien n'a été reçu.
                    continue
                # Rapprochement à deux voies : payable telle que facturée.
                total += _q2(line.invoice_line_total)
                continue

            payable_quantity = min(invoiced, delivered)
            if payable_quantity <= 0:
                continue

            unit_price = (
                _q4(line.invoice_unit_price) if line.invoice_unit_price is not None else None
            )
            if unit_price is not None:
                total += payable_quantity * unit_price
            elif invoiced > 0:
                # Repli : prorata du montant de ligne facturé.
                total += _q2(line.invoice_line_total) * (payable_quantity / invoiced)
        return _q2(total)

    def _rationale_correction(
        self,
        discrepancies: Sequence[Discrepancy],
        lines: Sequence[ReconciliationLine],
        total_invoice: Decimal,
    ) -> str:
        details = self._describe(discrepancies, lines)
        return (
            f"Corrections à demander au fournisseur avant tout paiement : {details} "
            f"Montant facturé de {self._fmt_money(total_invoice)} : aucune ligne n'est payée "
            "en l'état."
        )

    def _rationale_partial(
        self,
        discrepancies: Sequence[Discrepancy],
        lines: Sequence[ReconciliationLine],
        amount: Decimal,
        total_invoice: Decimal,
    ) -> str:
        details = self._describe(discrepancies, lines)
        return (
            f"Livraison partielle : {details} "
            f"Paiement partiel proposé à {self._fmt_money(amount)} sur "
            f"{self._fmt_money(total_invoice)} facturés ; validation humaine obligatoire."
        )

    def _describe(
        self,
        discrepancies: Sequence[Discrepancy],
        lines: Sequence[ReconciliationLine],
    ) -> str:
        """Décrit les écarts fautifs en citant les lignes concernées."""
        by_id = {line.id: line for line in lines}
        parts: list[str] = []
        for discrepancy in discrepancies:
            line = by_id.get(discrepancy.reconciliation_line_id) if discrepancy.reconciliation_line_id else None
            if line is not None:
                label = (
                    f"ligne {line.line_number}"
                    f"{f' ({line.item_number})' if line.item_number else ''}"
                )
            else:
                label = "en-tête du rapprochement"
            parts.append(f"{label} - {discrepancy.message}")
        return " ; ".join(parts) if parts else "aucun écart détaillé."

    # -- Formatage ---------------------------------------------------------
    def _discrepancy(
        self,
        reconciliation: Reconciliation,
        line: Optional[ReconciliationLine],
        discrepancy_type: DiscrepancyType,
        severity: DiscrepancySeverity,
        message: str,
        item_number: Optional[str],
        description: Optional[str],
        po_value: Optional[dict],
        invoice_value: Optional[dict],
        delivery_value: Optional[dict],
    ) -> Discrepancy:
        """Construit un `Discrepancy` (`detected_by = "rules"`)."""
        return Discrepancy(
            id=str(uuid.uuid4()),
            reconciliation_id=reconciliation.id,
            reconciliation_line_id=line.id if line is not None else None,
            type=discrepancy_type,
            severity=severity,
            item_number=item_number,
            description=description,
            message=message,
            po_value=po_value,
            invoice_value=invoice_value,
            delivery_value=delivery_value,
            detected_by="rules",
        )

    @staticmethod
    def _fmt_money(value: Any) -> str:
        return f"{_q2(value):.2f} EUR"

    @staticmethod
    def _fmt_qty(value: Any) -> str:
        return f"{_q3(value):.3f}".rstrip("0").rstrip(".") or "0"


# ---------------------------------------------------------------------------
# Fonctions utilitaires de module
# ---------------------------------------------------------------------------
def _snapshot(
    quantity: Optional[Decimal],
    unit_price: Optional[Decimal],
    line_total: Optional[Decimal],
) -> Optional[dict]:
    """Snapshot JSON d'une ligne : {"quantity", "unit_price", "line_total"}."""
    if quantity is None and unit_price is None and line_total is None:
        return None
    return {
        "quantity": _f(quantity) if quantity is not None else None,
        "unit_price": _f(unit_price) if unit_price is not None else None,
        "line_total": _f(line_total) if line_total is not None else None,
    }


def _tax_fraction(rate: Any) -> Optional[Decimal]:
    """Normalise un taux de TVA en fraction (0.20 pour 20%).

    Les documents n'utilisent pas toujours la même convention : si le taux
    vaut 20.00 il s'agit de 20 %, s'il vaut 0.20 il s'agit déjà d'une
    fraction. Les deux conventions sont ramenées à la même échelle.
    """
    if rate is None:
        return None
    value = _to_decimal(rate)
    if value >= 1:
        value = value / Decimal("100")
    return value


def _fmt_rate(rate: Any) -> str:
    value = _to_decimal(rate)
    return f"{value:.2f} %"


def _match_lines(
    sources: Sequence[Any],
    targets: Sequence[Any],
    *,
    threshold: int = FUZZY_DESCRIPTION_THRESHOLD,
) -> dict[int, int]:
    """Apparie deux ensembles de lignes (index source -> index cible).

    L'appariement exact par `item_number` normalisé prime toujours sur
    l'appariement flou par description normalisée (rapidfuzz, seuil 85).
    """
    mapping: dict[int, int] = {}
    used_targets: set[int] = set()

    # 1. Appariement exact sur le numéro d'article normalisé.
    by_key: dict[str, list[int]] = {}
    for j, target in enumerate(targets):
        key = normalize_key(getattr(target, "item_number", None))
        if key:
            by_key.setdefault(key, []).append(j)
    for i, source in enumerate(sources):
        key = normalize_key(getattr(source, "item_number", None))
        if not key:
            continue
        for j in by_key.get(key, []):
            if j not in used_targets:
                mapping[i] = j
                used_targets.add(j)
                break

    # 2. Appariement flou sur la description normalisée.
    candidates: list[tuple[int, int, int]] = []
    for i, source in enumerate(sources):
        if i in mapping:
            continue
        source_desc = _normalize_description(getattr(source, "description", None))
        if not source_desc:
            continue
        for j, target in enumerate(targets):
            if j in used_targets:
                continue
            target_desc = _normalize_description(getattr(target, "description", None))
            if not target_desc:
                continue
            score = fuzz.token_set_ratio(source_desc, target_desc)
            if score >= threshold:
                candidates.append((int(score), i, j))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    for _score, i, j in candidates:
        if i in mapping or j in used_targets:
            continue
        mapping[i] = j
        used_targets.add(j)

    return mapping
