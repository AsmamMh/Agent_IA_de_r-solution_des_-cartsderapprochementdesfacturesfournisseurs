"""Extraction structuree de documents par LLM multimodal (remplace Azure Form Recognizer)."""
from src.services.extraction.extractor import (
    EXTRACTION_TOOL,
    EXTRACTION_TOOL_NAME,
    ExtractionError,
    ExtractionResult,
    ExtractedLine,
    extract_document,
)

#: Alias de compatibilite (CONTRATS.md section 5 mentionne les deux noms).
ExtractedResult = ExtractionResult

__all__ = [
    "extract_document",
    "ExtractionResult",
    "ExtractedResult",
    "ExtractedLine",
    "ExtractionError",
    "EXTRACTION_TOOL",
    "EXTRACTION_TOOL_NAME",
]
