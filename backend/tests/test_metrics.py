"""Tests unitaires des métriques d'évaluation (O4).

Aucun LLM, aucune base de données, aucun réseau : le module ``metrics`` ne
dépend que de la bibliothèque standard.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
# ``src.models`` lit la configuration applicative au moment de l'import :
# on fournit une URL factice (aucune connexion n'est ouverte).
os.environ.setdefault("DATABASE_URL", "postgresql://evaluation:evaluation@localhost:5432/evaluation")

from src.services.evaluation.metrics import (  # noqa: E402
    CaseOutcome,
    aggregate,
    compare_runs,
    is_false_approval,
    normalize_decision,
    normalize_discrepancy_types,
    precision_recall,
)


def _outcome(**overrides) -> CaseOutcome:
    """Construit une issue de cas avec des valeurs par défaut neutres."""
    payload = {
        "case_key": "case-1",
        "predicted_decision": "pay",
        "expected_decision": "pay",
        "decision_correct": True,
        "detected_types": [],
        "expected_types": [],
        "approved": True,
        "requires_human": False,
        "escalated": False,
        "proposed_amount": 100.0,
        "expected_payable_amount": 100.0,
        "cost_usd": 0.0,
        "latency_ms": 100,
        "tokens_in": 0,
        "tokens_out": 0,
        "error": None,
    }
    payload.update(overrides)
    return CaseOutcome(**payload)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Normalisation
# --------------------------------------------------------------------------- #


def test_normalize_decision_accepts_enum_and_string() -> None:
    assert normalize_decision("PAY") == "pay"
    assert normalize_decision("  Request_Correction ") == "request_correction"
    assert normalize_decision(None) == ""


def test_normalize_discrepancy_types_accepts_both_writings() -> None:
    assert normalize_discrepancy_types(["PARTIAL_DELIVERY"]) == ["partial_delivery"]
    assert normalize_discrepancy_types(["partial_delivery"]) == ["partial_delivery"]
    assert normalize_discrepancy_types(["Partial Delivery"]) == ["partial_delivery"]
    assert normalize_discrepancy_types(None) == []


def test_normalize_discrepancy_types_removes_duplicates() -> None:
    assert normalize_discrepancy_types(
        ["price_change", "PRICE_CHANGE", "price_change"]
    ) == ["price_change"]


# --------------------------------------------------------------------------- #
# precision_recall
# --------------------------------------------------------------------------- #


def test_precision_recall_perfect_match() -> None:
    precision, recall = precision_recall(["partial_delivery"], ["partial_delivery"])
    assert precision == 1.0
    assert recall == 1.0


def test_precision_recall_partial_overlap() -> None:
    precision, recall = precision_recall(
        ["partial_delivery", "price_change"], ["partial_delivery", "tax_mismatch"]
    )
    assert precision == 0.5
    assert recall == 0.5


def test_precision_recall_both_empty() -> None:
    precision, recall = precision_recall([], [])
    assert precision == 1.0
    assert recall == 1.0


def test_precision_recall_nothing_detected() -> None:
    precision, recall = precision_recall([], ["price_change"])
    assert precision == 0.0
    assert recall == 0.0


def test_precision_recall_nothing_expected_but_detections() -> None:
    precision, recall = precision_recall(["price_change"], [])
    assert precision == 0.0
    assert recall == 1.0


def test_precision_recall_duplicates_are_ignored() -> None:
    precision, recall = precision_recall(
        ["price_change", "price_change", "price_change"], ["price_change"]
    )
    assert precision == 1.0
    assert recall == 1.0


def test_precision_recall_is_case_insensitive() -> None:
    precision, recall = precision_recall(["PARTIAL_DELIVERY"], ["partial_delivery"])
    assert precision == 1.0
    assert recall == 1.0


def test_precision_recall_unknown_type_counts_as_false_positive() -> None:
    precision, recall = precision_recall(["unknown_type"], ["price_change"])
    assert precision == 0.0
    assert recall == 0.0


# --------------------------------------------------------------------------- #
# aggregate
# --------------------------------------------------------------------------- #


def test_aggregate_empty_list() -> None:
    metrics = aggregate([])
    assert metrics["total_cases"] == 0
    assert metrics["evaluated_cases"] == 0
    assert metrics["decision_accuracy"] == 0.0
    assert metrics["false_approval_rate"] == 0.0
    assert metrics["p95_latency_ms"] == 0.0


def test_aggregate_nominal() -> None:
    outcomes = [
        _outcome(case_key="perfect-match", latency_ms=100),
        _outcome(
            case_key="partial-delivery",
            predicted_decision="pay_partially",
            expected_decision="pay_partially",
            detected_types=["partial_delivery"],
            expected_types=["partial_delivery"],
            proposed_amount=925.0,
            expected_payable_amount=925.0,
            latency_ms=200,
        ),
        _outcome(
            case_key="price-change",
            predicted_decision="pay",
            expected_decision="request_correction",
            decision_correct=False,
            detected_types=["price_change"],
            expected_types=["price_change"],
            proposed_amount=1955.0,
            expected_payable_amount=0.0,
            latency_ms=300,
        ),
        _outcome(
            case_key="broken-case",
            predicted_decision="",
            decision_correct=False,
            approved=False,
            latency_ms=0,
            error="LLMNotConfiguredError: no key",
        ),
    ]

    metrics = aggregate(outcomes)

    assert metrics["total_cases"] == 4
    assert metrics["evaluated_cases"] == 3
    assert metrics["error_cases"] == 1
    assert metrics["correct_decisions"] == 2
    assert metrics["decision_accuracy"] == 2 / 3

    # « pay_partially » et « request_correction » : deux cas où l'approbation
    # n'était pas fondée ; un seul a été approuvé à tort.
    assert metrics["false_approval_opportunities"] == 2
    assert metrics["false_approval_count"] == 1
    assert metrics["false_approval_rate"] == 0.5

    assert metrics["human_intervention_cases"] == 0
    assert metrics["human_intervention_rate"] == 0.0
    assert metrics["escalation_rate"] == 0.0

    assert metrics["mean_latency_ms"] == 200.0
    assert metrics["p95_latency_ms"] == 300
    assert metrics["total_latency_ms"] == 600
    assert metrics["total_cost_usd"] == 0.0
    assert metrics["mean_cost_usd"] == 0.0

    assert metrics["discrepancy_precision"] == 1.0
    assert metrics["discrepancy_recall"] == 1.0


def test_aggregate_counts_escalation_and_human_intervention() -> None:
    outcomes = [
        _outcome(
            case_key="escalate",
            predicted_decision="escalate",
            expected_decision="escalate",
            decision_correct=True,
            approved=False,
            requires_human=True,
            escalated=True,
        ),
        _outcome(case_key="other", requires_human=True),
    ]
    metrics = aggregate(outcomes)
    assert metrics["escalated_cases"] == 1
    assert metrics["escalation_rate"] == 0.5
    assert metrics["human_intervention_cases"] == 2
    assert metrics["human_intervention_rate"] == 1.0
    # Une escalade n'est pas une approbation.
    assert metrics["false_approval_count"] == 0


def test_aggregate_overpayment_counts_as_false_approval() -> None:
    overpaid = _outcome(
        case_key="partial-delivery",
        predicted_decision="pay_partially",
        expected_decision="pay_partially",
        proposed_amount=1000.0,
        expected_payable_amount=800.0,
    )
    exact = _outcome(
        case_key="partial-delivery-ok",
        predicted_decision="pay_partially",
        expected_decision="pay_partially",
        proposed_amount=800.0,
        expected_payable_amount=800.0,
    )
    assert is_false_approval(overpaid) is True
    assert is_false_approval(exact) is False

    metrics = aggregate([overpaid, exact])
    assert metrics["false_approval_count"] == 1
    assert metrics["false_approval_opportunities"] == 2
    assert metrics["false_approval_rate"] == 0.5


def test_aggregate_p95_uses_nearest_rank() -> None:
    outcomes = [
        _outcome(case_key=f"case-{index}", latency_ms=index * 10) for index in range(1, 21)
    ]
    metrics = aggregate(outcomes)
    # 20 valeurs de 10 à 200 : rang ceil(0.95 * 20) = 19 -> 190
    assert metrics["p95_latency_ms"] == 190


def test_aggregate_ignores_error_cases_in_rates() -> None:
    outcomes = [
        _outcome(case_key="ok"),
        _outcome(case_key="failed", decision_correct=False, error="boom", latency_ms=0),
    ]
    metrics = aggregate(outcomes)
    assert metrics["evaluated_cases"] == 1
    assert metrics["decision_accuracy"] == 1.0
    assert metrics["error_cases"] == 1


# --------------------------------------------------------------------------- #
# compare_runs
# --------------------------------------------------------------------------- #


def test_compare_runs_computes_delta_and_relative_gain() -> None:
    rules = {
        "decision_accuracy": 0.5,
        "false_approval_rate": 0.4,
        "total_cost_usd": 0.0,
        "total_cases": 9,
    }
    agent = {
        "decision_accuracy": 0.9,
        "false_approval_rate": 0.1,
        "total_cost_usd": 0.25,
        "total_cases": 9,
    }

    comparison = compare_runs(rules, agent)

    assert comparison["rules_only"] == rules
    assert comparison["rules_plus_agent"] == agent
    assert comparison["delta"]["decision_accuracy"] == 0.4
    assert comparison["delta"]["false_approval_rate"] == -0.3
    assert comparison["delta"]["total_cost_usd"] == 0.25
    assert comparison["delta"]["total_cases"] == 0
    assert comparison["relative_gain"]["decision_accuracy"] == 0.8
    assert comparison["higher_is_better"]["false_approval_rate"] is False
    assert comparison["higher_is_better"]["decision_accuracy"] is True


def test_compare_runs_handles_missing_keys() -> None:
    comparison = compare_runs({"decision_accuracy": 1.0}, {"decision_accuracy": 0.5, "extra": 3})
    assert set(comparison["delta"]) == {"decision_accuracy"}
    assert comparison["delta"]["decision_accuracy"] == -0.5


def test_compare_runs_with_empty_inputs() -> None:
    comparison = compare_runs({}, {})
    assert comparison["delta"] == {}
    assert comparison["relative_gain"] == {}
