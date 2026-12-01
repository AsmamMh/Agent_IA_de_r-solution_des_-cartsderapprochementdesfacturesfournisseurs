"""Exécution du protocole d'évaluation (objectifs O3 et O4).

Le :class:`EvaluationRunner` rejoue un jeu de cas annotés sur deux bras :

* ``rules_only``       — la décision de référence produite par le moteur de
  règles (``RuleEngine.decide``) ;
* ``rules_plus_agent`` — la décision produite par l'agent
  (``AgentRunner.run``), qui s'appuie sur les règles et ajoute un
  raisonnement explicatif.

Pour chaque cas, le runner :

1. injecte **en base** les entités (``PurchaseOrder``, ``DeliveryNote``,
   ``Invoice`` et leurs lignes) à partir de la structure interne du jeu de
   données (``backend/eval/cases.json``) ;
2. lance le rapprochement à trois voies ;
3. récupère la décision du bras évalué ;
4. compare la décision à l'annotation et calcule les métriques ;
5. **nettoie** l'espace de travail créé : la base reste propre après la
   campagne.

Les modules ``src.services.reconciliation`` et ``src.services.agent`` sont
importés **tardivement** (à l'intérieur des méthodes) afin que ce module
reste importable avant que les chantiers parallèles ne soient fusionnés.

Le protocole reste exécutable hors ligne : si aucun LLM n'est configuré, les
cas du bras ``rules_plus_agent`` sont marqués en erreur
``LLMNotConfiguredError`` et la campagne se termine tout de même avec le
statut ``COMPLETED``.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy.orm import Session

from src.core.config import ToleranceConfig, settings
from src.models.document import Document, DocumentStatus, DocumentType
from src.models.delivery_note import DeliveryNote, DeliveryNoteLine
from src.models.evaluation import (
    AnnotatedCase,
    EvaluationMode,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
)
from src.models.invoice import Invoice, InvoiceLine
from src.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from src.models.reconciliation import Reconciliation
from src.models.workspace import Workspace
from src.services.evaluation.metrics import (
    APPROVING_DECISIONS,
    CaseOutcome,
    aggregate,
    compare_runs,
    is_false_approval,
    normalize_decision,
    normalize_discrepancy_types,
    precision_recall,
)

try:  # le mode simule n'est charge que s'il est utilise
    from src.services.llm.mock import MOCK_MODEL_NAME
except Exception:  # pragma: no cover - repli si le module n'est pas disponible
    MOCK_MODEL_NAME = "mock-simulation"

logger = logging.getLogger(__name__)

#: Racine du backend (``backend/``) : ``src/services/evaluation/runner.py``.
BACKEND_DIR = Path(__file__).resolve().parents[3]
EVAL_DIR = BACKEND_DIR / "eval"
CASES_DIR = EVAL_DIR / "cases"
DATASET_FILE = EVAL_DIR / "cases.json"


# --------------------------------------------------------------------------- #
# Chargement du jeu de données
# --------------------------------------------------------------------------- #


def load_dataset(dataset_file: Path | None = None) -> dict[str, Any]:
    """Charge la structure interne du jeu de données (``cases.json``)."""
    path = Path(dataset_file) if dataset_file else DATASET_FILE
    if not path.exists():
        raise FileNotFoundError(
            f"Jeu de données introuvable : {path}. "
            "Générez-le avec « python backend/eval/generate_dataset.py »."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _read_annotation(spec: dict[str, Any]) -> dict[str, Any]:
    """Lit l'annotation ``annotation.json`` du cas (repli sur ``cases.json``)."""
    annotation_file = CASES_DIR / spec["case_key"] / "annotation.json"
    if annotation_file.exists():
        return json.loads(annotation_file.read_text(encoding="utf-8"))
    return spec


def load_annotated_cases(
    db: Session,
    dataset_file: Path | None = None,
) -> list[AnnotatedCase]:
    """Crée ou met à jour les lignes ``AnnotatedCase`` à partir du jeu de données.

    Les cas sont indexés par ``case_key`` : l'opération est idempotente, on
    peut donc rejouer le protocole sans dupliquer la vérité terrain.
    """
    dataset = load_dataset(dataset_file)
    cases: list[AnnotatedCase] = []

    for spec in dataset.get("cases", []):
        case_key = spec["case_key"]
        annotation = _read_annotation(spec)

        case = db.query(AnnotatedCase).filter(AnnotatedCase.case_key == case_key).one_or_none()
        if case is None:
            case = AnnotatedCase(case_key=case_key)
            db.add(case)

        documents = spec.get("documents", {})
        case.title = annotation.get("title", case_key)
        case.scenario = annotation.get("scenario")
        case.category = annotation.get("category")
        case.purchase_order_path = documents.get("purchase_order")
        case.delivery_note_path = documents.get("delivery_note")
        case.invoice_path = documents.get("invoice")
        case.expected_decision = annotation.get("expected_decision", "pay")
        case.expected_discrepancy_types = list(annotation.get("expected_discrepancy_types", []))
        case.expected_explanation = annotation.get("expected_explanation")
        case.expected_payable_amount = Decimal(str(annotation.get("expected_payable_amount", 0)))
        case.notes = annotation.get("notes")
        cases.append(case)

    db.commit()
    for case in cases:
        db.refresh(case)
    return cases


# --------------------------------------------------------------------------- #
# Adaptateur : structure de cas -> entités SQLAlchemy
# --------------------------------------------------------------------------- #


def _decimal(value: float | int | str | None, places: int = 2) -> Decimal | None:
    """Convertit une valeur en ``Decimal`` arrondi (``places`` = nombre de décimales)."""
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-int(places))
    return Decimal(str(value)).quantize(quantum)


def _quantity(value: float | int | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.001"))


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d")


class EvaluationRunner:
    """Rejoue le jeu de données annoté et produit une ``EvaluationRun``.

    :param db: session SQLAlchemy active.
    :param mode: ``"rules_only"`` ou ``"rules_plus_agent"`` (valeurs de
        ``EvaluationMode``).
    :param model: modèle LLM utilisé (bras ``rules_plus_agent``). Par défaut
        ``settings.LLM_MODEL``.
    :param tolerances: tolérances appliquées par le moteur de règles. Par
        défaut ``settings.tolerances``.
    """

    def __init__(
        self,
        db: Session,
        *,
        mode: str,
        model: str | None = None,
        tolerances: ToleranceConfig | None = None,
    ) -> None:
        self.db = db
        self.mode = EvaluationMode(mode)
        self.tolerances = tolerances or settings.tolerances
        if model:
            self.model = model
        elif self.mode == EvaluationMode.RULES_PLUS_AGENT:
            # En mode simule, le modele reporte est explicitement identifie
            # comme tel : une campagne simulee ne doit jamais etre publiee
            # comme une mesure du gain de l'agent.
            self.model = (
                MOCK_MODEL_NAME
                if str(getattr(settings, "LLM_MODE", "real")).strip().lower() == "mock"
                else settings.LLM_MODEL
            )
        else:
            self.model = None
        self._dataset: dict[str, Any] | None = None

    # -- données ------------------------------------------------------------ #

    @property
    def dataset(self) -> dict[str, Any]:
        """Structure interne du jeu de données (chargée à la demande)."""
        if self._dataset is None:
            self._dataset = load_dataset()
        return self._dataset

    @property
    def dataset_version(self) -> str:
        return str(self.dataset.get("dataset_version", "v1"))

    def _case_spec(self, case_key: str) -> dict[str, Any]:
        for spec in self.dataset.get("cases", []):
            if spec.get("case_key") == case_key:
                return spec
        raise KeyError(f"Cas inconnu dans le jeu de données : {case_key}")

    # -- boucle principale -------------------------------------------------- #

    def run(self, cases: list[AnnotatedCase]) -> EvaluationRun:
        """Exécute le protocole sur les cas annotés et persiste la campagne.

        La campagne se termine toujours en ``COMPLETED`` : un cas en erreur
        (LLM non configuré, module manquant, ...) est enregistré avec son
        message d'erreur et comptabilisé dans les métriques.
        """
        self._ensure_persisted(cases)

        started_at = datetime.utcnow()
        run = EvaluationRun(
            name=f"eval-{self.mode.value}-{self.dataset_version}-{started_at.strftime('%Y%m%dT%H%M%S')}",
            mode=self.mode,
            model=self.model,
            prompt_version=settings.PROMPT_VERSION,
            tolerances=self.tolerances.model_dump(),
            dataset_version=self.dataset_version,
            status=EvaluationRunStatus.RUNNING,
            started_at=started_at,
            total_cases=len(cases),
        )
        self.db.add(run)
        self.db.commit()

        outcomes: list[CaseOutcome] = []
        for case in cases:
            outcome, explanation = self._evaluate_case(case)
            outcomes.append(outcome)
            self._persist_result(run, case, outcome, explanation)

        metrics = aggregate(outcomes)
        run.total_cases = metrics["total_cases"]
        run.correct_decisions = metrics["correct_decisions"]
        run.false_approvals = metrics["false_approval_count"]
        run.human_intervention_cases = metrics["human_intervention_cases"]
        run.total_cost_usd = metrics["total_cost_usd"]
        run.total_latency_ms = metrics["total_latency_ms"]
        run.metrics = metrics
        run.status = EvaluationRunStatus.COMPLETED
        run.finished_at = datetime.utcnow()
        self.db.add(run)
        self.db.commit()

        logger.info(
            "Campagne « %s » terminée : %d/%d décisions correctes, %d approbations erronées",
            run.name,
            run.correct_decisions,
            run.total_cases,
            run.false_approvals,
        )
        return run

    # -- évaluation d'un cas ------------------------------------------------ #

    def _evaluate_case(self, case: AnnotatedCase) -> tuple[CaseOutcome, str | None]:
        """Évalue un cas et renvoie son issue (et l'explication du bras)."""
        expected_decision = normalize_decision(case.expected_decision)
        expected_types = normalize_discrepancy_types(case.expected_discrepancy_types)
        expected_amount = (
            float(case.expected_payable_amount) if case.expected_payable_amount is not None else None
        )

        if self.mode == EvaluationMode.RULES_PLUS_AGENT and not settings.llm_ready:
            message = (
                "LLMNotConfiguredError: aucun LLM configuré "
                f"(LLM_ENABLED={settings.LLM_ENABLED}, LLM_API_KEY={'défini' if settings.LLM_API_KEY else 'absent'}). "
                "Le bras « règles + agent » ne peut pas être exécuté hors ligne."
            )
            logger.warning("Cas '%s' : %s", case.case_key, message)
            return (
                CaseOutcome(
                    case_key=case.case_key,
                    predicted_decision="",
                    expected_decision=expected_decision,
                    decision_correct=False,
                    detected_types=[],
                    expected_types=expected_types,
                    approved=False,
                    requires_human=False,
                    escalated=False,
                    proposed_amount=None,
                    expected_payable_amount=expected_amount,
                    cost_usd=0.0,
                    latency_ms=0,
                    tokens_in=0,
                    tokens_out=0,
                    error=message,
                ),
                None,
            )

        started = time.perf_counter()
        workspace: Workspace | None = None
        try:
            spec = self._case_spec(case.case_key)
            workspace = self._create_workspace(case, spec)
            reconciliation = self._reconcile(workspace.id)
            if reconciliation is None:
                raise RuntimeError("Le rapprochement n'a produit aucune reconciliation")
            decision = self._decide(reconciliation)
            latency_ms = int((time.perf_counter() - started) * 1000)
            return self._outcome_from_decision(case, decision, latency_ms)
        except Exception as exc:  # noqa: BLE001 - un cas en erreur ne doit pas stopper la campagne
            logger.exception("Échec de l'évaluation du cas '%s'", case.case_key)
            message = f"{type(exc).__name__}: {exc}"
            return (
                CaseOutcome(
                    case_key=case.case_key,
                    predicted_decision="",
                    expected_decision=expected_decision,
                    decision_correct=False,
                    detected_types=[],
                    expected_types=expected_types,
                    approved=False,
                    requires_human=False,
                    escalated=False,
                    proposed_amount=None,
                    expected_payable_amount=expected_amount,
                    cost_usd=0.0,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    tokens_in=0,
                    tokens_out=0,
                    error=message,
                ),
                None,
            )
        finally:
            if workspace is not None:
                self._cleanup(workspace)

    def _outcome_from_decision(
        self,
        case: AnnotatedCase,
        decision: Any,
        latency_ms: int,
    ) -> tuple[CaseOutcome, str | None]:
        """Convertit une décision (``RuleDecision`` / ``AgentOutcome``) en issue."""
        action = normalize_decision(getattr(decision, "action", ""))
        detected_types = normalize_discrepancy_types(getattr(decision, "detected_types", None) or [])
        escalated = action == "escalate"
        requires_human = bool(getattr(decision, "requires_human", False)) or escalated
        approved = action in APPROVING_DECISIONS and not escalated

        proposed_amount = getattr(decision, "proposed_amount", None)
        proposed_amount = float(proposed_amount) if proposed_amount is not None else None

        expected_decision = normalize_decision(case.expected_decision)
        expected_types = normalize_discrepancy_types(case.expected_discrepancy_types)
        expected_amount = (
            float(case.expected_payable_amount) if case.expected_payable_amount is not None else None
        )

        decision_latency = int(getattr(decision, "latency_ms", 0) or 0)

        outcome = CaseOutcome(
            case_key=case.case_key,
            predicted_decision=action,
            expected_decision=expected_decision,
            decision_correct=action == expected_decision,
            detected_types=detected_types,
            expected_types=expected_types,
            approved=approved,
            requires_human=requires_human,
            escalated=escalated,
            proposed_amount=proposed_amount,
            expected_payable_amount=expected_amount,
            cost_usd=round(float(getattr(decision, "cost_usd", 0.0) or 0.0), 6),
            latency_ms=decision_latency or latency_ms,
            tokens_in=int(getattr(decision, "tokens_in", 0) or 0),
            tokens_out=int(getattr(decision, "tokens_out", 0) or 0),
        )
        rationale = getattr(decision, "rationale", None)
        return outcome, (str(rationale) if rationale else None)

    # -- injection des entités ---------------------------------------------- #

    def _create_workspace(self, case: AnnotatedCase, spec: dict[str, Any]) -> Workspace:
        """Crée l'espace de travail et les trois documents du cas."""
        workspace = Workspace(name=f"evaluation-{case.case_key}", is_temporary=True)
        self.db.add(workspace)
        self.db.flush()

        case_dir = CASES_DIR / case.case_key

        purchase_order = spec["purchase_order"]
        po_document = self._create_document(
            workspace,
            case.case_key,
            document_type=DocumentType.PURCHASE_ORDER,
            file_name="purchase_order.pdf",
            file_path=case_dir / "purchase_order.pdf",
        )
        po = PurchaseOrder(
            document_id=po_document.id,
            workspace_id=workspace.id,
            number=purchase_order["number"],
            vendor_name=purchase_order["vendor"]["name"],
            vendor_address=self._vendor_address(purchase_order["vendor"]),
            date=_parse_date(purchase_order["date"]),
            currency_code=purchase_order.get("currency", "EUR"),
            subtotal=_decimal(purchase_order["subtotal"]),
            tax_rate=_decimal(purchase_order["tax_rate"]),
            tax_amount=_decimal(purchase_order["tax_amount"]),
            total_amount=_decimal(purchase_order["total_amount"]),
        )
        self.db.add(po)
        self.db.flush()
        for index, line in enumerate(purchase_order["lines"], start=1):
            self.db.add(
                PurchaseOrderLine(
                    purchase_order_id=po.id,
                    line_number=index,
                    item_number=line["item_number"],
                    description=line["description"],
                    quantity=_quantity(line["quantity"]),
                    unit_price=_decimal(line["unit_price"], 4),
                    line_total=_decimal(line["line_total"]),
                )
            )

        delivery_note = spec.get("delivery_note")
        if delivery_note:
            dn_document = self._create_document(
                workspace,
                case.case_key,
                document_type=DocumentType.DELIVERY_NOTE,
                file_name="delivery_note.pdf",
                file_path=case_dir / "delivery_note.pdf",
            )
            dn = DeliveryNote(
                document_id=dn_document.id,
                workspace_id=workspace.id,
                number=delivery_note["number"],
                vendor_name=delivery_note["vendor"]["name"],
                date=_parse_date(delivery_note["date"]),
                delivery_date=_parse_date(delivery_note["date"]),
                currency_code=delivery_note.get("currency", "EUR"),
                total_amount=_decimal(delivery_note["total_amount"]),
                po_reference=delivery_note.get("po_reference"),
                received_by="Magasin - M. Perrin",
                carrier="Colissimo Express",
            )
            self.db.add(dn)
            self.db.flush()
            for index, line in enumerate(delivery_note["lines"], start=1):
                self.db.add(
                    DeliveryNoteLine(
                        delivery_note_id=dn.id,
                        line_number=index,
                        item_number=line["item_number"],
                        description=line["description"],
                        quantity=_quantity(line["quantity"]),
                        unit_price=_decimal(line["unit_price"], 4),
                        line_total=_decimal(line["line_total"]),
                    )
                )

        invoice = spec["invoice"]
        invoice_document = self._create_document(
            workspace,
            case.case_key,
            document_type=DocumentType.INVOICE,
            file_name="invoice.pdf",
            file_path=case_dir / "invoice.pdf",
        )
        invoice_entity = Invoice(
            document_id=invoice_document.id,
            workspace_id=workspace.id,
            number=invoice["number"],
            vendor_name=invoice["vendor"]["name"],
            vendor_address=self._vendor_address(invoice["vendor"]),
            date=_parse_date(invoice["date"]),
            due_date=_parse_date(invoice["due_date"]),
            currency_code=invoice.get("currency", "EUR"),
            subtotal=_decimal(invoice["subtotal"]),
            tax_rate=_decimal(invoice["tax_rate"]),
            tax_amount=_decimal(invoice["tax_amount"]),
            total_amount=_decimal(invoice["total_amount"]),
            po_reference=invoice.get("po_reference"),
        )
        self.db.add(invoice_entity)
        self.db.flush()
        for index, line in enumerate(invoice["lines"], start=1):
            self.db.add(
                InvoiceLine(
                    invoice_id=invoice_entity.id,
                    line_number=index,
                    item_number=line["item_number"],
                    description=line["description"],
                    quantity=_quantity(line["quantity"]),
                    unit_price=_decimal(line["unit_price"], 4),
                    line_total=_decimal(line["line_total"]),
                )
            )

        self.db.commit()
        return workspace

    @staticmethod
    def _vendor_address(vendor: dict[str, str]) -> str:
        return f"{vendor['address']}, {vendor['city']}, {vendor['country']}"

    def _create_document(
        self,
        workspace: Workspace,
        case_key: str,
        *,
        document_type: DocumentType,
        file_name: str,
        file_path: Path,
    ) -> Document:
        """Crée une ligne ``Document`` pour une pièce source du cas.

        Un ``Document`` est créé **par pièce** (BC, BL, facture) : les entités
        typées (``PurchaseOrder``, ``DeliveryNote``, ``Invoice``) ont une
        colonne ``document_id`` NOT NULL qui référence ce document.

        Le PDF est déposé dans le stockage objet (clé
        ``<workspace_id>/<case_key>/<fichier>``) afin que l'agent puisse
        relire le texte de la pièce ; le dépôt est *au mieux* : le bras
        « règles seules » n'en a pas besoin.
        """
        content = file_path.read_bytes() if file_path.exists() else b""
        storage_key = f"{workspace.id}/{case_key}/{file_name}"
        document = Document(
            workspace_id=workspace.id,
            document_type=document_type,
            status=DocumentStatus.PROCESSED,
            file_name=file_name,
            file_path=storage_key,
            file_size=len(content),
        )
        self.db.add(document)
        self.db.flush()
        self._upload_to_storage(storage_key, content)
        return document

    @staticmethod
    def _upload_to_storage(storage_key: str, content: bytes) -> None:
        """Dépose le PDF dans le stockage objet (au mieux, non bloquant)."""
        if not content:
            return
        try:
            from src.services.storage import storage_service

            storage_service.upload_file(content, storage_key)
        except Exception as exc:  # noqa: BLE001 - le stockage ne doit pas bloquer l'évaluation
            logger.warning("PDF non déposé dans le stockage objet (%s) : %s", storage_key, exc)

    # -- rapprochement et décision ------------------------------------------ #

    def _reconcile(self, workspace_id: str) -> Reconciliation | None:
        """Lance le rapprochement à trois voies et renvoie le rapprochement retenu.

        ``reconcile_workspace`` applique toujours ``settings.tolerances``.
        Lorsqu'une campagne utilise d'autres tolérances, l'appariement et le
        rapprochement sont refaits ici avec les tolérances de la campagne, pour
        que le rapprochement et la décision restent cohérents.
        """
        if self.tolerances != settings.tolerances:
            return self._reconcile_with_tolerances(workspace_id)

        reconcile_workspace = self._import_reconcile_workspace()
        reconciliations = reconcile_workspace(self.db, workspace_id) or []
        self.db.commit()
        if not reconciliations:
            return None
        # On privilégie un rapprochement comportant BC et facture.
        for reconciliation in reconciliations:
            if reconciliation.purchase_order_id and reconciliation.invoice_id:
                return reconciliation
        return reconciliations[0]

    def _reconcile_with_tolerances(self, workspace_id: str) -> Reconciliation | None:
        """Rapprochement à trois voies avec les tolérances de la campagne."""
        from src.models.delivery_note import DeliveryNote
        from src.models.invoice import Invoice
        from src.models.purchase_order import PurchaseOrder

        rule_engine_cls = self._import_rule_engine()
        engine = rule_engine_cls(self.db, tolerances=self.tolerances)
        normalize = self._import_normalize_key()

        purchase_orders = {
            normalize(po.number): po
            for po in self.db.query(PurchaseOrder).filter_by(workspace_id=workspace_id).all()
        }
        delivery_notes = {
            normalize(dn.po_reference): dn
            for dn in self.db.query(DeliveryNote).filter_by(workspace_id=workspace_id).all()
        }

        reconciliations: list[Reconciliation] = []
        invoices = self.db.query(Invoice).filter_by(workspace_id=workspace_id).all()
        for invoice in invoices:
            purchase_order = purchase_orders.get(normalize(invoice.po_reference))
            if purchase_order is None:
                continue
            delivery_note = delivery_notes.get(normalize(purchase_order.number))
            reconciliation = engine.reconcile(purchase_order, delivery_note, invoice)
            self.db.commit()
            reconciliations.append(reconciliation)
        return reconciliations[0] if reconciliations else None

    @staticmethod
    def _import_normalize_key():
        """Importe ``normalize_key`` (normalisation des références, §3)."""
        try:
            from src.services.reconciliation import normalize_key  # type: ignore

            return normalize_key
        except ImportError:
            from src.services.reconciliation.rule_engine import normalize_key  # type: ignore

            return normalize_key

    @staticmethod
    def _import_reconcile_workspace():
        """Importe ``reconcile_workspace`` (import tardif : §7 de CONTRACTS.md)."""
        try:
            from src.services.reconciliation import reconcile_workspace  # type: ignore

            return reconcile_workspace
        except ImportError:
            from src.services.reconciliation.reconcile import reconcile_workspace  # type: ignore

            return reconcile_workspace

    def _decide(self, reconciliation: Reconciliation) -> Any:
        """Produit la décision du bras évalué."""
        if self.mode == EvaluationMode.RULES_ONLY:
            rule_engine_cls = self._import_rule_engine()
            engine = rule_engine_cls(self.db, tolerances=self.tolerances)
            return engine.decide(reconciliation)

        agent_runner_cls = self._import_agent_runner()
        runner = agent_runner_cls(self.db)
        return runner.run(reconciliation)

    @staticmethod
    def _import_rule_engine():
        """Importe ``RuleEngine`` (import tardif : §3 de CONTRACTS.md)."""
        try:
            from src.services.reconciliation import RuleEngine  # type: ignore

            return RuleEngine
        except ImportError:
            from src.services.reconciliation.rule_engine import RuleEngine  # type: ignore

            return RuleEngine

    @staticmethod
    def _import_agent_runner():
        """Importe ``AgentRunner`` (import tardif : §6 de CONTRACTS.md)."""
        try:
            from src.services.agent import AgentRunner  # type: ignore

            return AgentRunner
        except ImportError:
            from src.services.agent.agent import AgentRunner  # type: ignore

            return AgentRunner

    # -- persistance et nettoyage ------------------------------------------- #

    def _ensure_persisted(self, cases: Sequence[AnnotatedCase]) -> None:
        """S'assure que les cas annotés ont une ligne en base (FK des résultats)."""
        pending = [case for case in cases if case.id is None]
        if pending:
            self.db.add_all(pending)
            self.db.commit()

    def _persist_result(
        self,
        run: EvaluationRun,
        case: AnnotatedCase,
        outcome: CaseOutcome,
        explanation: str | None,
    ) -> None:
        """Enregistre le résultat d'un cas."""
        precision, recall = precision_recall(outcome.detected_types, outcome.expected_types)
        result = EvaluationResult(
            run_id=run.id,
            annotated_case_id=case.id,
            predicted_decision=outcome.predicted_decision,
            expected_decision=outcome.expected_decision,
            decision_correct=outcome.decision_correct,
            detected_discrepancy_types=list(outcome.detected_types),
            expected_discrepancy_types=list(outcome.expected_types),
            discrepancy_precision=_decimal(precision, 3),
            discrepancy_recall=_decimal(recall, 3),
            approved=outcome.approved,
            false_approval=is_false_approval(outcome),
            requires_human=outcome.requires_human,
            escalated=outcome.escalated,
            explanation=explanation,
            proposed_amount=_decimal(outcome.proposed_amount),
            expected_payable_amount=_decimal(outcome.expected_payable_amount),
            cost_usd=_decimal(outcome.cost_usd, 6),
            latency_ms=outcome.latency_ms,
            tokens_in=outcome.tokens_in,
            tokens_out=outcome.tokens_out,
            error=outcome.error,
        )
        self.db.add(result)
        self.db.commit()

    def _cleanup(self, workspace: Workspace) -> None:
        """Supprime tout ce que le cas a créé : la base reste propre."""
        try:
            for reconciliation in (
                self.db.query(Reconciliation)
                .filter(Reconciliation.workspace_id == workspace.id)
                .all()
            ):
                self.db.delete(reconciliation)
            for document in (
                self.db.query(Document).filter(Document.workspace_id == workspace.id).all()
            ):
                self.db.delete(document)
            self.db.delete(workspace)
            self.db.commit()
        except Exception:  # noqa: BLE001 - le nettoyage ne doit pas masquer l'erreur du cas
            self.db.rollback()
            logger.exception("Nettoyage de l'espace de travail %s échoué", workspace.id)


# --------------------------------------------------------------------------- #
# Ligne de commande
# --------------------------------------------------------------------------- #


def run_campaign(
    db: Session,
    *,
    mode: str,
    model: str | None = None,
    tolerances: ToleranceConfig | None = None,
    dataset_file: Path | None = None,
) -> EvaluationRun:
    """Charge le jeu de données puis exécute une campagne pour un bras donné."""
    cases = load_annotated_cases(db, dataset_file)
    runner = EvaluationRunner(db, mode=mode, model=model, tolerances=tolerances)
    return runner.run(cases)


def main(argv: Sequence[str] | None = None) -> int:
    """Point d'entrée en ligne de commande du protocole d'évaluation."""
    parser = argparse.ArgumentParser(
        description="Protocole d'évaluation InvoiceFlow (O4) : règles seules vs règles + agent."
    )
    parser.add_argument(
        "--mode",
        choices=[mode.value for mode in EvaluationMode],
        action="append",
        help="Bras à exécuter (défaut : les deux).",
    )
    parser.add_argument("--model", default=None, help="Modèle LLM du bras « règles + agent ».")
    parser.add_argument("--dataset", default=None, help="Chemin du fichier cases.json.")
    parser.add_argument("--report", default=None, help="Fichier JSON de sortie du rapport.")
    parser.add_argument("--log-level", default="INFO", help="Niveau de log (défaut : INFO).")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s - %(message)s",
    )

    from src.core.database import SessionLocal  # import tardif : nécessite la configuration

    modes = [EvaluationMode(mode) for mode in args.mode] if args.mode else [
        EvaluationMode.RULES_ONLY,
        EvaluationMode.RULES_PLUS_AGENT,
    ]

    db = SessionLocal()
    try:
        metrics_by_mode: dict[str, dict[str, Any]] = {}
        for mode in modes:
            run = run_campaign(
                db,
                mode=mode.value,
                model=args.model,
                dataset_file=Path(args.dataset) if args.dataset else None,
            )
            metrics_by_mode[mode.value] = run.metrics or {}

        comparison = compare_runs(
            metrics_by_mode.get(EvaluationMode.RULES_ONLY.value, {}),
            metrics_by_mode.get(EvaluationMode.RULES_PLUS_AGENT.value, {}),
        )
        # Marque explicitement une campagne simulee : elle valide la chaine
        # de bout en bout, elle ne mesure pas le gain de l'agent.
        comparison["simulated_agent"] = (
            str(getattr(settings, "LLM_MODE", "real")).strip().lower() == "mock"
        )
        comparison["agent_model"] = (
            MOCK_MODEL_NAME
            if comparison["simulated_agent"]
            else str(args.model or settings.LLM_MODEL)
        )
        payload = json.dumps(comparison, indent=2, ensure_ascii=False, default=str)
        print(payload)
        if args.report:
            Path(args.report).write_text(payload + "\n", encoding="utf-8")
            logger.info("Rapport écrit dans %s", args.report)
    finally:
        db.close()
    return 0


if __name__ == "__main__":  # pragma: no cover - point d'entrée script
    raise SystemExit(main())
