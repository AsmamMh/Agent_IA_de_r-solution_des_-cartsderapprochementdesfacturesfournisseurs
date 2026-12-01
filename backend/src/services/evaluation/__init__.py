"""Service d'évaluation du rapprochement à trois voies (objectifs O3 et O4).

* ``metrics`` — métriques de comparaison des deux bras du protocole
  (décisions correctes, approbations erronées, intervention humaine, coût,
  temps) et calcul du gain ;
* ``runner`` — exécution du protocole sur le jeu de données annoté
  (``backend/eval/cases.json``), avec injection des entités en base et
  nettoyage de l'espace de travail à la fin de chaque cas.

Les symboles sont exposés paresseusement (``__getattr__``) : le module
``runner`` n'est importé qu'à la demande, ce qui évite un double import
lorsque le protocole est lancé par ``python -m src.services.evaluation.runner``.
"""

from typing import Any

__all__ = [
    "CaseOutcome",
    "EvaluationRunner",
    "aggregate",
    "compare_runs",
    "is_false_approval",
    "load_annotated_cases",
    "load_dataset",
    "normalize_decision",
    "normalize_discrepancy_types",
    "precision_recall",
    "run_campaign",
]

_METRICS_EXPORTS = {
    "CaseOutcome",
    "aggregate",
    "compare_runs",
    "is_false_approval",
    "normalize_decision",
    "normalize_discrepancy_types",
    "precision_recall",
}

_RUNNER_EXPORTS = {
    "EvaluationRunner",
    "load_annotated_cases",
    "load_dataset",
    "run_campaign",
}


def __getattr__(name: str) -> Any:
    """Import paresseux des symboles publics (voir ``__all__``)."""
    if name in _METRICS_EXPORTS:
        from src.services.evaluation import metrics

        return getattr(metrics, name)
    if name in _RUNNER_EXPORTS:
        from src.services.evaluation import runner

        return getattr(runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
