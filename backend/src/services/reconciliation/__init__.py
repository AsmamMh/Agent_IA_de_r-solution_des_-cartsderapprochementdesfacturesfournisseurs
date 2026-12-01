"""Moteur de règles de rapprochement ligne à ligne (objectif O1).

Exports publics :

* `RuleEngine` / `RuleDecision` : moteur de règles déterministe et sa décision ;
* `reconcile_workspace` : appariement BC / BL / facture d'un workspace ;
* `normalize_key` : normalisation des clés d'appariement.
"""

from src.services.reconciliation.matcher import reconcile_workspace
from src.services.reconciliation.rule_engine import RuleDecision, RuleEngine, normalize_key

__all__ = [
    "RuleEngine",
    "RuleDecision",
    "reconcile_workspace",
    "normalize_key",
]
