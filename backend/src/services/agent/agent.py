"""Agent IA de resolution d'ecarts (objectif O2).

L'agent explique chaque ecart constate entre le bon de commande, le bon de
livraison et la facture, puis propose UNE decision parmi quatre :
``pay``, ``pay_partially``, ``request_correction``, ``escalate``. La decision
reste toujours soumise a une validation humaine.

Boucle d'appel d'outils (6 iterations maximum) :

1. le modele appelle un ou plusieurs outils de lecture (``get_discrepancies``,
   ``get_reconciliation_lines``, ``get_document_text``, ``get_tolerances``,
   ``compute_payable_amount``) ;
2. les observations sont reinjectees dans la conversation ;
3. le modele termine en appelant l'outil final ``propose_decision``.

Si le modele ne conclut pas, une decision de repli **sure** est produite :
``escalate``, ``requires_human=True``, confiance 0.3, montant repris du total
facture (jamais invente).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from src.core.config import settings
from src.models.reconciliation import Reconciliation
from src.services.agent.prompts import build_user_context, system_prompt
from src.services.agent.tools import build_tools
from src.services.llm.client import LLMClient, LLMNotConfiguredError
from src.services.tracing import record_llm_usage, trace

logger = logging.getLogger(__name__)

__all__ = ["AgentOutcome", "AgentRunner", "run_agent"]

#: Nombre maximum d'iterations de la boucle d'appel d'outils.
MAX_ITERATIONS = 6

#: Longueur maximale d'une observation conservee dans la trace de raisonnement.
MAX_OBSERVATION_CHARS = 1200


@dataclass
class AgentOutcome:
    """Decision proposee par l'agent + sa trace de raisonnement."""

    action: str
    rationale: str
    proposed_amount: Decimal
    confidence: float
    requires_human: bool
    detected_types: list[str]
    steps: list[dict]
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    trace_id: str | None = None


def _to_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    """Conversion tolérante vers un Decimal (jamais d'invention de montant)."""
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        logger.warning("Montant illisible : %r", value)
        return default


def _truncate(text: str, limit: int = MAX_OBSERVATION_CHARS) -> str:
    """Tronque une observation pour la trace de raisonnement."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"... [tronque, {len(text)} caracteres]"


class AgentRunner:
    """Execute l'agent de resolution sur un rapprochement."""

    def __init__(self, db: Session, *, client: LLMClient | None = None) -> None:
        self.db = db
        self._client = client

    # -- client -----------------------------------------------------------
    @property
    def client(self) -> LLMClient:
        """Client LLM (injection possible pour les tests)."""
        if self._client is None:
            client = LLMClient()
            if not client.is_configured:
                raise LLMNotConfiguredError(
                    "LLM non configure : l'agent ne peut pas s'executer sans cle "
                    "API (LLM_API_KEY). "
                )
            self._client = client
        return self._client

    # -- execution --------------------------------------------------------
    def run(self, reconciliation: Reconciliation) -> AgentOutcome:
        """L'agent explique chaque ecart et propose une decision.

        Leve ``LLMNotConfiguredError`` si le LLM n'est pas configure.
        """
        client = self.client
        schemas, handlers = build_tools(self.db, reconciliation)

        messages: list[dict] = [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": build_user_context(reconciliation)},
        ]

        steps: list[dict] = []
        detected_types: list[str] = []
        tokens_in = 0
        tokens_out = 0
        cost_usd = 0.0
        model = getattr(client, "model", "") or settings.LLM_MODEL
        trace_id: str | None = None
        started = time.monotonic()

        with trace(
            "agent.resolve_discrepancies",
            input={
                "reconciliation_id": reconciliation.id,
                "workspace_id": reconciliation.workspace_id,
                "prompt_version": settings.PROMPT_VERSION,
            },
            metadata={"workspace_id": reconciliation.workspace_id},
        ) as trace_obj:
            trace_id = getattr(trace_obj, "id", None)

            for iteration in range(1, MAX_ITERATIONS + 1):
                with trace_obj.span("agent.llm_call", metadata={"iteration": iteration}) as span:
                    response = client.chat(
                        messages,
                        tools=schemas,
                        tool_choice="auto",
                        temperature=settings.LLM_TEMPERATURE,
                    )
                    span.update(
                        input={"messages_count": len(messages)},
                        output={
                            "content": response.content,
                            "tool_calls": [call.name for call in response.tool_calls],
                        },
                        usage={"input": response.tokens_in, "output": response.tokens_out},
                    )

                model = response.model or model
                tokens_in += response.tokens_in
                tokens_out += response.tokens_out
                cost_usd += response.cost_usd
                record_llm_usage(
                    trace_obj,
                    model=model,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                )

                messages.append(self._assistant_message(response))

                if not response.tool_calls:
                    steps.append(
                        {
                            "iteration": iteration,
                            "tool": None,
                            "arguments": {},
                            "observation": _truncate(response.content or ""),
                        }
                    )
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "Vous n'avez appele aucun outil. Continuez l'analyse avec "
                                "les outils de lecture, puis terminez par l'appel "
                                "`propose_decision`."
                            ),
                        }
                    )
                    continue

                for call in response.tool_calls:
                    observation = self._run_tool(handlers, call.name, call.arguments)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "name": call.name,
                            "content": json.dumps(observation, ensure_ascii=False, default=str),
                        }
                    )
                    steps.append(
                        {
                            "iteration": iteration,
                            "tool": call.name,
                            "arguments": call.arguments,
                            "observation": _truncate(
                                json.dumps(observation, ensure_ascii=False, default=str)
                            ),
                        }
                    )
                    self._collect_types(observation, detected_types)

                    if call.name == "propose_decision" and observation.get("final"):
                        return self._build_outcome(
                            observation=observation,
                            detected_types=detected_types,
                            steps=steps,
                            model=model,
                            tokens_in=tokens_in,
                            tokens_out=tokens_out,
                            cost_usd=cost_usd,
                            latency_ms=int((time.monotonic() - started) * 1000),
                            trace_id=trace_id,
                        )

            # Repli sur : pas de decision exploitable -> escalade humaine.
            fallback = self._fallback_outcome(
                reconciliation=reconciliation,
                detected_types=detected_types,
                steps=steps,
                model=model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=int((time.monotonic() - started) * 1000),
                trace_id=trace_id,
            )
            try:
                trace_obj.update(output={"action": fallback.action, "escalated": True})
            except Exception:  # pragma: no cover - defensive
                logger.debug("Mise a jour de la trace impossible", exc_info=True)
            return fallback

    # -- helpers ----------------------------------------------------------
    def _assistant_message(self, response: Any) -> dict:
        """Message assistant au format OpenAI (content + tool_calls)."""
        tool_calls = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, ensure_ascii=False, default=str),
                },
            }
            for call in response.tool_calls
        ]
        message: dict = {"role": "assistant", "content": response.content or ""}
        if tool_calls:
            message["tool_calls"] = tool_calls
        return message

    def _run_tool(self, handlers: dict, name: str, arguments: dict) -> dict:
        """Execute un outil et renvoie son observation (ou une erreur)."""
        handler = handlers.get(name)
        if handler is None:
            logger.warning("Outil inconnu demande par le modele : %s", name)
            return {"error": f"Outil inconnu : {name}"}
        try:
            result = handler(arguments or {})
        except Exception as exc:
            logger.warning("Outil %s en echec : %s", name, exc)
            return {"error": str(exc)}
        if isinstance(result, dict):
            return result
        return {"result": result}

    @staticmethod
    def _collect_types(observation: dict, detected_types: list[str]) -> None:
        """Accumule les types d'ecarts vus dans les observations."""
        if not isinstance(observation, dict):
            return
        items = observation.get("discrepancies")
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            type_value = item.get("type")
            if type_value and str(type_value).strip().lower() not in detected_types:
                detected_types.append(str(type_value).strip().lower())

    def _build_outcome(
        self,
        *,
        observation: dict,
        detected_types: list[str],
        steps: list[dict],
        model: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        latency_ms: int,
        trace_id: str | None,
    ) -> AgentOutcome:
        """Construit l'AgentOutcome a partir des arguments de `propose_decision`."""
        agent_types = [
            str(item).strip().lower()
            for item in (observation.get("detected_types") or [])
            if str(item).strip()
        ]
        for item in agent_types:
            if item not in detected_types:
                detected_types.append(item)

        return AgentOutcome(
            action=str(observation.get("action")),
            rationale=str(observation.get("rationale") or ""),
            proposed_amount=_to_decimal(observation.get("proposed_amount")),
            confidence=float(observation.get("confidence") or 0.0),
            requires_human=bool(observation.get("requires_human", True)),
            detected_types=detected_types,
            steps=steps,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            trace_id=trace_id,
        )

    def _fallback_outcome(
        self,
        *,
        reconciliation: Reconciliation,
        detected_types: list[str],
        steps: list[dict],
        model: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        latency_ms: int,
        trace_id: str | None,
    ) -> AgentOutcome:
        """Decision de repli sure : escalade humaine, sans montant invente."""
        amount = _to_decimal(reconciliation.total_invoice_amount, Decimal("0"))
        rationale = (
            "L'agent n'a pas produit de decision exploitable après "
            f"{MAX_ITERATIONS} itérations d'appel d'outils. Aucune conclusion fiable "
            "ne peut être déduite des données disponibles : le rapprochement est "
            "soumis à un arbitrage humain. Montant repris du seul total facturé "
            f"disponible ({amount})."
        )
        return AgentOutcome(
            action="escalate",
            rationale=rationale,
            proposed_amount=amount,
            confidence=0.3,
            requires_human=True,
            detected_types=detected_types,
            steps=steps,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            trace_id=trace_id,
        )


def run_agent(db: Session, reconciliation: Reconciliation) -> AgentOutcome:
    """Raccourci : execute l'agent sur un rapprochement."""
    return AgentRunner(db).run(reconciliation)
