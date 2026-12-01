"""Outils de l'agent de resolution d'ecarts (function calling).

Chaque outil est decrit par un schema JSON-Schema compatible OpenAI et par une
implementation Python. Les outils qui lisent la base de donnees ont besoin de la
``Session`` : ils sont donc construits via la factory ``build_tools(db, reconciliation)``
qui renvoie ``(schemas_openai, mapping_nom_vers_callable)``.

Aucun import de ``services.reconciliation`` : les donnees sont lues via les
relations SQLAlchemy du modele ``Reconciliation`` (``lines``, ``discrepancies``).
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy.orm import Session

from src.core.config import settings
from src.models.document import Document
from src.models.reconciliation import Reconciliation
from src.services.agent.prompts import DECISION_ACTIONS
from src.services.storage import storage_service

logger = logging.getLogger(__name__)

__all__ = [
    "ToolValidationError",
    "TOOL_SCHEMAS",
    "TOOL_GET_RECONCILIATION_LINES",
    "TOOL_GET_DISCREPANCIES",
    "TOOL_GET_DOCUMENT_TEXT",
    "TOOL_GET_TOLERANCES",
    "TOOL_COMPUTE_PAYABLE_AMOUNT",
    "TOOL_PROPOSE_DECISION",
    "build_tools",
]

#: Une implementation d'outil recoit les arguments (dict) et renvoie un objet JSON-safe.
ToolHandler = Callable[[dict], Any]

#: Nombre maximal de caracteres de texte renvoye par `get_document_text`.
MAX_DOCUMENT_TEXT_CHARS = 20000


class ToolValidationError(ValueError):
    """Les arguments fournis par le modele sont invalides."""


# --------------------------------------------------------------------------
# Schemas OpenAI
# --------------------------------------------------------------------------
def _function_schema(name: str, description: str, parameters: dict) -> dict:
    """Construit un schema d'outil au format OpenAI function-calling."""
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }


_RECONCILIATION_ID_PARAM = {
    "type": "string",
    "description": "Identifiant du rapprochement analyse.",
}

TOOL_GET_RECONCILIATION_LINES = _function_schema(
    "get_reconciliation_lines",
    "Recupere les lignes du rapprochement : quantites et prix commandes, livres et "
    "factures, variances et statut de chaque ligne.",
    {
        "type": "object",
        "properties": {"reconciliation_id": _RECONCILIATION_ID_PARAM},
        "required": ["reconciliation_id"],
    },
)

TOOL_GET_DISCREPANCIES = _function_schema(
    "get_discrepancies",
    "Recupere les ecarts detectes par le moteur de regles sur ce rapprochement "
    "(type, severite, message, article concerne).",
    {
        "type": "object",
        "properties": {"reconciliation_id": _RECONCILIATION_ID_PARAM},
        "required": ["reconciliation_id"],
    },
)

TOOL_GET_DOCUMENT_TEXT = _function_schema(
    "get_document_text",
    "Recupere le texte brut d'un document source (bon de commande, bon de livraison, "
    "facture) pour verifier une information.",
    {
        "type": "object",
        "properties": {
            "document_id": {
                "type": "string",
                "description": "Identifiant du document (fourni dans le contexte initial).",
            }
        },
        "required": ["document_id"],
    },
)

TOOL_GET_TOLERANCES = _function_schema(
    "get_tolerances",
    "Retourne les tolerances en vigueur (quantite, prix, montant, TVA, seuil d'escalade).",
    {"type": "object", "properties": {}},
)

TOOL_COMPUTE_PAYABLE_AMOUNT = _function_schema(
    "compute_payable_amount",
    "Calcule le montant payable propose : somme des lignes facturees dont la quantite "
    "facturee est inferieure ou egale a la quantite livree. Vaut 0 si aucun bon de "
    "livraison n'est rattache.",
    {
        "type": "object",
        "properties": {"reconciliation_id": _RECONCILIATION_ID_PARAM},
        "required": ["reconciliation_id"],
    },
)

TOOL_PROPOSE_DECISION = _function_schema(
    "propose_decision",
    "Appel FINAL : propose la decision de resolution. A appeler une seule fois, apres "
    "l'analyse complete.",
    {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": list(DECISION_ACTIONS),
                "description": (
                    "Une seule action parmi : pay (payer integralement), pay_partially "
                    "(payer la part livree), request_correction (demander une facture "
                    "corrigee), escalate (arbitrage humain)."
                ),
            },
            "rationale": {
                "type": "string",
                "description": (
                    "Explication en francais de chaque ecart et de la decision, en "
                    "termes metier clairs, pour un acheteur non technique."
                ),
            },
            "proposed_amount": {
                "type": "number",
                "minimum": 0,
                "description": "Montant propose au paiement (>= 0), repris des donnees.",
            },
            "confidence": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "Confiance de l'agent dans sa proposition, entre 0 et 1.",
            },
            "requires_human": {
                "type": "boolean",
                "description": "True si une validation humaine est obligatoire.",
            },
            "detected_types": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Types d'ecarts constates (ex. quantity_mismatch).",
            },
        },
        "required": [
            "action",
            "rationale",
            "proposed_amount",
            "confidence",
            "requires_human",
            "detected_types",
        ],
    },
)

#: Tous les schemas d'outils, dans l'ordre de presentation au modele.
TOOL_SCHEMAS: list[dict] = [
    TOOL_GET_RECONCILIATION_LINES,
    TOOL_GET_DISCREPANCIES,
    TOOL_GET_DOCUMENT_TEXT,
    TOOL_GET_TOLERANCES,
    TOOL_COMPUTE_PAYABLE_AMOUNT,
    TOOL_PROPOSE_DECISION,
]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _to_float(value: Any, default: float | None = None) -> float | None:
    """Conversion tolérante vers un float (accepte « 1 234,56 »)."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("\u00a0", " ").replace(" ", "")
    if not text:
        return default
    try:
        return float(text.replace(",", "."))
    except ValueError:
        logger.warning("Valeur numerique illisible : %r", value)
        return default


def _enum_value(value: Any) -> Any:
    """Valeur texte d'un enum SQLAlchemy (``DiscrepancyType``...), sinon brut."""
    if value is None:
        return None
    return getattr(value, "value", value)


def _extract_text(content: bytes) -> str:
    """Texte d'un fichier : PDF via PyMuPDF, sinon decodage direct."""
    if not content:
        return ""
    if content[:4] == b"%PDF":
        try:
            import fitz

            doc = fitz.open(stream=content, filetype="pdf")
            try:
                return "\n".join(page.get_text() for page in doc)
            finally:
                doc.close()
        except Exception as exc:  # pragma: no cover - depends on the file
            logger.warning("Extraction du texte PDF impossible : %s", exc)
            return ""
    return content.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------
def build_tools(
    db: Session, reconciliation: Reconciliation
) -> tuple[list[dict], dict[str, ToolHandler]]:
    """Construit les schemas et les implementations des outils de l'agent.

    :param db: session SQLAlchemy courante.
    :param reconciliation: rapprochement analyse (lecture seule).
    :return: ``(schemas_openai, {nom_outil: callable})``.
    """
    reconciliation_id = reconciliation.id

    def _check_reconciliation_id(args: dict) -> None:
        """Ignore un identifiant errone : l'agent raisonne sur un seul rapprochement."""
        given = str(args.get("reconciliation_id") or "").strip()
        if given and given != reconciliation_id:
            logger.warning(
                "Identifiant de rapprochement incoherent (%s au lieu de %s) : "
                "l'agent continue sur le rapprochement courant.",
                given,
                reconciliation_id,
            )

    def get_reconciliation_lines(args: dict) -> Any:
        """Lignes du rapprochement (quantites, prix, variances, statut)."""
        _check_reconciliation_id(args)
        lines: list[dict] = []
        for line in reconciliation.lines:
            lines.append(
                {
                    "line_number": line.line_number,
                    "item_number": line.item_number,
                    "description": line.description,
                    "po_quantity": _to_float(line.po_quantity),
                    "delivered_quantity": _to_float(line.delivered_quantity),
                    "invoiced_quantity": _to_float(line.invoiced_quantity),
                    "po_unit_price": _to_float(line.po_unit_price),
                    "invoice_unit_price": _to_float(line.invoice_unit_price),
                    "po_line_total": _to_float(line.po_line_total),
                    "delivered_line_total": _to_float(line.delivered_line_total),
                    "invoice_line_total": _to_float(line.invoice_line_total),
                    "quantity_variance": _to_float(line.quantity_variance),
                    "price_variance": _to_float(line.price_variance),
                    "amount_variance": _to_float(line.amount_variance),
                    "status": line.status,
                    "currency_code": line.currency_code,
                }
            )
        return {
            "reconciliation_id": reconciliation_id,
            "total_po_amount": _to_float(reconciliation.total_po_amount),
            "total_delivery_amount": _to_float(reconciliation.total_delivery_amount),
            "total_invoice_amount": _to_float(reconciliation.total_invoice_amount),
            "total_difference": _to_float(reconciliation.total_difference),
            "lines": lines,
        }

    def get_discrepancies(args: dict) -> Any:
        """Ecartes detectes par les regles sur ce rapprochement."""
        _check_reconciliation_id(args)
        items: list[dict] = []
        for discrepancy in reconciliation.discrepancies:
            items.append(
                {
                    "type": _enum_value(discrepancy.type),
                    "severity": _enum_value(discrepancy.severity),
                    "item_number": discrepancy.item_number,
                    "description": discrepancy.description,
                    "message": discrepancy.message,
                    "po_value": discrepancy.po_value,
                    "invoice_value": discrepancy.invoice_value,
                    "delivery_value": discrepancy.delivery_value,
                    "detected_by": discrepancy.detected_by,
                }
            )
        return {
            "reconciliation_id": reconciliation_id,
            "count": len(items),
            "discrepancies": items,
        }

    def get_document_text(args: dict) -> Any:
        """Texte brut d'un document source."""
        document_id = str(args.get("document_id") or "").strip()
        if not document_id:
            raise ToolValidationError("document_id est obligatoire.")
        document = db.get(Document, document_id)
        if document is None:
            raise ToolValidationError(f"Document {document_id} introuvable.")
        try:
            content = storage_service.get_file(document.file_path)
        except Exception as exc:
            raise ToolValidationError(
                f"Impossible de lire le fichier du document {document_id} : {exc}"
            ) from exc
        text = _extract_text(content)
        truncated = len(text) > MAX_DOCUMENT_TEXT_CHARS
        if truncated:
            text = text[:MAX_DOCUMENT_TEXT_CHARS]
        return {
            "document_id": document.id,
            "file_name": document.file_name,
            "document_type": _enum_value(document.document_type),
            "truncated": truncated,
            "text": text,
        }

    def get_tolerances(args: dict) -> Any:
        """Tolerances en vigueur."""
        return settings.tolerances.model_dump()

    def compute_payable_amount(args: dict) -> Any:
        """Montant payable : uniquement la partie reellement livree.

        Regle « payer la seule partie recue », identique a celle du moteur de
        regles (reference de l'evaluation) pour que les deux bras de
        l'evaluation restent comparables :

        - si un BL est rattache : pour chaque ligne facturee on ne paie que
          ``min(quantite facturee, quantite livree)`` au prix unitaire de la
          facture ;
        - si aucun BL n'est rattache : le rapprochement a trois voies est
          incomplet, la quantite recue ne peut pas etre prouvee et le montant
          payable propose est 0 (le moteur de regles classe ce cas en
          ``request_correction``).

        Une ligne presente sur la facture mais absente du BL n'est pas payable :
        rien n'a ete recu sur cette ligne.
        """
        _check_reconciliation_id(args)
        currency_code = None
        for line in reconciliation.lines:
            if line.currency_code:
                currency_code = line.currency_code
                break
        if currency_code is None and reconciliation.invoice is not None:
            currency_code = reconciliation.invoice.currency_code

        has_delivery_note = reconciliation.delivery_note_id is not None

        detail: list[dict] = []
        total = 0.0
        for line in reconciliation.lines:
            invoiced_quantity = _to_float(line.invoiced_quantity)
            delivered_quantity = _to_float(line.delivered_quantity)
            invoiced_total = _to_float(line.invoice_line_total)
            unit_price = _to_float(line.invoice_unit_price) or 0.0
            entry = {
                "line_number": line.line_number,
                "item_number": line.item_number,
                "invoiced_quantity": invoiced_quantity,
                "delivered_quantity": delivered_quantity,
                "invoice_line_total": invoiced_total,
            }
            if invoiced_quantity is None:
                entry.update({"included": False, "reason": "ligne non facturee"})
            elif not has_delivery_note:
                # Rapprochement a trois voies incomplet : rien n'est payable.
                entry.update(
                    {
                        "included": False,
                        "reason": "aucun BL rattache : rapprochement a trois voies incomplet",
                    }
                )
            elif delivered_quantity is None:
                entry.update(
                    {
                        "included": False,
                        "reason": "ligne absente du BL : rien n'a ete recu",
                    }
                )
            else:
                payable_quantity = min(invoiced_quantity, delivered_quantity)
                if payable_quantity <= 0:
                    entry.update({"included": False, "reason": "rien n'a ete recu"})
                else:
                    amount = (
                        round(payable_quantity * unit_price, 2)
                        if unit_price
                        else round(invoiced_total or 0.0, 2)
                    )
                    total += amount
                    entry.update(
                        {
                            "included": True,
                            "reason": "paiement de la seule partie recue",
                            "payable_quantity": payable_quantity,
                            "amount": round(amount, 2),
                        }
                    )
            detail.append(entry)

        return {
            "reconciliation_id": reconciliation_id,
            "has_delivery_note": has_delivery_note,
            "payable_amount": round(total, 2),
            "currency_code": currency_code,
            "detail": detail,
        }

    def propose_decision(args: dict) -> Any:
        """Appel final : validation et normalisation de la decision proposee."""
        action = str(args.get("action") or "").strip().lower()
        if action not in DECISION_ACTIONS:
            raise ToolValidationError(
                f"action invalide : {action!r}. Valeurs autorisees : "
                f"{', '.join(DECISION_ACTIONS)}."
            )

        rationale = str(args.get("rationale") or "").strip()
        if not rationale:
            raise ToolValidationError(
                "rationale est obligatoire : explique chaque ecart et la decision."
            )

        amount = _to_float(args.get("proposed_amount"), None)
        if amount is None:
            raise ToolValidationError(
                "proposed_amount est obligatoire (nombre >= 0 issu des donnees)."
            )
        if amount < 0:
            raise ToolValidationError("proposed_amount doit etre >= 0.")

        confidence = _to_float(args.get("confidence"), None)
        if confidence is None:
            raise ToolValidationError("confidence est obligatoire (nombre entre 0 et 1).")
        if not 0.0 <= confidence <= 1.0:
            raise ToolValidationError("confidence doit etre comprise entre 0 et 1.")

        raw_requires_human = args.get("requires_human", True)
        if isinstance(raw_requires_human, bool):
            requires_human = raw_requires_human
        else:
            requires_human = str(raw_requires_human).strip().lower() in (
                "true",
                "1",
                "yes",
                "oui",
            )

        raw_types = args.get("detected_types") or []
        if not isinstance(raw_types, list):
            raw_types = [raw_types]
        detected_types = [
            str(item).strip().lower() for item in raw_types if str(item).strip()
        ]

        return {
            "final": True,
            "action": action,
            "rationale": rationale,
            "proposed_amount": round(amount, 2),
            "confidence": confidence,
            "requires_human": requires_human,
            "detected_types": detected_types,
        }

    mapping: dict[str, ToolHandler] = {
        "get_reconciliation_lines": get_reconciliation_lines,
        "get_discrepancies": get_discrepancies,
        "get_document_text": get_document_text,
        "get_tolerances": get_tolerances,
        "compute_payable_amount": compute_payable_amount,
        "propose_decision": propose_decision,
    }

    return list(TOOL_SCHEMAS), mapping
