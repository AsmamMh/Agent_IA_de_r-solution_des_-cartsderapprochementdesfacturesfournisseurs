"""Extraction structuree de documents par LLM multimodal (remplace Azure Form Recognizer).

Le modele est force a appeler l'outil ``extract_document`` : le JSON de sortie
est donc deja conforme au schema, ce qui evite tout parsing fragile de texte.

Entree attendue : des **octets d'image** (PNG/JPEG). Le SDK ``openai`` n'envoie
pas de PDF ; c'est donc l'appelant (pipeline d'ingestion) qui convertit le PDF en
image (PyMuPDF) avant d'appeler cette fonction.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from src.services.extraction.prompts import build_user_prompt, get_system_prompt
from src.services.llm.client import LLMClient, LLMNotConfiguredError

logger = logging.getLogger(__name__)

__all__ = [
    "ExtractedLine",
    "ExtractionResult",
    "ExtractionError",
    "EXTRACTION_TOOL_NAME",
    "EXTRACTION_TOOL",
    "extract_document",
]

EXTRACTION_TOOL_NAME = "extract_document"

#: Confiance par defaut quand le modele ne fournit aucun score de confiance.
DEFAULT_CONFIDENCE = 0.8


class ExtractionError(RuntimeError):
    """L'extraction n'a pas pu etre produite (reponse sans appel d'outil, ...)."""


@dataclass
class ExtractedLine:
    """Une ligne d'article extraite d'un document."""

    item_number: str | None
    description: str | None
    quantity: float
    unit_price: float
    line_total: float


@dataclass
class ExtractionResult:
    """Resultat d'une extraction de document (en-tete + lignes)."""

    number: str | None
    vendor_name: str | None
    vendor_address: str | None
    date: str | None
    due_date: str | None
    currency_code: str | None
    subtotal: float | None
    tax_rate: float | None
    tax_amount: float | None
    total_amount: float | None
    po_reference: str | None
    lines: list[ExtractedLine]
    confidence: float
    model: str
    raw: dict = field(default_factory=dict)


def _nullable(description: str) -> dict:
    """Schema JSON d'un champ texte nullable."""
    return {"type": ["string", "null"], "description": description}


def _nullable_number(description: str) -> dict:
    """Schema JSON d'un champ numerique nullable."""
    return {"type": ["number", "null"], "description": description}


#: Schema de l'outil impose au modele : en-tete + lignes.
EXTRACTION_TOOL: dict = {
    "type": "function",
    "function": {
        "name": EXTRACTION_TOOL_NAME,
        "description": (
            "Retourne les champs extraits d'un document fournisseur (en-tete + lignes). "
            "Utilise null pour tout champ absent du document et recopie les montants "
            "tels qu'ils sont imprimes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "number": _nullable("Numero du document tel qu'imprime."),
                "vendor_name": _nullable("Raison sociale du fournisseur."),
                "vendor_address": _nullable("Adresse du fournisseur."),
                "date": _nullable("Date du document au format AAAA-MM-JJ."),
                "due_date": _nullable("Date d'echeance au format AAAA-MM-JJ, sinon null."),
                "currency_code": _nullable("Code devise ISO 4217, sinon null."),
                "subtotal": _nullable_number("Sous-total HT tel qu'imprime."),
                "tax_rate": _nullable_number(
                    "Taux de TVA en pourcentage (ex. 20 pour 20 %, 5.5 pour 5,5 %)."
                ),
                "tax_amount": _nullable_number("Montant de la TVA tel qu'imprime."),
                "total_amount": _nullable_number("Total tel qu'imprime (TTC pour une facture)."),
                "po_reference": _nullable("Reference de commande citee sur le document."),
                "lines": {
                    "type": "array",
                    "description": "Lignes d'articles du document, dans l'ordre d'impression.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "item_number": _nullable("Reference article du fournisseur."),
                            "description": _nullable("Libelle de la ligne."),
                            "quantity": {
                                "type": "number",
                                "description": "Quantite telle qu'imprimee.",
                            },
                            "unit_price": {
                                "type": "number",
                                "description": "Prix unitaire tel qu'imprime.",
                            },
                            "line_total": _nullable_number(
                                "Total de ligne tel qu'imprime ; sinon quantite x prix unitaire."
                            ),
                        },
                        "required": ["quantity", "unit_price"],
                    },
                },
                "confidence": {
                    "type": "number",
                    "description": "Confiance globale de l'extraction, entre 0 et 1.",
                },
                "field_confidence": {
                    "type": "object",
                    "description": (
                        "Score de confiance par champ (nom du champ -> score entre 0 et 1). "
                        "Si fourni, la confiance globale est la moyenne de ces scores."
                    ),
                    "additionalProperties": {"type": "number"},
                },
            },
            "required": ["number", "vendor_name", "date", "currency_code", "total_amount", "lines"],
        },
    },
}


def _to_float(value: Any, default: float | None = None) -> float | None:
    """Conversion tolérante vers un float (accepte les chaines « 1 234,56 »)."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("\u00a0", " ").replace(" ", "")
    if not text:
        return default
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        logger.warning("Valeur numerique illisible : %r", value)
        return default


def _to_str(value: Any) -> str | None:
    """Conversion tolérante vers une chaine (None si vide)."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_lines(raw_lines: Any) -> list[ExtractedLine]:
    """Construit les lignes a partir des arguments bruts de l'appel d'outil."""
    lines: list[ExtractedLine] = []
    if not isinstance(raw_lines, list):
        return lines
    for raw_line in raw_lines:
        if not isinstance(raw_line, dict):
            continue
        quantity = _to_float(raw_line.get("quantity"), 0.0) or 0.0
        unit_price = _to_float(raw_line.get("unit_price"), 0.0) or 0.0
        line_total = _to_float(raw_line.get("line_total"), None)
        if line_total is None:
            line_total = round(quantity * unit_price, 2)
        lines.append(
            ExtractedLine(
                item_number=_to_str(raw_line.get("item_number")),
                description=_to_str(raw_line.get("description")),
                quantity=quantity,
                unit_price=unit_price,
                line_total=line_total,
            )
        )
    return lines


def _parse_confidence(arguments: dict) -> float:
    """Confiance finale : moyenne des scores par champ, sinon score global, sinon 0.8."""
    raw_field_confidence = arguments.get("field_confidence")
    if isinstance(raw_field_confidence, dict) and raw_field_confidence:
        scores = [
            score
            for score in (_to_float(value) for value in raw_field_confidence.values())
            if score is not None
        ]
        if scores:
            confidence = sum(scores) / len(scores)
            return max(0.0, min(1.0, confidence))
    confidence = _to_float(arguments.get("confidence"), None)
    if confidence is None:
        return DEFAULT_CONFIDENCE
    return max(0.0, min(1.0, confidence))


def extract_document(
    file_content: bytes,
    document_type: str,
    *,
    client: LLMClient | None = None,
) -> ExtractionResult:
    """Extraction structuree via LLM multimodal.

    ``file_content`` : octets d'une **IMAGE** (PNG/JPEG). Le caller convertit
    le PDF en image (PyMuPDF) avant l'appel : le SDK ``openai`` n'accepte pas
    les PDF.

    ``document_type`` ∈ {"purchase_order", "delivery_note", "invoice"}.

    Utilise un appel d'outils (function calling) pour garantir un JSON
    conforme : le schema de l'outil décrit l'en-tete + les lignes.

    Leve ``LLMNotConfiguredError`` si ``LLM_ENABLED=false`` ou si aucune cle
    API n'est configuree.
    """
    llm = client if client is not None else LLMClient()
    if not getattr(llm, "is_configured", True):
        raise LLMNotConfiguredError(
            "LLM non configure : extraction impossible sans cle API (LLM_API_KEY)."
        )

    messages = [
        {"role": "system", "content": get_system_prompt(document_type)},
        {"role": "user", "content": build_user_prompt(document_type)},
    ]

    response = llm.chat(
        messages,
        tools=[EXTRACTION_TOOL],
        tool_choice={"type": "function", "function": {"name": EXTRACTION_TOOL_NAME}},
        images=[file_content],
    )

    if not response.tool_calls:
        raise ExtractionError(
            "Le modele n'a pas appele l'outil d'extraction "
            f"(content={ (response.content or '')[:200]!r} )."
        )

    arguments = response.tool_calls[0].arguments or {}
    if not isinstance(arguments, dict):
        arguments = {}

    lines = _parse_lines(arguments.get("lines"))
    total_amount = _to_float(arguments.get("total_amount"), None)
    if total_amount is None:
        total_amount = round(sum(line.line_total for line in lines), 2)

    return ExtractionResult(
        number=_to_str(arguments.get("number")),
        vendor_name=_to_str(arguments.get("vendor_name")),
        vendor_address=_to_str(arguments.get("vendor_address")),
        date=_to_str(arguments.get("date")),
        due_date=_to_str(arguments.get("due_date")),
        currency_code=_to_str(arguments.get("currency_code")),
        subtotal=_to_float(arguments.get("subtotal"), None),
        tax_rate=_to_float(arguments.get("tax_rate"), None),
        tax_amount=_to_float(arguments.get("tax_amount"), None),
        total_amount=total_amount,
        po_reference=_to_str(arguments.get("po_reference")),
        lines=lines,
        confidence=_parse_confidence(arguments),
        model=response.model,
        raw=arguments,
    )
