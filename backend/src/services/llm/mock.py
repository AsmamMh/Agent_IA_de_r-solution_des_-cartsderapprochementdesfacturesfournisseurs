"""LLM simulé (mode hors ligne) pour la démonstration et la CI.

Ce module fournit un *faux* modèle OpenAI-compatible : il rejoue la boucle
d'appel d'outils de l'agent sans aucun appel réseau, en s'appuyant uniquement
sur les observations déjà produites par les outils (écarts, lignes, tolérances,
montant payable).

Objectif : rendre la chaîne complète — agent → outils → décision → validation
humaine → piste d'audit — **exécutable et vérifiable sans clé LLM**
(démo hors ligne, intégration continue, environnement de recette).

Ce que ce mode n'est **pas** : une mesure du gain de l'agent (objectif O4).
Les chiffres produits en mode ``mock`` mesurent la chaîne, pas la qualité
d'un modèle. Le rapport d'évaluation doit donc être rejoué avec un LLM réel
(``LLM_MODE=real`` + ``LLM_API_KEY``) pour être publiable.

La politique de décision simulée est **identique** à celle du moteur de
règles (qui sert de référence à l'évaluation, cf. ``rule_engine.decide``) :
le mode simulé valide la mécanique, il ne pretends pas etre plus fin que les
règles. L'intérêt mesurable de l'agent reste l'explication, la trace de
raisonnement et la triplicature des dossiers pour arbitrage humain.

Activation : variable d'environnement ``LLM_MODE=mock``.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from src.services.llm.client import LLMClient, LLMNotConfiguredError, LLMResponse, ToolCall

logger = logging.getLogger(__name__)

__all__ = ["MOCK_MODEL_NAME", "mock_chat", "is_mock_mode"]

#: Nom de modèle reported dans les traces, la base et les rapports : il rend
#: impossible de confondre une exécution simulée avec une exécution réelle.
MOCK_MODEL_NAME = "mock-simulation"

#: Types d'ecarts qui imposent une correction de la facture (miroir de
#: ``rule_engine._CORRECTION_TYPES``).
_CORRECTION_TYPES = frozenset(
    {
        "price_change",
        "extra_item",
        "tax_mismatch",
        "currency_mismatch",
        "amount_mismatch",
        "missing_delivery_note",
    }
)

#: Types d'ecarts qui imposent un paiement partiel (miroir de
#: ``rule_engine._PARTIAL_TYPES``).
_PARTIAL_TYPES = frozenset(
    {
        "quantity_mismatch",
        "partial_delivery",
        "undelivered_item",
        "missing_item",
    }
)

#: Outils de lecture appeles par le modele simule, dans l'ordre.
_READ_TOOLS = (
    "get_reconciliation_lines",
    "get_discrepancies",
    "get_tolerances",
    "compute_payable_amount",
)


def is_mock_mode() -> bool:
    """Vrai si le mode simule est actif (``LLM_MODE=mock``)."""
    from src.core.config import settings

    return str(getattr(settings, "LLM_MODE", "real")).strip().lower() == "mock"


def _tool_names(tools: list[dict] | None) -> list[str]:
    """Noms des outils disponibles dans les schemas OpenAI."""
    names: list[str] = []
    for schema in tools or []:
        function = schema.get("function") if isinstance(schema, dict) else None
        name = (function or {}).get("name")
        if name:
            names.append(str(name))
    return names


def _collect_observations(messages: list[dict]) -> dict[str, Any]:
    """Rassemble les observations d'outils deja presentes dans la conversation."""
    observations: dict[str, Any] = {}
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        name = str(message.get("name") or "")
        content = message.get("content")
        if not name:
            continue
        try:
            observations[name] = json.loads(content) if isinstance(content, str) else content
        except (ValueError, TypeError):
            logger.debug("Observation illisible pour l'outil %s", name)
            observations[name] = {}
    return observations


def _to_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _money(value: float) -> str:
    """Formatage monetaire francais (2 decimales, virgule)."""
    return f"{value:,.2f}".replace(",", " ").replace(".", ",") + " EUR"


def _build_rationale(
    discrepancies: list[dict],
    action: str,
    amount: float,
    total_invoice: float,
    payable_detail: list[dict],
) -> str:
    """Explication en francais, dans le style attendu d'un acheteur."""
    if not discrepancies:
        return (
            f"Rapprochement conforme : les trois pieces (bon de commande, bon de "
            f"livraison, facture) concordent sur les quantites et les prix unitaires. "
            f"Aucun ecart detecte, la facture est payable en integralite pour "
            f"{_money(amount)} HT."
        )

    details = "; ".join(
        str(item.get("message") or item.get("description") or item.get("type"))
        for item in discrepancies
    )
    header = (
        f"{len(discrepancies)} ecart(s) detecte(s) entre le bon de commande, le bon de "
        f"livraison et la facture : {details}."
    )

    if action == "request_correction":
        return (
            f"{header} La facture ne peut pas etre liberee en l'etat : le fournisseur doit "
            f"emettre une facture corrigee (ou un avoir) avant tout paiement. Aucun "
            f"montant n'est propose au paiement sur le total facture de {_money(total_invoice)} HT."
        )
    if action == "pay_partially":
        paid = "; ".join(
            f"{item.get('item_number') or 'ligne'} : {_money(_to_float(item.get('amount')))}"
            for item in payable_detail
            if item.get("included")
        )
        return (
            f"{header} Conformement a la regle « payer la seule partie recue », le montant "
            f"propose au paiement est de {_money(amount)} HT ({paid}). "
            f"Le solde de {_money(total_invoice - amount)} HT reste bloque jusqu'a "
            f"regularisation de la livraison ou correction de la facture."
        )
    if action == "escalate":
        return (
            f"{header} Le montant facture depasse le seuil d'escalade : le dossier est "
            f"remonte a un acheteur humain pour arbitrage. Aucun montant n'est propose "
            f"au paiement sur le total facture de {_money(total_invoice)} HT."
        )
    return f"{header} La facture est payable en integralite pour {_money(amount)} HT."


def _decide(observations: dict[str, Any]) -> dict[str, Any]:
    """Applique la politique de decision (miroir du moteur de regles)."""
    lines_observation = observations.get("get_reconciliation_lines") or {}
    discrepancies_observation = observations.get("get_discrepancies") or {}
    payable_observation = observations.get("compute_payable_amount") or {}
    tolerances = observations.get("get_tolerances") or {}

    lines = lines_observation.get("lines") or []
    discrepancies = discrepancies_observation.get("discrepancies") or []
    total_invoice = _to_float(lines_observation.get("total_invoice_amount"))
    total_po = _to_float(lines_observation.get("total_po_amount"))

    types = [
        str(item.get("type") or "").strip().lower()
        for item in discrepancies
        if str(item.get("type") or "").strip()
    ]

    invoice_lines_total = sum(
        _to_float(line.get("invoice_line_total")) for line in lines
    )

    if not types:
        action = "pay"
        amount = invoice_lines_total
        requires_human = False
        confidence = 1.0
    else:
        correction_types = {value for value in types if value in _CORRECTION_TYPES}
        partial_types = {value for value in types if value in _PARTIAL_TYPES}

        # Un ecart de total qui n'est que la somme des ecarts de quantite n'est
        # pas bloquant : il ne fait pas double emploi.
        quantity_items = {
            str(item.get("item_number") or "").strip().lower()
            for item in discrepancies
            if str(item.get("type") or "").strip().lower() in _PARTIAL_TYPES
        }
        explained = sum(
            _to_float(line.get("amount_variance"))
            for line in lines
            if str(line.get("item_number") or "").strip().lower() in quantity_items
        )
        difference = total_invoice - total_po
        amount_tolerance = _to_float(tolerances.get("amount_tolerance"), 0.01)
        amount_explained = abs(difference - explained) <= amount_tolerance
        blocking = {
            value
            for value in correction_types
            if value != "amount_mismatch" or not amount_explained
        }

        if blocking:
            action = "request_correction"
            amount = 0.0
            requires_human = True
        elif partial_types:
            action = "pay_partially"
            amount = _to_float(payable_observation.get("payable_amount"))
            requires_human = True
        else:  # pragma: no cover - filet de securite
            action = "request_correction"
            amount = 0.0
            requires_human = True

        discrepant_items = {
            str(item.get("item_number") or "").strip().lower()
            for item in discrepancies
            if item.get("item_number")
        }
        share = (len(discrepant_items) / len(lines)) if lines else 1.0
        confidence = round(max(0.6, min(0.9, 0.9 - 0.3 * share)), 2)

    threshold = _to_float(tolerances.get("escalation_threshold_amount"), 5000.0)
    if total_invoice > threshold:
        action = "escalate"
        amount = 0.0
        requires_human = True
        confidence = min(confidence, 0.5)

    rationale = _build_rationale(
        discrepancies=discrepancies,
        action=action,
        amount=amount,
        total_invoice=total_invoice,
        payable_detail=payable_observation.get("detail") or [],
    )

    return {
        "action": action,
        "rationale": rationale,
        "proposed_amount": round(amount, 2),
        "confidence": confidence,
        "requires_human": requires_human,
        "detected_types": sorted(set(types)),
    }


def mock_chat(
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    model: str = MOCK_MODEL_NAME,
    **_: Any,
) -> LLMResponse:
    """Reponse simulee d'un appel chat.

    Le modele simule appelle d'abord les outils de lecture (une seule fois
    chacun), puis l'outil final ``propose_decision`` avec la decision calculee
    a partir des observations.
    """
    available = _tool_names(tools)
    if "extract_document" in available:
        raise LLMNotConfiguredError(
            "Le mode simule (LLM_MODE=mock) ne couvre pas l'extraction de documents : "
            "elle requiert un LLM multimodal reel (LLM_MODE=real + LLM_API_KEY) ou la "
            "saisie de donnees structurees via l'API des entites."
        )

    observations = _collect_observations(messages)

    pending = [
        name
        for name in _READ_TOOLS
        if name in available and name not in observations
    ]
    if pending:
        calls = [
            ToolCall(id=f"call_mock_{index}", name=name, arguments={})
            for index, name in enumerate(pending, start=1)
        ]
        return LLMResponse(
            content=None,
            tool_calls=calls,
            model=model,
            tokens_in=0,
            tokens_out=0,
            cost_usd=0.0,
            latency_ms=0,
            raw={"mock": True, "phase": "lecture"},
        )

    decision = _decide(observations)
    return LLMResponse(
        content=None,
        tool_calls=[
            ToolCall(
                id="call_mock_decision",
                name="propose_decision",
                arguments=decision,
            )
        ],
        model=model,
        tokens_in=0,
        tokens_out=0,
        cost_usd=0.0,
        latency_ms=0,
        raw={"mock": True, "phase": "decision"},
    )


def build_mock_client() -> LLMClient:  # pragma: no cover - utilitaire
    """Construit un client configure pour le mode simule."""
    from src.core.config import settings

    client = LLMClient(model=MOCK_MODEL_NAME)
    client.api_key = client.api_key or "mock"
    _ = settings
    return client
