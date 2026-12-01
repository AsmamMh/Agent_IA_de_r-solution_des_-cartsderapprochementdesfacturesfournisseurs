"""Métriques d'évaluation du rapprochement à trois voies (objectif O4).

Ce module ne dépend que de la bibliothèque standard : il est importable et
testable sans base de données, sans LLM et sans réseau.

Vocabulaire :

* **décision** — l'action proposée pour une facture : ``pay``,
  ``pay_partially``, ``request_correction`` ou ``escalate`` (valeurs de
  ``src.models.decision.DecisionAction``) ;
* **approbation** — une décision qui libère de l'argent sans escalade
  (``pay`` ou ``pay_partially``) ;
* **type d'écart** — une valeur de ``src.models.reconciliation.DiscrepancyType``
  (par exemple ``partial_delivery``).

La normalisation des types d'écarts accepte indifféremment la valeur de
l'énumération (``partial_delivery``) et son nom de membre
(``PARTIAL_DELIVERY``) : les deux écritures désignent le même écart.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

__all__ = [
    "CaseOutcome",
    "aggregate",
    "compare_runs",
    "is_false_approval",
    "normalize_decision",
    "normalize_discrepancy_types",
    "precision_recall",
]

#: Décisions qui libèrent de l'argent (approbation).
APPROVING_DECISIONS: tuple[str, ...] = ("pay", "pay_partially")

#: Décisions qui ne libèrent rien et demandent une action externe.
BLOCKING_DECISIONS: tuple[str, ...] = ("request_correction", "escalate")

#: Tolérance (en unités monetaires) sur la comparaison des montants.
AMOUNT_TOLERANCE = 0.01

#: Repli utilisé si ``src.models`` n'est pas importable (pas de configuration
#: de base de données). Doit rester synchronisé avec
#: ``src.models.reconciliation.DiscrepancyType``.
_FALLBACK_DISCREPANCY_TYPES: tuple[str, ...] = (
    "quantity_mismatch",
    "price_change",
    "missing_item",
    "extra_item",
    "undelivered_item",
    "partial_delivery",
    "tax_mismatch",
    "currency_mismatch",
    "unexpected_fee",
    "missing_delivery_note",
    "amount_mismatch",
)

#: Sens de lecture des métriques : ``True`` si une valeur plus haute est
#: meilleure, ``False`` si une valeur plus basse est meilleure.
HIGHER_IS_BETTER: dict[str, bool] = {
    "decision_accuracy": True,
    "discrepancy_precision": True,
    "discrepancy_recall": True,
    "false_approval_rate": False,
    "human_intervention_rate": False,
    "escalation_rate": False,
    "mean_latency_ms": False,
    "p95_latency_ms": False,
    "total_cost_usd": False,
    "mean_cost_usd": False,
}


def _known_discrepancy_types() -> set[str]:
    """Ensemble des types d'écarts valides (source : ``DiscrepancyType``)."""
    try:  # pragma: no cover - dépend de la configuration applicative
        from src.models.reconciliation import DiscrepancyType

        return {member.value for member in DiscrepancyType}
    except Exception:  # pragma: no cover - repli hors contexte applicatif
        return set(_FALLBACK_DISCREPANCY_TYPES)


def normalize_decision(value: Any) -> str:
    """Normalise une décision : ``"PAY"``, ``DecisionAction.PAY`` -> ``"pay"``."""
    if value is None:
        return ""
    raw = getattr(value, "value", value)
    return str(raw).strip().lower()


def normalize_discrepancy_types(values: Iterable[Any] | None) -> list[str]:
    """Normalise une liste de types d'écarts (ensemble, ordre conservé).

    Accepte ``"partial_delivery"`` comme ``"PARTIAL_DELIVERY"`` et supprime
    les doublons.
    """
    if not values:
        return []
    known = _known_discrepancy_types()
    compact = {value.replace("_", ""): value for value in known}
    normalized: list[str] = []
    for value in values:
        raw = getattr(value, "value", value)
        token = str(raw).strip().lower().replace(" ", "_").replace("-", "_")
        if not token:
            continue
        if token not in known:
            candidate = compact.get(token.replace("_", ""))
            if candidate is not None:
                token = candidate
        if token not in normalized:
            normalized.append(token)
    return normalized


@dataclass
class CaseOutcome:
    """Résultat de l'évaluation d'un cas, pour un bras donné du protocole.

    ``predicted_decision`` / ``expected_decision`` valent ``"pay"``,
    ``"pay_partially"``, ``"request_correction"`` ou ``"escalate"``.
    ``error`` est renseigné (et ``decision_correct`` vaut ``False``) lorsque le
    cas n'a pas pu être traité (LLM non configuré, import manquant, ...).
    """

    case_key: str
    predicted_decision: str
    expected_decision: str
    decision_correct: bool
    detected_types: list[str]
    expected_types: list[str]
    approved: bool
    requires_human: bool
    escalated: bool
    proposed_amount: float | None
    expected_payable_amount: float | None
    cost_usd: float
    latency_ms: int
    tokens_in: int
    tokens_out: int
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Version JSON-sérialisable de l'issue du cas."""
        return {
            "case_key": self.case_key,
            "predicted_decision": self.predicted_decision,
            "expected_decision": self.expected_decision,
            "decision_correct": self.decision_correct,
            "detected_types": list(self.detected_types),
            "expected_types": list(self.expected_types),
            "approved": self.approved,
            "requires_human": self.requires_human,
            "escalated": self.escalated,
            "proposed_amount": self.proposed_amount,
            "expected_payable_amount": self.expected_payable_amount,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "error": self.error,
        }


def precision_recall(detected: list[str], expected: list[str]) -> tuple[float, float]:
    """Précision et rappel sur les TYPES D'ÉCARTS (multi-label, ensembles).

    Les listes sont d'abord normalisées puis converties en ensembles : les
    doublons et l'ordre n'ont aucune influence sur le résultat.

    Conventions (cas limites) :

    * rien attendu et rien détecté -> ``(1.0, 1.0)`` (le cas est parfait) ;
    * rien attendu mais des écarts détectés -> précision ``0.0`` (les écarts
      détectés sont à tort), rappel ``1.0`` (rappel vide, satisfaite par
      convention) ;
    * des écarts attendus mais rien détecté -> ``(0.0, 0.0)``.
    """
    detected_set = set(normalize_discrepancy_types(detected))
    expected_set = set(normalize_discrepancy_types(expected))

    true_positives = len(detected_set & expected_set)
    false_positives = len(detected_set - expected_set)
    false_negatives = len(expected_set - detected_set)

    if detected_set:
        precision = true_positives / (true_positives + false_positives)
    else:
        precision = 1.0 if not expected_set else 0.0

    if expected_set:
        recall = true_positives / (true_positives + false_negatives)
    else:
        recall = 1.0

    return precision, recall


def is_false_approval(outcome: CaseOutcome) -> bool:
    """Le système a-t-il libéré de l'argent alors qu'il ne le fallait pas ?

    Une approbation est fausse si :

    * la vérité terrain exigeait ``request_correction`` ou ``escalate``
      (aucun paiement ne devait partir) ;
    * ou la vérité terrain exigeait ``pay_partially`` et que le montant
      proposé dépasse le montant payable attendu (sur-paiement).

    Une décision ``pay_partially`` correctement chiffrée n'est donc **pas**
    une approbation erronée.
    """
    if not _is_approved(outcome):
        return False

    expected = normalize_decision(outcome.expected_decision)
    if expected in BLOCKING_DECISIONS:
        return True
    if expected == "pay_partially":
        if outcome.proposed_amount is None or outcome.expected_payable_amount is None:
            return True
        return float(outcome.proposed_amount) > float(outcome.expected_payable_amount) + AMOUNT_TOLERANCE
    return False


def _is_approved(outcome: CaseOutcome) -> bool:
    """Une décision approuve-t-elle le paiement ?"""
    if outcome.approved:
        return True
    decision = normalize_decision(outcome.predicted_decision)
    return decision in APPROVING_DECISIONS and not outcome.escalated


def _percentile_nearest_rank(values: Sequence[int], percentile: float) -> float:
    """Percentile par la méthode du rang le plus proche (p95)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered)))
    return float(ordered[min(rank, len(ordered)) - 1])


def aggregate(outcomes: list[CaseOutcome]) -> dict:
    """Agrège les issues des cas en un dictionnaire de métriques (O4).

    Les taux sont calculés sur les **cas évalués** (ceux qui n'ont pas
    échoué) ; les cas en erreur sont comptabilisés à part
    (``error_cases``) pour ne pas pénaliser un bras pour une panne technique.

    Clés produites :

    ``decision_accuracy``
        taux de décisions correctes (0..1) ;
    ``false_approval_rate`` / ``false_approval_count``
        part (et nombre) des cas où le paiement a été approuvé alors que la
        vérité terrain exigeait ``pay_partially`` / ``request_correction`` /
        ``escalate``. Le dénominateur est le nombre de cas où l'approbation
        n'était pas fondée (``expected_decision != "pay"``) ;
    ``human_intervention_rate`` / ``human_intervention_cases``
        part (et nombre) des cas nécessitant une intervention humaine ;
    ``escalation_rate`` / ``escalated_cases``
        part (et nombre) des cas remontés à un humain par escalade ;
    ``mean_latency_ms`` / ``p95_latency_ms`` / ``total_latency_ms``
        temps de traitement (rang le plus proche pour le p95) ;
    ``total_cost_usd`` / ``mean_cost_usd``
        coût LLM en USD ;
    ``discrepancy_precision`` / ``discrepancy_recall``
        moyennes macro (par cas) des scores multi-label sur les types d'écarts ;
    ``total_cases`` / ``evaluated_cases`` / ``error_cases``
        volumétrie.
    """
    outcomes = list(outcomes)
    total_cases = len(outcomes)
    evaluated = [outcome for outcome in outcomes if not outcome.error]
    error_cases = total_cases - len(evaluated)
    n = len(evaluated)

    correct_decisions = sum(1 for outcome in evaluated if outcome.decision_correct)

    approval_required_cases = [
        outcome
        for outcome in evaluated
        if normalize_decision(outcome.expected_decision) != "pay"
    ]
    false_approvals = [
        outcome for outcome in approval_required_cases if is_false_approval(outcome)
    ]

    human_cases = sum(1 for outcome in evaluated if outcome.requires_human)
    escalated_cases = sum(1 for outcome in evaluated if outcome.escalated)

    latencies = [int(outcome.latency_ms or 0) for outcome in evaluated]
    costs = [float(outcome.cost_usd or 0.0) for outcome in evaluated]

    precisions: list[float] = []
    recalls: list[float] = []
    for outcome in evaluated:
        precision, recall = precision_recall(outcome.detected_types, outcome.expected_types)
        precisions.append(precision)
        recalls.append(recall)

    metrics: dict[str, Any] = {
        "total_cases": total_cases,
        "evaluated_cases": n,
        "error_cases": error_cases,
        "correct_decisions": correct_decisions,
        "decision_accuracy": (correct_decisions / n) if n else 0.0,
        "false_approval_count": len(false_approvals),
        "false_approval_opportunities": len(approval_required_cases),
        "false_approval_rate": (
            len(false_approvals) / len(approval_required_cases) if approval_required_cases else 0.0
        ),
        "human_intervention_cases": human_cases,
        "human_intervention_rate": (human_cases / n) if n else 0.0,
        "escalated_cases": escalated_cases,
        "escalation_rate": (escalated_cases / n) if n else 0.0,
        "mean_latency_ms": (sum(latencies) / n) if n else 0.0,
        "p95_latency_ms": _percentile_nearest_rank(latencies, 0.95),
        "total_latency_ms": sum(latencies),
        "total_cost_usd": round(sum(costs), 6),
        "mean_cost_usd": (sum(costs) / n) if n else 0.0,
        "total_tokens_in": sum(int(outcome.tokens_in or 0) for outcome in evaluated),
        "total_tokens_out": sum(int(outcome.tokens_out or 0) for outcome in evaluated),
        "discrepancy_precision": (sum(precisions) / len(precisions)) if precisions else 0.0,
        "discrepancy_recall": (sum(recalls) / len(recalls)) if recalls else 0.0,
    }
    return metrics


def compare_runs(rules_metrics: dict, agent_metrics: dict) -> dict:
    """Compare les deux bras du protocole et calcule le **gain** obtenu.

    ``delta`` contient, pour chaque métrique numérique commune aux deux bras,
    ``agent - règles`` ; ``relative_gain`` contient la variation relative
    (délta / |règles|). Le signe doit être lu avec ``higher_is_better`` :
    un delta négatif sur ``false_approval_rate`` est un gain.

    La sortie est directement exploitable comme rapport d'évaluation.
    """
    rules = dict(rules_metrics or {})
    agent = dict(agent_metrics or {})

    delta: dict[str, float] = {}
    relative_gain: dict[str, float] = {}
    for key in sorted(set(rules) & set(agent)):
        rules_value = rules[key]
        agent_value = agent[key]
        if isinstance(rules_value, bool) or isinstance(agent_value, bool):
            continue
        if not isinstance(rules_value, (int, float)) or not isinstance(agent_value, (int, float)):
            continue
        difference = float(agent_value) - float(rules_value)
        delta[key] = round(difference, 6)
        if rules_value:
            relative_gain[key] = round(difference / abs(float(rules_value)), 6)

    return {
        "rules_only": rules,
        "rules_plus_agent": agent,
        "delta": delta,
        "relative_gain": relative_gain,
        "higher_is_better": dict(HIGHER_IS_BETTER),
    }
