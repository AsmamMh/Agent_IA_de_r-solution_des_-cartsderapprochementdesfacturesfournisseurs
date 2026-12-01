"""Langfuse tracing with a graceful no-op fallback.

The subject sheet requires Langfuse for traces and cost accounting. Langfuse is
optional at runtime: when it is disabled (offline, CI, no keys) every helper
below degrades to a local recorder instead of raising, so the pipeline never
breaks because observability is missing.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from src.core.config import settings

logger = logging.getLogger(__name__)

# Approximate USD per 1M tokens: (input, output)
PRICE_TABLE: dict[str, tuple[float, float]] = {
    "MiniMax-M3.1-Flash": (0.30, 1.20),
    "MiniMax-M3": (1.00, 4.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}
_DEFAULT_PRICE = (1.00, 4.00)


def estimate_cost_usd(model: str, tokens_in: int, tokens_out: int) -> float:
    """Estimate the USD cost of a call from the price table."""
    price_in, price_out = PRICE_TABLE.get(model, _DEFAULT_PRICE)
    return (tokens_in / 1_000_000) * price_in + (tokens_out / 1_000_000) * price_out


class _NoopSpan:
    """A span that records locally and never raises."""

    def __init__(self, trace: "_NoopTrace", name: str) -> None:
        self._trace = trace
        self.name = name
        self.input: dict | None = None
        self.output: Any = None
        self.metadata: dict = {}
        self.usage: dict | None = None
        self.started_at = time.monotonic()

    def update(self, **kwargs: Any) -> None:
        for key in ("input", "output", "metadata", "usage"):
            if key in kwargs and kwargs[key] is not None:
                setattr(self, key, kwargs[key])

    def end(self, **kwargs: Any) -> None:
        self.update(**kwargs)


class _NoopTrace:
    """Local trace used when Langfuse is disabled.

    It keeps the same surface as the Langfuse trace so callers never branch.
    """

    def __init__(self, name: str, input: dict | None = None,
                 metadata: dict | None = None, session_id: str | None = None) -> None:
        self.id = None
        self.name = name
        self.input = input
        self.output: Any = None
        self.metadata = dict(metadata or {})
        self.usage: dict | None = None
        self.session_id = session_id
        self.spans: list[_NoopSpan] = []
        self.started_at = time.monotonic()

    @contextmanager
    def span(self, name: str, **kwargs: Any) -> Iterator[_NoopSpan]:
        span = _NoopSpan(self, name)
        self.spans.append(span)
        try:
            yield span
        finally:
            span.end()

    def update(self, **kwargs: Any) -> None:
        for key in ("input", "output", "metadata", "usage"):
            if key in kwargs and kwargs[key] is not None:
                setattr(self, key, kwargs[key])


def get_client():
    """Return a Langfuse client, or None when tracing is disabled."""
    if not settings.LANGFUSE_ENABLED:
        return None
    if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY):
        logger.warning("LANGFUSE_ENABLED is true but keys are missing - tracing disabled")
        return None
    try:
        from langfuse import Langfuse

        return Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            host=settings.LANGFUSE_HOST,
        )
    except Exception as exc:  # pragma: no cover - depends on optional dependency
        logger.warning("Langfuse client unavailable: %s", exc)
        return None


@contextmanager
def trace(name: str, *, workspace_id: str | None = None, input: dict | None = None,
          metadata: dict | None = None, session_id: str | None = None) -> Iterator[Any]:
    """Context manager yielding a trace object (real or local no-op)."""
    meta = dict(metadata or {})
    if workspace_id:
        meta.setdefault("workspace_id", workspace_id)

    client = get_client()
    if client is None:
        local = _NoopTrace(name, input=input, metadata=meta, session_id=session_id)
        try:
            yield local
        finally:
            logger.debug("local trace %s spans=%d", name, len(local.spans))
        return

    trace_obj = client.trace(
        name=name,
        input=input,
        metadata=meta,
        session_id=session_id,
    )
    try:
        yield trace_obj
    except Exception as exc:
        try:
            trace_obj.update(output={"error": str(exc)})
        except Exception:
            pass
        raise
    finally:
        try:
            client.flush()
        except Exception:
            pass


def record_llm_usage(trace_obj, *, model: str, tokens_in: int, tokens_out: int) -> float:
    """Attach LLM usage to the trace and return the estimated USD cost."""
    cost = estimate_cost_usd(model, tokens_in, tokens_out)
    usage = {"input": tokens_in, "output": tokens_out, "total": tokens_in + tokens_out,
             "cost_usd": cost, "model": model}
    try:
        if hasattr(trace_obj, "update"):
            trace_obj.update(usage=usage)
    except Exception:
        logger.debug("could not attach usage to trace", exc_info=True)
    return cost
