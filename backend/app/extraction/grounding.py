"""Anti-hallucination: any extracted value that cannot be found in the source text is discarded."""
import re

from ..utils import parse_date, to_number
from .heuristic import DATE_TOKEN, NUM_TOKEN, SYMBOLS


def _n(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (s or "").lower())).strip()


def numbers_in(text: str) -> set[float]:
    return {round(v, 2) for v in (to_number(t) for t in NUM_TOKEN.findall(text)) if v is not None}


def _has_num(v, nums) -> bool:
    return v is None or any(abs(abs(v) - abs(x)) < 0.005 for x in nums)


def ground(data: dict, text: str) -> dict:
    ntext, nums = _n(text), numbers_in(text)
    dates = {parse_date(t) for t in DATE_TOKEN.findall(text)} - {None}
    unc = list(data.get("uncertain_fields") or [])

    def drop(field, reason):
        unc.append({"field": field, "proposed": data.get(field), "reason": reason})
        data[field] = None
        data.get("field_confidence", {}).pop(field, None)

    for f in ("invoice_number", "supplier_name", "customer_name"):
        if data.get(f) and _n(data[f]) not in ntext:
            drop(f, "value not found in document text")
    for f in ("subtotal", "tax", "total"):
        if data.get(f) is not None and not _has_num(data[f], nums):
            drop(f, "amount not found in document text")
    if data.get("invoice_date") and data["invoice_date"] not in dates:
        drop("invoice_date", "date not found in document text")
    cur = data.get("currency")
    if cur and cur not in text and not any(s in text for s, c in SYMBOLS.items() if c == cur):
        drop("currency", "currency not found in document text")

    kept = []
    for i, it in enumerate(data.get("line_items") or []):
        desc_ok = not it.get("description") or _n(it["description"]) in ntext
        nums_ok = all(_has_num(it.get(k), nums) for k in ("quantity", "unit_price", "line_total"))
        if desc_ok and nums_ok:
            kept.append(it)
        else:
            unc.append({"field": f"line_items[{i}]", "proposed": it, "reason": "line item not found in document text"})
    data["line_items"] = kept
    data["uncertain_fields"] = unc
    return data
