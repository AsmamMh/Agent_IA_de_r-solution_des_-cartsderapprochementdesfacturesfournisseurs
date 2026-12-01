"""Jeu de données annoté d'exceptions et protocole d'évaluation (O3 / O4).

Ce paquet contient l'outillage *data* du projet InvoiceFlow :

* ``generate_dataset.py`` — génération déterministe des PDF (BC / BL / facture)
  et des annotations JSON du jeu de données ;
* ``cases/`` — un dossier par cas (``<case_key>/``) avec les PDF et
  l'annotation ``annotation.json`` ;
* ``cases.json`` — structure interne complète (lignes des documents) consommée
  par ``src.services.evaluation.runner`` pour injecter les entités en base ;
* ``PROTOCOL.md`` — protocole d'évaluation reproductible.

Aucun accès réseau n'est nécessaire : la génération est purement locale.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = [
    "EVAL_DIR",
    "CASES_DIR",
    "DATASET_FILE",
    "DATASET_VERSION",
    "load_dataset",
    "load_case_specs",
]

EVAL_DIR = Path(__file__).resolve().parent
CASES_DIR = EVAL_DIR / "cases"
DATASET_FILE = EVAL_DIR / "cases.json"
DATASET_VERSION = "v1"


def load_dataset(dataset_file: Path | None = None) -> dict[str, Any]:
    """Charge la structure interne du jeu de données (``cases.json``).

    Lève ``FileNotFoundError`` si le jeu de données n'a pas encore été généré
    (voir ``PROTOCOL.md`` : ``python backend/eval/generate_dataset.py``).
    """
    path = Path(dataset_file) if dataset_file else DATASET_FILE
    if not path.exists():
        raise FileNotFoundError(
            f"Jeu de données introuvable : {path}. "
            "Générez-le avec « python backend/eval/generate_dataset.py »."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def load_case_specs(dataset_file: Path | None = None) -> list[dict[str, Any]]:
    """Retourne la liste des cas (structures JSON) du jeu de données."""
    dataset = load_dataset(dataset_file)
    return list(dataset.get("cases", []))
