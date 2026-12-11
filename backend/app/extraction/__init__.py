import logging

from ..config import settings
from . import heuristic, llm
from .grounding import ground

log = logging.getLogger(__name__)


def extract_invoice(text: str) -> dict:
    """Extract structured invoice data from text. LLM when configured, else rule-based.
    Result always passes through grounding so unsupported values become null."""
    text = (text or "")[: settings.llm_max_chars]
    if settings.use_llm and settings.anthropic_api_key:
        try:
            data = llm.normalize(llm.call_llm(text))
            if not data.pop("is_invoice", True):
                data = {"invoice_number": None, "total": None, "line_items": [], "field_confidence": {},
                        "uncertain_fields": [], "method": "llm"}
                return data
            data["method"] = "llm"
            return ground(data, text)
        except Exception as e:  # network/API/parse failure -> degrade, do not crash the job
            log.warning("LLM extraction failed, using heuristic fallback: %s", e)
            data = ground(heuristic.extract(text), text)
            data["method"] = "heuristic_fallback"
            data["warning"] = f"LLM extraction failed ({type(e).__name__}); rule-based fallback used"
            return data
    return ground(heuristic.extract(text), text)


def is_empty(d: dict) -> bool:
    return not (d.get("invoice_number") or d.get("total") is not None or d.get("subtotal") is not None
                or d.get("line_items"))
