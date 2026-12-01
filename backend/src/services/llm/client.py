"""Client LLM multimodal compatible OpenAI (appel d'outils).

Le projet InvoiceFlow n'utilise plus Azure Form Recognizer : l'extraction et
l'agent de resolution d'ecarts passent par un LLM multimodal capable d'appeler
des fonctions (function calling). L'endpoint est OpenAI-compatible :
MiniMax par defaut (``https://api.minimax.io/v1``), mais OpenAI, OpenRouter ou
vLLM fonctionnent aussi, le tout etant configurable par variables d'environnement
(``LLM_BASE_URL``, ``LLM_API_KEY``, ``LLM_MODEL``).

Deux garde-fous importants :

* le SDK ``openai`` refuse une cle API vide -> le client HTTP est instancie
  **paresseusement**, au premier appel reellement effectue ;
* aucun appel reseau n'a lieu au niveau module : le module s'importe sans cle
  API et sans connexion.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from src.core.config import settings
from src.services.tracing import estimate_cost_usd

logger = logging.getLogger(__name__)

__all__ = [
    "ToolCall",
    "LLMResponse",
    "LLMClient",
    "LLMNotConfiguredError",
]


class LLMNotConfiguredError(RuntimeError):
    """Le LLM n'est pas configure (LLM_ENABLED=false ou cle API absente)."""


@dataclass
class ToolCall:
    """Un appel d'outil demande par le modele."""

    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    """Reponse normalisee d'un appel chat."""

    content: str | None
    tool_calls: list[ToolCall]
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    raw: dict = field(default_factory=dict)


def _encode_image(data: bytes) -> str:
    """Encode des octets d'image en data-URL base64 (PNG/JPEG/GIF/WEBP)."""
    if not data:
        raise ValueError("Image vide : impossible de l encoder en data-URL.")
    mime = "image/png"
    if data[:3] == b"\xff\xd8\xff":
        mime = "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        mime = "image/gif"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime = "image/webp"
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _parse_arguments(raw_arguments: Any) -> dict:
    """Parse les arguments JSON d'un appel d'outil (tolere une chaine vide)."""
    if raw_arguments is None:
        return {}
    if isinstance(raw_arguments, dict):
        return raw_arguments
    text = str(raw_arguments).strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        logger.warning("Arguments d'appel d'outil non JSON : %s", text[:200])
        return {}
    if isinstance(parsed, dict):
        return parsed
    logger.warning("Arguments d'appel d outil JSON mais non-objet : %r", type(parsed))
    return {}


class LLMClient:
    """Client chat multimodal OpenAI-compatible.

    Exemple :

    >>> client = LLMClient()
    >>> client.chat([{"role": "user", "content": "Bonjour"}])  # doctest: +SKIP
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self.base_url = base_url or settings.LLM_BASE_URL
        self.api_key = api_key if api_key is not None else settings.LLM_API_KEY
        self.model = model or settings.LLM_MODEL
        self.timeout = settings.LLM_TIMEOUT
        self._client: Any = None

    # -- configuration ----------------------------------------------------
    @property
    def is_configured(self) -> bool:
        """Vrai si un appel LLM est possible (LLM_ENABLED + cle non vide)."""
        if not settings.LLM_ENABLED:
            return False
        if self._mock_enabled():
            # Mode simule : aucun appel reseau, aucune cle requise.
            return True
        return bool(self.api_key and str(self.api_key).strip())

    @staticmethod
    def _mock_enabled() -> bool:
        """Vrai si le mode simule est actif (``LLM_MODE=mock``)."""
        return str(getattr(settings, "LLM_MODE", "real")).strip().lower() == "mock"

    def _get_client(self) -> Any:
        """Instancie le SDK openai a la premiere utilisation (jamais a l'import)."""
        if self._client is None:
            if not self.is_configured:
                raise LLMNotConfiguredError(
                    "LLM non configure : definissez LLM_API_KEY et laissez "
                    "LLM_ENABLED=true pour utiliser le LLM multimodal."
                )
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
            )
            logger.debug(
                "Client LLM instancie (model=%s, base_url=%s)", self.model, self.base_url
            )
        return self._client

    # -- preparation des messages -----------------------------------------
    def _prepare_messages(
        self, messages: list[dict], images: list[bytes] | None
    ) -> list[dict]:
        """Copie les messages et injecte les images dans le dernier message user."""
        prepared: list[dict] = [dict(m) for m in messages]
        if not images:
            return prepared

        blocks = [
            {"type": "image_url", "image_url": {"url": _encode_image(img)}}
            for img in images
        ]

        index = None
        for i in range(len(prepared) - 1, -1, -1):
            if prepared[i].get("role") == "user":
                index = i
                break

        if index is None:
            prepared.append({"role": "user", "content": blocks})
            return prepared

        content = prepared[index].get("content")
        if isinstance(content, list):
            new_content: list = list(content) + blocks
        elif isinstance(content, str) and content.strip():
            new_content = [{"type": "text", "text": content}] + blocks
        else:
            new_content = blocks
        prepared[index] = {**prepared[index], "content": new_content}
        return prepared

    # -- appel ------------------------------------------------------------
    def chat(
        self,
        messages: list[dict],
        *,
        tools: list[dict] | None = None,
        tool_choice: str | dict | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: dict | None = None,
        images: list[bytes] | None = None,
    ) -> LLMResponse:
        """Appel chat multimodal.

        ``messages`` : liste de dicts ``{"role": ..., "content": ...}``.
        ``images``   : octets d'images jointes au message utilisateur, encodes
                       en data-URL base64 (le modele doit etre multimodal).
        ``tools``   : schemas OpenAI function-calling.
        ``tool_choice`` : ``"auto"``, ``"none"``, ``"required"`` ou un objet
                       ``{"type": "function", "function": {"name": ...}}`` pour
                       forcer un outil precis.

        Leve ``LLMNotConfiguredError`` si aucune cle API n'est definie.
        """
        if self._mock_enabled():
            # Mode simule : aucune requete reseau, la boucle d'appel d'outils
            # est rejouee a partir des observations des outils.
            from src.services.llm.mock import MOCK_MODEL_NAME, mock_chat

            return mock_chat(
                messages,
                tools=tools,
                model=MOCK_MODEL_NAME,
                temperature=temperature,
                max_tokens=max_tokens,
            )

        if not self.is_configured:
            raise LLMNotConfiguredError(
                "LLM non configure : LLM_ENABLED doit valoir true et LLM_API_KEY "
                "doit etre renseignee."
            )

        client = self._get_client()
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._prepare_messages(messages, images),
        }
        if tools:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        payload["temperature"] = settings.LLM_TEMPERATURE if temperature is None else temperature
        max_tokens_value = settings.LLM_MAX_TOKENS if max_tokens is None else max_tokens
        if max_tokens_value:
            payload["max_tokens"] = max_tokens_value
        if response_format is not None:
            payload["response_format"] = response_format

        started = time.monotonic()
        try:
            completion = client.chat.completions.create(**payload)
        except LLMNotConfiguredError:
            raise
        except Exception as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            raise RuntimeError(
                f"Echec de l'appel LLM (model={self.model}, base_url={self.base_url}, "
                f"{latency_ms}ms) : {exc}"
            ) from exc
        latency_ms = int((time.monotonic() - started) * 1000)

        return self._build_response(completion, latency_ms)

    def _build_response(self, completion: Any, latency_ms: int) -> LLMResponse:
        """Normalise la reponse brute du SDK en ``LLMResponse``."""
        choices = getattr(completion, "choices", None) or []
        message = getattr(choices[0], "message", None) if choices else None

        content = getattr(message, "content", None) if message is not None else None
        if content is not None and not isinstance(content, str):
            content = str(content)

        tool_calls: list[ToolCall] = []
        for raw_call in (getattr(message, "tool_calls", None) or []) if message else []:
            function = getattr(raw_call, "function", None)
            name = getattr(function, "name", "") or ""
            arguments = _parse_arguments(getattr(function, "arguments", None))
            tool_calls.append(
                ToolCall(
                    id=getattr(raw_call, "id", "") or "",
                    name=name,
                    arguments=arguments,
                )
            )

        usage = getattr(completion, "usage", None)
        tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
        tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
        model = getattr(completion, "model", None) or self.model

        raw: dict = {}
        if message is not None:
            if hasattr(message, "model_dump"):
                try:
                    raw = message.model_dump()
                except Exception:  # pragma: no cover - defensive
                    raw = {}
            elif isinstance(message, dict):
                raw = message

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            model=model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=self.estimate_cost(model, tokens_in, tokens_out),
            latency_ms=latency_ms,
            raw=raw,
        )

    # -- cout -------------------------------------------------------------
    def estimate_cost(self, model: str, tokens_in: int, tokens_out: int) -> float:
        """Estimation du cout USD a partir de la table de prix (par 1M tokens)."""
        return estimate_cost_usd(model, tokens_in, tokens_out)
