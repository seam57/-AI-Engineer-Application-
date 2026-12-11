import json
import re

from ..config import settings
from ..utils import clean_str, parse_date, to_number
from .prompts import SYSTEM_PROMPT, USER_TEMPLATE

FIELDS_TEXT = ("invoice_number", "supplier_name", "customer_name")
FIELDS_NUM = ("subtotal", "tax", "total")


def call_llm(text: str) -> dict:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=90, max_retries=3)
    msg = client.messages.create(
        model=settings.llm_model, max_tokens=4000, temperature=0, system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": USER_TEMPLATE.format(text=text)}])
    raw = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    return parse_json(raw)


def parse_json(raw: str) -> dict:
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("LLM returned no JSON object")
    return json.loads(raw[start:end + 1])


def normalize(raw: dict) -> dict:
    """Flatten the LLM's {value, confidence, evidence} structure and coerce types."""
    out, conf = {}, {}

    def get(name):
        v = raw.get(name)
        if isinstance(v, dict):
            return v.get("value"), v.get("confidence")
        return v, None

    for k in FIELDS_TEXT:
        v, c = get(k)
        out[k] = clean_str(v)
        if out[k] is not None:
            conf[k] = _c(c)
    for k in FIELDS_NUM:
        v, c = get(k)
        out[k] = to_number(v)
        if out[k] is not None:
            conf[k] = _c(c)
    v, c = get("invoice_date")
    out["invoice_date"] = parse_date(v)
    if out["invoice_date"]:
        conf["invoice_date"] = _c(c)
    v, c = get("currency")
    cur = (clean_str(v) or "").upper()
    out["currency"] = cur if re.fullmatch(r"[A-Z]{3}", cur) else None
    if out["currency"]:
        conf["currency"] = _c(c)
    items = []
    for it in raw.get("line_items") or []:
        if isinstance(it, dict):
            items.append({"description": clean_str(it.get("description")), "quantity": to_number(it.get("quantity")),
                          "unit_price": to_number(it.get("unit_price")), "line_total": to_number(it.get("line_total"))})
    out["line_items"] = items
    out["field_confidence"] = conf
    out["uncertain_fields"] = []
    out["is_invoice"] = raw.get("is_invoice", True) is not False
    return out


def _c(c):
    try:
        return max(0.0, min(1.0, float(c)))
    except (TypeError, ValueError):
        return 0.5
