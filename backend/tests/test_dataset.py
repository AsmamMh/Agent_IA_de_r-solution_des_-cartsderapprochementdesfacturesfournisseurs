"""Tests de cohérence du jeu de données annoté (objectif O3).

Ces tests ne dépendent d'aucun LLM, d'aucun réseau et d'aucune base de
données : ils vérifient le contenu du dépôt (``backend/eval``).

Vérifications :

* chaque cas dispose de ses PDF (BC, facture, BL optionnel) ;
* chaque annotation possède les champs requis ;
* les types d'écarts attendus sont des ``DiscrepancyType`` valides ;
* la décision attendue est une ``DecisionAction`` valide ;
* les montants attendus sont cohérents avec les lignes des documents
  (recalculés indépendamment à partir de ``cases.json``) ;
* la génération est déterministe (deux exécutions produisent des PDF
  identiques octet pour octet).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("DATABASE_URL", "postgresql://evaluation:evaluation@localhost:5432/evaluation")

import pytest  # noqa: E402

from eval.generate_dataset import CASE_SPECS, generate_dataset  # noqa: E402
from src.models.decision import DecisionAction  # noqa: E402
from src.models.reconciliation import DiscrepancyType  # noqa: E402

EVAL_DIR = BACKEND_DIR / "eval"
CASES_DIR = EVAL_DIR / "cases"
DATASET_FILE = EVAL_DIR / "cases.json"

REQUIRED_ANNOTATION_FIELDS = {
    "case_key",
    "title",
    "scenario",
    "category",
    "expected_decision",
    "expected_discrepancy_types",
    "expected_explanation",
    "expected_payable_amount",
    "notes",
}

VALID_DECISIONS = {action.value for action in DecisionAction}
VALID_DISCREPANCY_TYPES = {discrepancy.value for discrepancy in DiscrepancyType}


@pytest.fixture(scope="module")
def dataset() -> dict:
    """Structure interne du jeu de données (``backend/eval/cases.json``)."""
    assert DATASET_FILE.exists(), (
        "Jeu de données absent : générer avec « python backend/eval/generate_dataset.py »."
    )
    return json.loads(DATASET_FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cases(dataset: dict) -> list[dict]:
    return list(dataset["cases"])


# --------------------------------------------------------------------------- #
# Structure du jeu de données
# --------------------------------------------------------------------------- #


def test_dataset_has_at_least_six_cases(cases: list[dict]) -> None:
    assert len(cases) >= 6


def test_dataset_covers_every_decision(cases: list[dict]) -> None:
    decisions = {case["expected_decision"] for case in cases}
    assert decisions == VALID_DECISIONS, (
        "Le jeu de données doit couvrir les quatre décisions : "
        f"{sorted(VALID_DECISIONS)} (trouvé : {sorted(decisions)})."
    )


def test_case_keys_are_unique(cases: list[dict]) -> None:
    keys = [case["case_key"] for case in cases]
    assert len(keys) == len(set(keys))


def test_every_case_has_its_documents(cases: list[dict]) -> None:
    for case in cases:
        directory = CASES_DIR / case["case_key"]
        assert directory.is_dir(), f"Dossier manquant : {directory}"

        for file_name in ("purchase_order.pdf", "invoice.pdf"):
            path = directory / file_name
            assert path.exists(), f"PDF manquant : {path}"
            assert path.stat().st_size > 1000, f"PDF trop petit : {path}"
            assert path.read_bytes()[:5] == b"%PDF-", f"PDF invalide : {path}"

        delivery_note = directory / "delivery_note.pdf"
        if case.get("delivery_note"):
            assert delivery_note.exists(), f"BL manquant : {delivery_note}"
            assert delivery_note.stat().st_size > 1000
        else:
            assert not delivery_note.exists(), f"BL inattendu : {delivery_note}"


def test_annotations_have_required_fields(cases: list[dict]) -> None:
    for case in cases:
        annotation_file = CASES_DIR / case["case_key"] / "annotation.json"
        assert annotation_file.exists(), f"Annotation manquante : {annotation_file}"
        annotation = json.loads(annotation_file.read_text(encoding="utf-8"))

        assert REQUIRED_ANNOTATION_FIELDS <= set(annotation), (
            f"Champs manquants dans {annotation_file} : "
            f"{sorted(REQUIRED_ANNOTATION_FIELDS - set(annotation))}"
        )
        assert annotation["case_key"] == case["case_key"]
        assert annotation["title"].strip()
        assert annotation["scenario"].strip()
        assert annotation["expected_explanation"].strip()
        assert isinstance(annotation["expected_discrepancy_types"], list)
        assert isinstance(annotation["expected_payable_amount"], (int, float))


def test_annotation_mirror_matches_annotation_file(cases: list[dict]) -> None:
    for case in cases:
        annotation = json.loads(
            (CASES_DIR / case["case_key"] / "annotation.json").read_text(encoding="utf-8")
        )
        mirror = json.loads((CASES_DIR / f"{case['case_key']}.json").read_text(encoding="utf-8"))
        assert mirror == annotation


def test_expected_decisions_are_valid(cases: list[dict]) -> None:
    for case in cases:
        decision = case["expected_decision"]
        assert decision in VALID_DECISIONS, f"Décision invalide pour {case['case_key']} : {decision}"


def test_expected_discrepancy_types_are_valid(cases: list[dict]) -> None:
    for case in cases:
        types = case["expected_discrepancy_types"]
        assert isinstance(types, list)
        for discrepancy_type in types:
            assert discrepancy_type in VALID_DISCREPANCY_TYPES, (
                f"Type d'écart invalide pour {case['case_key']} : {discrepancy_type}"
            )


# --------------------------------------------------------------------------- #
# Cohérence des montants
# --------------------------------------------------------------------------- #


def _recompute_payable(case: dict) -> float:
    """Recalcule le montant payable attendu d'après les lignes (règle §O1).

    Rappel de la règle : ``min(quantité facturée, quantité livrée) × prix
    unitaire facturé`` ; sans BL la ligne est payée telle que facturée ; avec
    une BL, une ligne absente du BL n'est pas payable.
    """
    if case["expected_decision"] in ("request_correction", "escalate"):
        return 0.0

    delivery_note = case.get("delivery_note")
    delivered = {}
    if delivery_note:
        delivered = {line["item_number"]: line["quantity"] for line in delivery_note["lines"]}

    total = 0.0
    for line in case["invoice"]["lines"]:
        if delivery_note:
            received = delivered.get(line["item_number"])
            if received is None:
                continue
            payable_quantity = min(line["quantity"], received)
        else:
            payable_quantity = line["quantity"]
        if payable_quantity <= 0:
            continue
        total += payable_quantity * line["unit_price"]
    return round(total, 2)


def test_expected_payable_amount_is_coherent_with_lines(cases: list[dict]) -> None:
    for case in cases:
        expected = _recompute_payable(case)
        assert round(float(case["expected_payable_amount"]), 2) == expected, (
            f"Montant payable incohérent pour {case['case_key']} : "
            f"{case['expected_payable_amount']} != {expected}"
        )


def test_partial_delivery_pays_the_delivered_part(cases: list[dict]) -> None:
    """Le cas canonique : 8 unités livrées sur 10 facturées."""
    case = next(case for case in cases if case["case_key"] == "partial-delivery")
    assert case["expected_decision"] == "pay_partially"
    assert "partial_delivery" in case["expected_discrepancy_types"]

    delivered = {
        line["item_number"]: line["quantity"] for line in case["delivery_note"]["lines"]
    }
    invoice_lines = {line["item_number"]: line for line in case["invoice"]["lines"]}

    first = invoice_lines["A-310"]
    assert first["quantity"] == 10, "La facture doit porter 10 unités."
    assert delivered["A-310"] == 8, "Le BL doit attester 8 unités livrées."
    assert case["expected_payable_amount"] < sum(
        line["line_total"] for line in case["invoice"]["lines"]
    ), "Le montant payable doit être inférieur au montant facturé."


def test_document_totals_are_coherent(cases: list[dict]) -> None:
    for case in cases:
        for key in ("purchase_order", "invoice"):
            document = case[key]
            lines_total = round(sum(line["line_total"] for line in document["lines"]), 2)
            assert round(document["subtotal"], 2) == lines_total, (
                f"Sous-total incohérent ({key}) pour {case['case_key']}"
            )
            expected_tax = round(document["subtotal"] * document["tax_rate"] / 100.0, 2)
            assert round(document["tax_amount"], 2) == expected_tax, (
                f"Montant de TVA incohérent ({key}) pour {case['case_key']}"
            )
            assert round(document["total_amount"], 2) == round(
                document["subtotal"] + document["tax_amount"], 2
            ), f"Total incohérent ({key}) pour {case['case_key']}"


def test_line_totals_are_coherent(cases: list[dict]) -> None:
    for case in cases:
        for key in ("purchase_order", "invoice"):
            for line in case[key]["lines"]:
                assert round(line["line_total"], 2) == round(
                    line["quantity"] * line["unit_price"], 2
                ), f"Total de ligne incohérent pour {case['case_key']} ({key})"


def test_delivery_note_references_the_purchase_order(cases: list[dict]) -> None:
    for case in cases:
        delivery_note = case.get("delivery_note")
        if not delivery_note:
            continue
        assert delivery_note["po_reference"] == case["purchase_order"]["number"]
        assert case["invoice"]["po_reference"] == case["purchase_order"]["number"]


# --------------------------------------------------------------------------- #
# Reproductibilité
# --------------------------------------------------------------------------- #


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_generation_is_deterministic(tmp_path: Path) -> None:
    """Deux exécutions successives produisent des PDF identiques."""
    first_dir = tmp_path / "run1" / "cases"
    second_dir = tmp_path / "run2" / "cases"

    generate_dataset(cases_dir=first_dir, dataset_file=tmp_path / "run1" / "cases.json")
    generate_dataset(cases_dir=second_dir, dataset_file=tmp_path / "run2" / "cases.json")

    generated = sorted(first_dir.rglob("*.pdf"))
    assert generated, "Aucun PDF généré."
    for pdf in generated:
        relative = pdf.relative_to(first_dir)
        twin = second_dir / relative
        assert twin.exists(), f"PDF absent du second tirage : {relative}"
        assert _sha256(pdf) == _sha256(twin), f"PDF non déterministe : {relative}"
        committed = CASES_DIR / relative
        assert committed.exists(), f"PDF absent du jeu de données versionné : {relative}"
        assert _sha256(pdf) == _sha256(committed), (
            f"Le PDF versionné ne correspond pas au PDF régénéré : {relative}"
        )


def test_generator_specs_match_the_generated_dataset(cases: list[dict]) -> None:
    assert len(CASE_SPECS) == len(cases)
    for spec, case in zip(CASE_SPECS, cases):
        assert spec.case_key == case["case_key"]
        assert spec.expected_decision == case["expected_decision"]
        assert list(spec.expected_discrepancy_types) == list(case["expected_discrepancy_types"])
        assert round(spec.expected_payable_amount, 2) == round(
            float(case["expected_payable_amount"]), 2
        )
