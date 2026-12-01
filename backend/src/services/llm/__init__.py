"""Client LLM multimodal compatible OpenAI (appel d'outils).

Ce package expose le client unique utilise par l'extraction de documents et par
l'agent de resolution d'ecarts.
"""
from src.services.llm.client import (
    LLMClient,
    LLMNotConfiguredError,
    LLMResponse,
    ToolCall,
)

__all__ = [
    "LLMClient",
    "LLMNotConfiguredError",
    "LLMResponse",
    "ToolCall",
]
