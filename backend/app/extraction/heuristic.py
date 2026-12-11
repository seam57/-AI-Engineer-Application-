"""Rule-based extractor: offline fallback and evaluation baseline. Never invents values."""
import re

from ..utils import parse_date, to_number

NUM_TOKEN = re.compile(r"-?\(?\d[\d,]*(?:\.\d+)?\)?")
DATE_TOKEN = re.compile(
    r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}"
    r"|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}")
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "৳": "BDT", "₹": "INR"}
CODE_RE = re.compile(r"\b(USD|EUR|GBP|BDT|INR|CAD|AUD|JPY|CHF|SGD|AED)\b")
INV_NO_RE = re.compile(r"invoice\s*(?:no\b\.?|number\b|num\b\.?|#|id\b)\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9\-/_.]*)", re.I)
TOTAL_PRIORITY = [r"grand\s+total", r"total\s+due", r"amount\s+due", r"balance\s+due", r"invoice\s+total",
                  r"total\s+amount", r"total"]
ITEM_RE = re.compile(
    r"^(?P<desc>.+?)\s{1,}(?P<qty>\d+(?:\.\d+)?)\s+(?P<price>[^\s\d]{0,3}\s?\d[\d,]*\.\d{2})\s+"
    r"(?P<total>[^\s\d]{0,3}\s?\d[\d,]*\.\d{2})\s*$")


def _last_number(s: str):
    toks = NUM_TOKEN.findall(s)
    for t in reversed(toks):
        v = to_number(t)
        if v is not None:
            return v
    return None


def _amount_line(lines, label_regex, exclude=None):
    pat = re.compile(rf"^\s*(?:{label_regex})\b", re.I)
    hit = None
    for ln in lines:
        if pat.search(ln) and not (exclude and re.search(exclude, ln, re.I)):
            v = _last_number(ln)
            if v is not None:
                hit = v  # keep last occurrence (totals are at the bottom)
    return hit


def extract(text: str) -> dict:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    conf, out = {}, {}

    m = INV_NO_RE.search(text or "")
    out["invoice_number"] = m.group(1).rstrip(".") if m else None
    if m:
        conf["invoice_number"] = 0.85

    date = None
    for ln in lines:
        if re.search(r"\bdue\b", ln, re.I):
            continue
        if re.search(r"invoice\s*date|issue\s*date|date\s*of\s*issue|^date\b", ln, re.I):
            for tok in DATE_TOKEN.findall(ln):
                date = parse_date(tok)
                if date:
                    break
        if date:
            break
    out["invoice_date"] = date
    if date:
        conf["invoice_date"] = 0.8

    supplier = None
    for i, ln in enumerate(lines):
        m2 = re.match(r"^(?:supplier|vendor|seller|issued\s+by|from)\s*[:\-]\s*(.+)$", ln, re.I)
        if m2:
            supplier = m2.group(1).strip()
            conf["supplier_name"] = 0.85
            break
    if not supplier:
        for ln in lines[:4]:
            if not re.match(r"^(tax\s+)?invoice\b", ln, re.I) and re.search(r"[A-Za-z]{3}", ln) and len(ln) < 80:
                supplier = ln
                conf["supplier_name"] = 0.7
                break
    out["supplier_name"] = supplier

    customer = None
    for i, ln in enumerate(lines):
        m3 = re.match(r"^(?:bill(?:ed)?\s*to|customer|client|sold\s*to|buyer)\s*[:\-]?\s*(.*)$", ln, re.I)
        if m3:
            rest = m3.group(1).strip()
            if not rest and i + 1 < len(lines):
                rest = lines[i + 1].strip()
            if rest:
                customer = rest
                conf["customer_name"] = 0.8
                break
    out["customer_name"] = customer

    out["subtotal"] = _amount_line(lines, r"sub\s*-?\s*total|net\s+(?:amount|total)")
    out["tax"] = _amount_line(lines, r"(?:sales\s+)?(?:tax|vat|gst)(?:\s*\(?\d+(?:\.\d+)?\s*%\)?)?")
    total = None
    for pr in TOTAL_PRIORITY:
        total = _amount_line(lines, pr, exclude=r"sub\s*-?\s*total")
        if total is not None:
            break
    out["total"] = total
    for k in ("subtotal", "tax", "total"):
        if out[k] is not None:
            conf[k] = 0.8

    cur, ccf = None, 0.0
    m4 = CODE_RE.search(text or "")
    if m4:
        cur, ccf = m4.group(1), 0.85
    else:
        for sym, code in SYMBOLS.items():
            if sym in (text or ""):
                cur, ccf = code, 0.6
                break
    out["currency"] = cur
    if cur:
        conf["currency"] = ccf

    items = []
    for ln in lines:
        mi = ITEM_RE.match(ln)
        if mi and not re.search(r"total|tax|vat", mi.group("desc"), re.I):
            items.append({"description": mi.group("desc").strip(), "quantity": to_number(mi.group("qty")),
                          "unit_price": to_number(mi.group("price")), "line_total": to_number(mi.group("total"))})
    out["line_items"] = items
    out["field_confidence"] = conf
    out["uncertain_fields"] = []
    out["method"] = "heuristic"
    return out
