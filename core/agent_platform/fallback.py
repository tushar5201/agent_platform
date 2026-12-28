"""A model fallback chain that says why each model failed.

langchain's ModelFallbackMiddleware keeps only the LAST error. When the first model is misconfigured
and the fallback is too, the log shows only the fallback's error and the real first problem stays
hidden. This subclass logs every failure and then lets langchain do the rest unchanged.
"""
from __future__ import annotations

import logging

from langchain.agents.middleware import ModelFallbackMiddleware
from langgraph.errors import GraphBubbleUp

from .guardrails import redact

log = logging.getLogger("agent_platform")
_MAX = 200


def model_name(model: object) -> str:
    """The name a person would recognise: the provider's model id, else the class."""
    for attr in ("model_name", "model"):
        value = getattr(model, attr, None)
        if isinstance(value, str) and value:
            return value
    kind = getattr(model, "_llm_type", None)
    return kind if isinstance(kind, str) and kind else type(model).__name__


def _describe(error: Exception) -> str:
    text = redact(str(error)).replace("\n", " ").strip()
    return f"{type(error).__name__}: {text[:_MAX]}"


class LoggingModelFallbackMiddleware(ModelFallbackMiddleware):
    async def awrap_model_call(self, request, handler):
        async def logged(req):
            try:
                return await handler(req)
            except GraphBubbleUp:
                raise
            except Exception as e:
                log.warning("model call failed: model=%s error=%s",
                            model_name(req.model), _describe(e))
                raise

        return await super().awrap_model_call(request, logged)