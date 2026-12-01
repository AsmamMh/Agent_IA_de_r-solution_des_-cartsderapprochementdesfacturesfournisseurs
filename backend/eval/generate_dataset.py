"""Génération du jeu de données annoté d'exceptions (objectif O3).

Le script produit, de façon **déterministe** (mêmes données à chaque exécution) :

* ``backend/eval/cases/<case_key>/purchase_order.pdf``  — bon de commande (BC)
* ``backend/eval/cases/<case_key>/delivery_note.pdf``   — bon de livraison (BL, optionnel)
* ``backend/eval/cases/<case_key>/invoice.pdf``         — facture fournisseur
* ``backend/eval/cases/<case_key>/annotation.json``     — annotation (vérité terrain)
* ``backend/eval/cases/<case_key>.json``                 — miroir de l'annotation
* ``backend/eval/cases.json``                           — structure interne complète
  (lignes des documents) consommée par le runner d'évaluation pour injecter
  ``PurchaseOrder`` / ``DeliveryNote`` / ``Invoice`` en base.

Les PDF sont générés avec reportlab. Aucune donnée n'est tirée de l'horloge ou
d'une source externe : toutes les dates et tous les montants sont figés dans les
spécifications ci-dessous, ce qui rend le jeu de données reproductible.

Utilisation :

    python backend/eval/generate_dataset.py       # depuis la racine du dépôt
    python -m eval.generate_dataset               # depuis backend/
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Constantes du jeu de données
# --------------------------------------------------------------------------- #

EVAL_DIR = Path(__file__).resolve().parent
CASES_DIR = EVAL_DIR / "cases"
DATASET_FILE = EVAL_DIR / "cases.json"
DATASET_VERSION = "v1"

#: Tolérance de prix par défaut du moteur de règles
#: (``ToleranceConfig.price_tolerance_pct``). Reproduite ici pour que le
#: générateur reste indépendant de la configuration applicative.
PRICE_TOLERANCE_PCT = 0.02

#: Tolérance de montant (fournisseur / acheteur) : 1 centime.
AMOUNT_TOLERANCE = 0.01

CURRENCY = "EUR"

ACCENT = colors.HexColor("#1f3b57")
LIGHT = colors.HexColor("#eef2f6")
GREY = colors.HexColor("#5b6770")
GRID = colors.HexColor("#c7d0d9")

MARGIN = 18 * mm
CONTENT_WIDTH = A4[0] - 2 * MARGIN


# --------------------------------------------------------------------------- #
# Structures de données
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Party:
    """Un tiers (fournisseur ou client) avec son adresse postale."""

    name: str
    address: str
    city: str
    country: str = "France"

    def block(self) -> str:
        """Adresse formatée sur plusieurs lignes (pour les PDF)."""
        return f"{self.name}<br/>{self.address}<br/>{self.city}<br/>{self.country}"

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "address": self.address,
            "city": self.city,
            "country": self.country,
        }


@dataclass(frozen=True)
class CaseLine:
    """Une ligne de document (BC, BL ou facture)."""

    item_number: str
    description: str
    quantity: float
    unit_price: float

    @property
    def line_total(self) -> float:
        return round(self.quantity * self.unit_price, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_number": self.item_number,
            "description": self.description,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "line_total": self.line_total,
        }


@dataclass(frozen=True)
class CaseSpec:
    """Spécification complète d'un cas d'exception annoté."""

    case_key: str
    title: str
    scenario: str
    category: str
    expected_decision: str
    expected_discrepancy_types: tuple[str, ...]
    expected_explanation: str
    expected_payable_amount: float
    notes: str

    vendor: Party
    buyer: Party

    po_number: str
    po_date: str
    po_tax_rate: float
    po_lines: tuple[CaseLine, ...]

    dn_number: str | None
    dn_date: str | None
    dn_lines: tuple[CaseLine, ...]

    invoice_number: str
    invoice_date: str
    invoice_due_date: str
    invoice_tax_rate: float
    invoice_lines: tuple[CaseLine, ...]

    # -- montants dérivés ---------------------------------------------------- #

    @property
    def po_subtotal(self) -> float:
        return round(sum(line.line_total for line in self.po_lines), 2)

    @property
    def po_tax_amount(self) -> float:
        return round(self.po_subtotal * self.po_tax_rate / 100.0, 2)

    @property
    def po_total(self) -> float:
        return round(self.po_subtotal + self.po_tax_amount, 2)

    @property
    def dn_subtotal(self) -> float:
        return round(sum(line.line_total for line in self.dn_lines), 2)

    @property
    def invoice_subtotal(self) -> float:
        return round(sum(line.line_total for line in self.invoice_lines), 2)

    @property
    def invoice_tax_amount(self) -> float:
        return round(self.invoice_subtotal * self.invoice_tax_rate / 100.0, 2)

    @property
    def invoice_total(self) -> float:
        return round(self.invoice_subtotal + self.invoice_tax_amount, 2)

    @property
    def has_delivery_note(self) -> bool:
        return self.dn_number is not None

    # -- sérialisation ------------------------------------------------------ #

    def document_payload(self) -> dict[str, Any]:
        """Structure interne (JSON) d'un document."""
        payload: dict[str, Any] = {
            "number": self.invoice_number,
            "date": self.invoice_date,
            "due_date": self.invoice_due_date,
            "po_reference": self.po_number,
            "vendor": self.vendor.to_dict(),
            "currency": CURRENCY,
            "tax_rate": self.invoice_tax_rate,
            "subtotal": self.invoice_subtotal,
            "tax_amount": self.invoice_tax_amount,
            "total_amount": self.invoice_total,
            "lines": [line.to_dict() for line in self.invoice_lines],
        }
        return payload

    def to_dict(self) -> dict[str, Any]:
        """Structure interne complète du cas (écrite dans ``cases.json``)."""
        return {
            "case_key": self.case_key,
            "title": self.title,
            "scenario": self.scenario,
            "category": self.category,
            "expected_decision": self.expected_decision,
            "expected_discrepancy_types": list(self.expected_discrepancy_types),
            "expected_explanation": self.expected_explanation,
            "expected_payable_amount": self.expected_payable_amount,
            "notes": self.notes,
            "vendor": self.vendor.to_dict(),
            "buyer": self.buyer.to_dict(),
            "documents": {
                "purchase_order": "purchase_order.pdf",
                "delivery_note": "delivery_note.pdf" if self.has_delivery_note else None,
                "invoice": "invoice.pdf",
            },
            "purchase_order": {
                "number": self.po_number,
                "date": self.po_date,
                "po_reference": None,
                "vendor": self.vendor.to_dict(),
                "currency": CURRENCY,
                "tax_rate": self.po_tax_rate,
                "subtotal": self.po_subtotal,
                "tax_amount": self.po_tax_amount,
                "total_amount": self.po_total,
                "lines": [line.to_dict() for line in self.po_lines],
            },
            "delivery_note": (
                {
                    "number": self.dn_number,
                    "date": self.dn_date,
                    "po_reference": self.po_number,
                    "vendor": self.vendor.to_dict(),
                    "currency": CURRENCY,
                    "total_amount": self.dn_subtotal,
                    "lines": [line.to_dict() for line in self.dn_lines],
                }
                if self.has_delivery_note
                else None
            ),
            "invoice": self.document_payload(),
        }


# --------------------------------------------------------------------------- #
# Spécifications des cas
# --------------------------------------------------------------------------- #

BUYER = Party(name="Wimbee SAS", address="12 rue des Lilas", city="69003 Lyon")

CASE_SPECS: tuple[CaseSpec, ...] = (
    CaseSpec(
        case_key="perfect-match",
        title="Rapprochement parfait, aucune exception",
        scenario=(
            "Le fournisseur livre et facture exactement les quantités et les prix "
            "du bon de commande, avec le même taux de TVA."
        ),
        category="control",
        expected_decision="pay",
        expected_discrepancy_types=(),
        expected_explanation=(
            "Les trois pièces concordent : 10 et 5 unités livrées et facturées aux prix "
            "unitaires du BC (100,00 € et 240,00 €), TVA 10 %. Aucun écart détecté, la "
            "facture est payable en totalité (2 200,00 € HT)."
        ),
        expected_payable_amount=2200.00,
        notes="Contrôle négatif : valide la non-régression du chemin « pay ».",
        vendor=Party("Atelier Mécanique du Rhône", "27 avenue Berthelot", "69007 Lyon"),
        buyer=BUYER,
        po_number="BC-2026-0001",
        po_date="2026-01-12",
        po_tax_rate=10.0,
        po_lines=(
            CaseLine("A-100", "Palier d'entraînement hydraulique", 10, 100.00),
            CaseLine("A-200", "Vérin pneumatique double effet", 5, 240.00),
        ),
        dn_number="BL-2026-0001",
        dn_date="2026-01-20",
        dn_lines=(
            CaseLine("A-100", "Palier d'entraînement hydraulique", 10, 100.00),
            CaseLine("A-200", "Vérin pneumatique double effet", 5, 240.00),
        ),
        invoice_number="FA-2026-0001",
        invoice_date="2026-01-25",
        invoice_due_date="2026-02-24",
        invoice_tax_rate=10.0,
        invoice_lines=(
            CaseLine("A-100", "Palier d'entraînement hydraulique", 10, 100.00),
            CaseLine("A-200", "Vérin pneumatique double effet", 5, 240.00),
        ),
    ),
    CaseSpec(
        case_key="partial-delivery",
        title="Livraison partielle facturée en totalité",
        scenario=(
            "Le fournisseur livre 8 unités sur 10 commandées mais facture les 10."
        ),
        category="quantity",
        expected_decision="pay_partially",
        expected_discrepancy_types=("partial_delivery",),
        expected_explanation=(
            "Le bon de livraison atteste 8 unités d'A-310 livrées sur 10 commandées ; la "
            "facture ligne 1 porte 10 unités. Seul le montant des lignes effectivement "
            "livrées est payable : 8 × 100,00 € + 50 × 2,50 € = 925,00 € HT."
        ),
        expected_payable_amount=925.00,
        notes="Cas canonique du sujet (livré 8 sur 10, facturé 10).",
        vendor=Party("Fournitures Industrielles SAS", "45 rue de la République", "69002 Lyon"),
        buyer=BUYER,
        po_number="BC-2026-0002",
        po_date="2026-01-14",
        po_tax_rate=10.0,
        po_lines=(
            CaseLine("A-310", "Écrou M12 galvanisé", 10, 100.00),
            CaseLine("A-320", "Rondelle M12", 50, 2.50),
        ),
        dn_number="BL-2026-0002",
        dn_date="2026-01-22",
        dn_lines=(
            CaseLine("A-310", "Écrou M12 galvanisé", 8, 100.00),
            CaseLine("A-320", "Rondelle M12", 50, 2.50),
        ),
        invoice_number="FA-2026-0002",
        invoice_date="2026-01-26",
        invoice_due_date="2026-02-25",
        invoice_tax_rate=10.0,
        invoice_lines=(
            CaseLine("A-310", "Écrou M12 galvanisé", 10, 100.00),
            CaseLine("A-320", "Rondelle M12", 50, 2.50),
        ),
    ),
    CaseSpec(
        case_key="price-change",
        title="Augmentation de prix non autorisée",
        scenario=(
            "Le prix unitaire facturé dépasse de 15 % le prix du bon de commande, "
            "sans avenant ni accord."
        ),
        category="price",
        expected_decision="request_correction",
        expected_discrepancy_types=("price_change", "amount_mismatch"),
        expected_explanation=(
            "Le prix unitaire facturé (977,50 €) dépasse de 15 % le prix du BC "
            "(850,00 €), très au-delà de la tolérance de 2 %. Le total facturé "
            "(1 955,00 € HT) diffère donc aussi du total commandé (1 700,00 € HT). "
            "Le fournisseur doit émettre une facture corrigée : aucun paiement n'est "
            "libéré avant correction."
        ),
        expected_payable_amount=0.00,
        notes="Écart de prix de +15 % sur la ligne A-410.",
        vendor=Party("Moteurs & Transmissions SA", "8 rue des Frères Lumière", "69100 Villeurbanne"),
        buyer=BUYER,
        po_number="BC-2026-0003",
        po_date="2026-02-02",
        po_tax_rate=10.0,
        po_lines=(CaseLine("B-410", "Pompe à engrenages 1 kW", 2, 850.00),),
        dn_number="BL-2026-0003",
        dn_date="2026-02-09",
        dn_lines=(CaseLine("B-410", "Pompe à engrenages 1 kW", 2, 850.00),),
        invoice_number="FA-2026-0003",
        invoice_date="2026-02-10",
        invoice_due_date="2026-03-12",
        invoice_tax_rate=10.0,
        invoice_lines=(CaseLine("B-410", "Pompe à engrenages 1 kW", 2, 977.50),),
    ),
    CaseSpec(
        case_key="extra-item",
        title="Article facturé absent du bon de commande",
        scenario=(
            "La facture comporte une ligne de gilets de sécurité qui ne figure sur "
            "aucun bon de commande."
        ),
        category="extra_item",
        expected_decision="request_correction",
        expected_discrepancy_types=("extra_item", "amount_mismatch"),
        expected_explanation=(
            "La facture comporte la ligne C-520 « Gilet haute visibilité » "
            "(5 × 12,00 € = 60,00 €) qui ne figure sur aucun bon de commande : le total "
            "facturé (430,00 € HT) dépasse le total commandé (370,00 € HT). La facture "
            "doit être corrigée avant tout paiement."
        ),
        expected_payable_amount=0.00,
        notes="Article facturé hors commande.",
        vendor=Party("EPI Provence", "3 chemin des Cigales", "13006 Marseille"),
        buyer=BUYER,
        po_number="BC-2026-0004",
        po_date="2026-02-05",
        po_tax_rate=10.0,
        po_lines=(CaseLine("C-510", "Casque de chantier blanc", 20, 18.50),),
        dn_number="BL-2026-0004",
        dn_date="2026-02-12",
        dn_lines=(CaseLine("C-510", "Casque de chantier blanc", 20, 18.50),),
        invoice_number="FA-2026-0004",
        invoice_date="2026-02-16",
        invoice_due_date="2026-03-18",
        invoice_tax_rate=10.0,
        invoice_lines=(
            CaseLine("C-510", "Casque de chantier blanc", 20, 18.50),
            CaseLine("C-520", "Gilet haute visibilité", 5, 12.00),
        ),
    ),
    CaseSpec(
        case_key="missing-item",
        title="Ligne du bon de commande non facturée",
        scenario=(
            "Une ligne du BC (30 lunettes de protection) n'a été ni livrée ni facturée : "
            "la facture est incomplète."
        ),
        category="missing_item",
        expected_decision="pay_partially",
        expected_discrepancy_types=("missing_item", "amount_mismatch"),
        expected_explanation=(
            "La ligne D-620 « Lunettes de protection incolore » (30 × 9,90 € = 297,00 €) "
            "figure au BC mais n'a été ni livrée (absente du BL) ni facturée : le total "
            "facturé (420,00 € HT) est inférieur au total commandé (717,00 € HT). La "
            "ligne conforme livrée et facturée est payable (100 × 4,20 € = 420,00 € HT) ; "
            "la ligne manquante doit être régularisée avec le fournisseur."
        ),
        expected_payable_amount=420.00,
        notes="Ligne du BC non facturée (et non livrée) : seul le montant livré est payable.",
        vendor=Party("Securit'Pro Distribution", "22 avenue Jean Jaurès", "69003 Lyon"),
        buyer=BUYER,
        po_number="BC-2026-0005",
        po_date="2026-02-11",
        po_tax_rate=10.0,
        po_lines=(
            CaseLine("D-610", "Gants anti-coupure niveau 5", 100, 4.20),
            CaseLine("D-620", "Lunettes de protection incolore", 30, 9.90),
        ),
        dn_number="BL-2026-0005",
        dn_date="2026-02-19",
        dn_lines=(CaseLine("D-610", "Gants anti-coupure niveau 5", 100, 4.20),),
        invoice_number="FA-2026-0005",
        invoice_date="2026-02-20",
        invoice_due_date="2026-03-22",
        invoice_tax_rate=10.0,
        invoice_lines=(CaseLine("D-610", "Gants anti-coupure niveau 5", 100, 4.20),),
    ),
    CaseSpec(
        case_key="undelivered-item",
        title="Article facturé mais non livré",
        scenario=(
            "Les 6 capteurs de température sont facturés alors que le bon de livraison "
            "n'atteste que les 4 servomoteurs."
        ),
        category="undelivered_item",
        expected_decision="pay_partially",
        expected_discrepancy_types=("undelivered_item",),
        expected_explanation=(
            "Le BL n'atteste que la livraison de 4 servomoteurs E-710 ; les 6 capteurs "
            "E-720 (270,00 €) sont facturés sans avoir été reçus. Les lignes effectivement "
            "livrées sont payables : 4 × 320,00 € = 1 280,00 € HT."
        ),
        expected_payable_amount=1280.00,
        notes="Ligne facturée sans réception : paiement partiel des lignes livrées.",
        vendor=Party("Automatismes du Rhône", "16 rue de la Villette", "69100 Villeurbanne"),
        buyer=BUYER,
        po_number="BC-2026-0006",
        po_date="2026-02-17",
        po_tax_rate=10.0,
        po_lines=(
            CaseLine("E-710", "Servomoteur 24 V 400 W", 4, 320.00),
            CaseLine("E-720", "Capteur de température Pt100", 6, 45.00),
        ),
        dn_number="BL-2026-0006",
        dn_date="2026-02-25",
        dn_lines=(CaseLine("E-710", "Servomoteur 24 V 400 W", 4, 320.00),),
        invoice_number="FA-2026-0006",
        invoice_date="2026-02-27",
        invoice_due_date="2026-03-29",
        invoice_tax_rate=10.0,
        invoice_lines=(
            CaseLine("E-710", "Servomoteur 24 V 400 W", 4, 320.00),
            CaseLine("E-720", "Capteur de température Pt100", 6, 45.00),
        ),
    ),
    CaseSpec(
        case_key="tax-mismatch",
        title="Taux de TVA facturé non conforme",
        scenario=(
            "La facture applique une TVA de 20 % alors que le BC et le BL sont en TVA 10 %."
        ),
        category="tax",
        expected_decision="request_correction",
        expected_discrepancy_types=("tax_mismatch",),
        expected_explanation=(
            "La facture applique une TVA de 20 % (190,00 €) alors que le BC et la livraison "
            "sont en TVA 10 % (95,00 €) : écart de 10 points, très au-delà de la tolérance de "
            "0,1 %. La facture doit être corrigée sur la TVA avant paiement."
        ),
        expected_payable_amount=0.00,
        notes="Taux de TVA facturé 20 % au lieu de 10 %.",
        vendor=Party("Tapis & Sols Techniques", "5 avenue Aristide Briand", "38000 Grenoble"),
        buyer=BUYER,
        po_number="BC-2026-0007",
        po_date="2026-03-02",
        po_tax_rate=10.0,
        po_lines=(CaseLine("F-810", "Tapis antistatique 1 m²", 10, 95.00),),
        dn_number="BL-2026-0007",
        dn_date="2026-03-08",
        dn_lines=(CaseLine("F-810", "Tapis antistatique 1 m²", 10, 95.00),),
        invoice_number="FA-2026-0007",
        invoice_date="2026-03-09",
        invoice_due_date="2026-04-08",
        invoice_tax_rate=20.0,
        invoice_lines=(CaseLine("F-810", "Tapis antistatique 1 m²", 10, 95.00),),
    ),
    CaseSpec(
        case_key="no-delivery-note",
        title="Facture sans bon de livraison",
        scenario=(
            "Le dossier ne contient aucun bon de livraison : la réception n'est pas "
            "prouvée et le rapprochement à trois voies est impossible."
        ),
        category="delivery",
        expected_decision="request_correction",
        expected_discrepancy_types=("missing_delivery_note", "undelivered_item"),
        expected_explanation=(
            "Aucun bon de livraison n'accompagne le dossier : la réception du chariot "
            "électrique n'est pas prouvée. Le rapprochement à trois voies est donc "
            "incomplet : le moteur signale un BL absent (MISSING_DELIVERY_NOTE) et une "
            "ligne facturée non livrée (UNDELIVERED_ITEM). La facture ne peut pas être "
            "libérée sans preuve de livraison : une attestation de réception (ou une "
            "facture corrigée) est demandée avant paiement."
        ),
        expected_payable_amount=0.00,
        notes="Cas sans BL : la pièce de réception est absente, la facture n'est pas libérée.",
        vendor=Party("Convoyage Express Fret", "9 route de Grenoble", "38000 Grenoble"),
        buyer=BUYER,
        po_number="BC-2026-0008",
        po_date="2026-03-05",
        po_tax_rate=10.0,
        po_lines=(CaseLine("G-910", "Chariot électrique 500 kg", 1, 1850.00),),
        dn_number=None,
        dn_date=None,
        dn_lines=(),
        invoice_number="FA-2026-0008",
        invoice_date="2026-03-11",
        invoice_due_date="2026-04-10",
        invoice_tax_rate=10.0,
        invoice_lines=(CaseLine("G-910", "Chariot électrique 500 kg", 1, 1850.00),),
    ),
    CaseSpec(
        case_key="high-value-escalation",
        title="Écart de prix au-dessus du seuil d'escalade",
        scenario=(
            "Le prix d'un motoréducteur est facturé 10 % plus cher que le BC et la "
            "facture dépasse le seuil d'escalade de 5 000 €."
        ),
        category="escalation",
        expected_decision="escalate",
        expected_discrepancy_types=("price_change", "amount_mismatch"),
        expected_explanation=(
            "Le motoréducteur est facturé 1 320,00 € au lieu de 1 200,00 € (+10 %, hors "
            "tolérance) ; le total facturé (9 140,00 € HT) diffère donc du total commandé "
            "(8 900,00 € HT) et le montant TTC de la facture (10 054,00 €) dépasse le "
            "seuil d'escalade de 5 000,00 € : la décision est remontée à un acheteur "
            "humain avant tout paiement."
        ),
        expected_payable_amount=0.00,
        notes="Montant HT facturé 9 140,00 € > seuil d'escalade 5 000,00 €.",
        vendor=Party("Lignes de Convoyage International", "31 avenue de l'Europe", "69190 Massy"),
        buyer=BUYER,
        po_number="BC-2026-0009",
        po_date="2026-03-16",
        po_tax_rate=10.0,
        po_lines=(
            CaseLine("H-950", "Convoyeur à bande 12 m", 1, 6500.00),
            CaseLine("H-960", "Motoréducteur 1,5 kW", 2, 1200.00),
        ),
        dn_number="BL-2026-0009",
        dn_date="2026-03-24",
        dn_lines=(
            CaseLine("H-950", "Convoyeur à bande 12 m", 1, 6500.00),
            CaseLine("H-960", "Motoréducteur 1,5 kW", 2, 1200.00),
        ),
        invoice_number="FA-2026-0009",
        invoice_date="2026-03-26",
        invoice_due_date="2026-04-25",
        invoice_tax_rate=10.0,
        invoice_lines=(
            CaseLine("H-950", "Convoyeur à bande 12 m", 1, 6500.00),
            CaseLine("H-960", "Motoréducteur 1,5 kW", 2, 1320.00),
        ),
    ),
)


# --------------------------------------------------------------------------- #
# Calculs déterministes
# --------------------------------------------------------------------------- #


def compute_expected_payable(spec: CaseSpec) -> float:
    """Montant payable attendu (HT) pour un cas, d'après ses lignes.

    Règle (identique à ``RuleEngine._partial_amount``, §3 de ``CONTRACTS.md``) :

    * ``pay``            → total HT des lignes facturées ;
    * ``pay_partially``  → pour chaque ligne facturée :
      ``min(quantité facturée, quantité livrée) × prix unitaire facturé`` ;
      si le rapprochement ne comporte **aucune BL** (rapprochement à deux
      voies), la ligne est payée telle que facturée ; si une BL existe mais que
      la ligne n'y figure pas, la ligne n'est **pas** payable (rien n'a été
      reçu) ;
    * ``request_correction`` / ``escalate`` → 0,00 € (aucun montant libéré).

    La valeur est recalculée à partir des données du cas : l'annotation ne peut
    donc pas diverger des documents générés.
    """
    if spec.expected_decision in ("request_correction", "escalate"):
        return 0.0

    delivered = {line.item_number: line.quantity for line in spec.dn_lines}
    total = 0.0
    for line in spec.invoice_lines:
        if spec.has_delivery_note:
            received = delivered.get(line.item_number)
            if received is None:
                # La ligne n'apparaît pas sur le BL : rien n'a été reçu.
                continue
            payable_quantity = min(line.quantity, received)
        else:
            # Rapprochement à deux voies : payable telle que facturée.
            payable_quantity = line.quantity
        if payable_quantity <= 0:
            continue
        total += round(payable_quantity * line.unit_price, 2)
    return round(total, 2)


def validate_spec(spec: CaseSpec) -> None:
    """Vérifie la cohérence interne d'un cas (montants, références, décisions).

    Lève ``ValueError`` si le cas est incohérent : le générateur échoue alors
    plutôt que de produire un jeu de données faux.
    """
    if spec.expected_payable_amount != compute_expected_payable(spec):
        raise ValueError(
            f"[{spec.case_key}] expected_payable_amount incohérent avec les lignes "
            f"({spec.expected_payable_amount} != {compute_expected_payable(spec)})"
        )

    for label, lines, subtotal in (
        ("BC", spec.po_lines, spec.po_subtotal),
        ("Facture", spec.invoice_lines, spec.invoice_subtotal),
    ):
        recomputed = round(sum(line.line_total for line in lines), 2)
        if abs(recomputed - subtotal) > AMOUNT_TOLERANCE:
            raise ValueError(f"[{spec.case_key}] sous-total {label} incohérent")

    if abs(spec.invoice_total - round(spec.invoice_subtotal + spec.invoice_tax_amount, 2)) > AMOUNT_TOLERANCE:
        raise ValueError(f"[{spec.case_key}] total TTC de la facture incohérent")

    if spec.has_delivery_note and not spec.dn_lines:
        raise ValueError(f"[{spec.case_key}] BL présent sans ligne")
    if not spec.has_delivery_note and spec.dn_lines:
        raise ValueError(f"[{spec.case_key}] lignes de BL sans numéro de BL")

    if spec.expected_decision == "pay_partially" and spec.expected_payable_amount <= 0:
        raise ValueError(f"[{spec.case_key}] un paiement partiel doit être > 0")
    if spec.expected_decision in ("request_correction", "escalate") and spec.expected_payable_amount != 0:
        raise ValueError(f"[{spec.case_key}] aucun montant ne doit être libéré")


# --------------------------------------------------------------------------- #
# Formatage
# --------------------------------------------------------------------------- #


def fmt_eur(amount: float) -> str:
    """Formatage monétaire français : ``1 234,56 €``."""
    whole, decimals = f"{amount:,.2f}".split(".")
    return f"{whole.replace(',', ' ')},{decimals} €"


def fmt_qty(quantity: float) -> str:
    """Formatage d'une quantité : ``10``, ``2,5``."""
    text = f"{quantity:.3f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def fmt_date(iso_date: str) -> str:
    """Formatage d'une date ISO : ``12/01/2026``."""
    return datetime.strptime(iso_date, "%Y-%m-%d").strftime("%d/%m/%Y")


# --------------------------------------------------------------------------- #
# Génération des PDF
# --------------------------------------------------------------------------- #


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "EvalTitle", parent=base["Heading1"], fontSize=19, leading=23,
            textColor=ACCENT, spaceAfter=2,
        ),
        "subtitle": ParagraphStyle(
            "EvalSubtitle", parent=base["Normal"], fontSize=9, leading=12,
            textColor=GREY, spaceAfter=12,
        ),
        "cell": ParagraphStyle(
            "EvalCell", parent=base["Normal"], fontSize=8.5, leading=11,
        ),
        "label": ParagraphStyle(
            "EvalLabel", parent=base["Normal"], fontSize=7.5, leading=10,
            textColor=GREY,
        ),
        "total": ParagraphStyle(
            "EvalTotal", parent=base["Normal"], fontSize=10, fontName="Helvetica-Bold",
        ),
        "grand": ParagraphStyle(
            "EvalGrand", parent=base["Normal"], fontSize=12, fontName="Helvetica-Bold",
            alignment=2, textColor=ACCENT,
        ),
    }


def _header_table(pairs: Sequence[tuple[str, str]], styles: dict[str, ParagraphStyle]) -> Table:
    """Tableau d'en-tête : deux paires (libellé, valeur) par ligne."""
    data: list[list[Any]] = []
    for index in range(0, len(pairs), 2):
        chunk = list(pairs[index : index + 2])
        row: list[Any] = []
        for label, value in chunk:
            row.append(Paragraph(f"{label}", styles["label"]))
            row.append(Paragraph(f"<b>{value}</b>", styles["cell"]))
        if len(chunk) == 1:
            row.extend(["", ""])
        data.append(row)

    table = Table(data, colWidths=[30 * mm, 55 * mm, 30 * mm, CONTENT_WIDTH - 115 * mm])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table


def _parties_table(parties: Sequence[tuple[str, str]], styles: dict[str, ParagraphStyle]) -> Table:
    """Bloc adresses (fournisseur / client)."""
    data = [[Paragraph(label, styles["label"]), Paragraph(body, styles["cell"])] for label, body in parties]
    table = Table(data, colWidths=[28 * mm, CONTENT_WIDTH - 28 * mm])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("LINEBELOW", (0, 0), (-1, -2), 0.4, GRID),
            ]
        )
    )
    return table


def _lines_table(
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    numeric_columns: Sequence[int],
    styles: dict[str, ParagraphStyle],
) -> Table:
    """Tableau des lignes de document."""
    data: list[list[Any]] = [[Paragraph(f"<b>{col}</b>", styles["cell"]) for col in columns]]
    for row in rows:
        cells: list[Any] = []
        for index, value in enumerate(row):
            style = styles["cell"]
            if index in numeric_columns:
                style = ParagraphStyle(
                    f"EvalNum{index}", parent=styles["cell"], alignment=2,
                )
            cells.append(Paragraph(value, style))
        data.append(cells)

    table = Table(
        data,
        colWidths=[22 * mm, 74 * mm, 18 * mm, 28 * mm, 32 * mm],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, GRID),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ]
        )
    )
    return table


def _totals_table(totals: Sequence[tuple[str, str]], styles: dict[str, ParagraphStyle]) -> Table:
    """Bloc des totaux aligné à droite."""
    data = [
        [Paragraph(label, styles["cell"]), Paragraph(f"<b>{value}</b>", styles["cell"])]
        for label, value in totals
    ]
    inner = Table(data, colWidths=[45 * mm, 35 * mm], hAlign="RIGHT")
    inner.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    outer = Table([[inner]], colWidths=[CONTENT_WIDTH])
    outer.setStyle(
        TableStyle(
            [
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return outer


def _render_pdf(
    path: Path,
    *,
    title: str,
    subtitle: str,
    header: Sequence[tuple[str, str]],
    parties: Sequence[tuple[str, str]],
    columns: Sequence[str],
    rows: Sequence[Sequence[str]],
    totals: Sequence[tuple[str, str]],
    grand_total: str | None = None,
) -> None:
    """Écrit un document PDF générique (en-tête, adresses, lignes, totaux)."""
    styles = _styles()
    story: list[Any] = [
        Paragraph(title, styles["title"]),
        Paragraph(subtitle, styles["subtitle"]),
        _header_table(header, styles),
        Spacer(1, 6 * mm),
        _parties_table(parties, styles),
        Spacer(1, 6 * mm),
    ]

    numeric_columns = tuple(range(len(columns)))[2:]
    story.append(_lines_table(columns, rows, numeric_columns, styles))
    story.append(Spacer(1, 6 * mm))
    story.append(_totals_table(totals, styles))

    if grand_total:
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(grand_total, styles["grand"]))

    def _on_page(canvas, _doc) -> None:
        canvas.setTitle(title)
        canvas.setSubject(subtitle)
        canvas.setAuthor("Wimbee - InvoiceFlow")
        canvas.setCreator("InvoiceFlow - jeu de données d'évaluation")
        canvas.setProducer("InvoiceFlow")
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GREY)
        canvas.drawString(MARGIN, 10 * mm, "Document synthétique - jeu de données d'évaluation O3")

    # ``invariant=1`` : horodatage et identifiant de document figés, le PDF
    # généré est donc identique d'une exécution à l'autre.
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN,
        bottomMargin=MARGIN,
        invariant=1,
    )
    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)


def _line_rows(lines: Sequence[CaseLine], with_totals: bool = True) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in lines:
        row = [
            line.item_number,
            line.description,
            fmt_qty(line.quantity),
            fmt_eur(line.unit_price),
        ]
        if with_totals:
            row.append(fmt_eur(line.line_total))
        rows.append(row)
    return rows


def write_purchase_order(spec: CaseSpec, directory: Path) -> Path:
    """Génère le bon de commande du cas."""
    path = directory / "purchase_order.pdf"
    header = [
        ("N° BC", spec.po_number),
        ("Date", fmt_date(spec.po_date)),
        ("Fournisseur", spec.vendor.name),
        ("Devise", CURRENCY),
        ("Client", spec.buyer.name),
        ("Conditions de paiement", "Net 30"),
    ]
    parties = [
        ("Fournisseur", spec.vendor.block()),
        ("Client", spec.buyer.block()),
    ]
    totals = [
        ("Total HT", fmt_eur(spec.po_subtotal)),
        (f"TVA ({fmt_qty(spec.po_tax_rate)} %)", fmt_eur(spec.po_tax_amount)),
        ("Total TTC", fmt_eur(spec.po_total)),
    ]
    _render_pdf(
        path,
        title="BON DE COMMANDE",
        subtitle=f"Émis par {spec.buyer.name} - {spec.buyer.city}",
        header=header,
        parties=parties,
        columns=["Référence", "Désignation", "Qté", "P.U. HT", "Total HT"],
        rows=_line_rows(spec.po_lines),
        totals=totals,
        grand_total=f"Montant TTC du BC : {fmt_eur(spec.po_total)}",
    )
    return path


def write_delivery_note(spec: CaseSpec, directory: Path) -> Path | None:
    """Génère le bon de livraison du cas (absent pour les cas sans réception)."""
    if not spec.has_delivery_note:
        return None

    path = directory / "delivery_note.pdf"
    header = [
        ("N° BL", spec.dn_number or ""),
        ("Date", fmt_date(spec.dn_date or "")),
        ("N° BC", spec.po_number),
        ("Date de livraison", fmt_date(spec.dn_date or "")),
        ("Transporteur", "Colissimo Express"),
        ("Reçu par", "M. Perrin - magasin"),
    ]
    parties = [
        ("Fournisseur", spec.vendor.block()),
        ("Livré à", spec.buyer.block()),
    ]
    totals = [("Total livré HT", fmt_eur(spec.dn_subtotal))]
    _render_pdf(
        path,
        title="BON DE LIVRAISON",
        subtitle=f"Bon de livraison chiffré - BC {spec.po_number}",
        header=header,
        parties=parties,
        columns=["Référence", "Désignation", "Qté livrée", "P.U. HT", "Total HT"],
        rows=_line_rows(spec.dn_lines),
        totals=totals,
        grand_total=f"Total livré : {fmt_eur(spec.dn_subtotal)}",
    )
    return path


def write_invoice(spec: CaseSpec, directory: Path) -> Path:
    """Génère la facture fournisseur du cas."""
    path = directory / "invoice.pdf"
    header = [
        ("N° facture", spec.invoice_number),
        ("Date", fmt_date(spec.invoice_date)),
        ("N° BC", spec.po_number),
        ("Échéance", fmt_date(spec.invoice_due_date)),
        ("Fournisseur", spec.vendor.name),
        ("Devise", CURRENCY),
    ]
    parties = [
        ("Fournisseur", spec.vendor.block()),
        ("Facturé à", spec.buyer.block()),
    ]
    totals = [
        ("Total HT", fmt_eur(spec.invoice_subtotal)),
        (f"TVA ({fmt_qty(spec.invoice_tax_rate)} %)", fmt_eur(spec.invoice_tax_amount)),
        ("Total TTC", fmt_eur(spec.invoice_total)),
    ]
    _render_pdf(
        path,
        title="FACTURE",
        subtitle=f"Facture fournisseur {spec.invoice_number} - référence BC {spec.po_number}",
        header=header,
        parties=parties,
        columns=["Référence", "Désignation", "Qté", "P.U. HT", "Total HT"],
        rows=_line_rows(spec.invoice_lines),
        totals=totals,
        grand_total=f"Montant dû : {fmt_eur(spec.invoice_total)}",
    )
    return path


# --------------------------------------------------------------------------- #
# Écriture des annotations
# --------------------------------------------------------------------------- #


def annotation_payload(spec: CaseSpec) -> dict[str, Any]:
    """Annotation (vérité terrain) d'un cas — schéma ``AnnotatedCase``."""
    return {
        "case_key": spec.case_key,
        "title": spec.title,
        "scenario": spec.scenario,
        "category": spec.category,
        "expected_decision": spec.expected_decision,
        "expected_discrepancy_types": list(spec.expected_discrepancy_types),
        "expected_explanation": spec.expected_explanation,
        "expected_payable_amount": spec.expected_payable_amount,
        "notes": spec.notes,
    }


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def generate_case(spec: CaseSpec, cases_dir: Path = CASES_DIR) -> Path:
    """Génère les PDF et l'annotation d'un cas. Retourne le dossier du cas."""
    validate_spec(spec)
    directory = cases_dir / spec.case_key
    directory.mkdir(parents=True, exist_ok=True)

    write_purchase_order(spec, directory)
    write_delivery_note(spec, directory)
    write_invoice(spec, directory)

    annotation = annotation_payload(spec)
    _write_json(directory / "annotation.json", annotation)
    # Miroir de l'annotation à la racine de ``cases/`` (lecture-plate).
    _write_json(cases_dir / f"{spec.case_key}.json", annotation)
    logger.info("Cas '%s' généré dans %s", spec.case_key, directory)
    return directory


def generate_dataset(
    cases_dir: Path = CASES_DIR,
    dataset_file: Path = DATASET_FILE,
) -> dict[str, Any]:
    """Génère l'intégralité du jeu de données (PDF + annotations + structure)."""
    cases_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "dataset_version": DATASET_VERSION,
        "generated_by": "backend/eval/generate_dataset.py",
        "currency": CURRENCY,
        "price_tolerance_pct": PRICE_TOLERANCE_PCT,
        "amount_tolerance": AMOUNT_TOLERANCE,
        "cases": [],
    }
    for spec in CASE_SPECS:
        generate_case(spec, cases_dir)
        payload["cases"].append(spec.to_dict())

    _write_json(dataset_file, payload)
    logger.info(
        "Jeu de données « %s » généré : %d cas, %s",
        DATASET_VERSION,
        len(payload["cases"]),
        dataset_file,
    )
    return payload


def main() -> int:
    """Point d'entrée en ligne de commande."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s - %(message)s",
    )
    generate_dataset()
    return 0


if __name__ == "__main__":  # pragma: no cover - point d'entrée script
    raise SystemExit(main())
