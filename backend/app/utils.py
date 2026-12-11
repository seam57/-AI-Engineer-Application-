import re
from datetime import date, datetime

import pandas as pd
from dateutil import parser as dtparser

_clean = re.compile(r"[^\d,.\-()]")


def _isna(v) -> bool:
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def clean_str(v):
    if v is None or _isna(v):
        return None
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s or None if s.lower() not in ("nan", "none", "null", "nat") else None


def to_number(v):
    """Parse '$1,234.50', '1.234,50', '(100.00)' -> float. Returns None if not a number."""
    if v is None or _isna(v):
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    neg = (s.startswith("(") and s.endswith(")")) or s.startswith("-")
    s = _clean.sub("", s).replace("(", "").replace(")", "").replace("-", "")
    if not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        if s.count(",") == 1 and re.search(r",\d{1,2}$", s):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


def parse_date(v):
    """Return ISO date string or None."""
    if v is None or _isna(v):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    if not s:
        return None
    try:
        return dtparser.parse(s, fuzzy=False).date().isoformat()
    except (ValueError, OverflowError, TypeError):
        return None


def norm_key(s) -> str | None:
    if s is None:
        return None
    k = re.sub(r"[^a-z0-9]", "", str(s).lower())
    return k or None


def close(a, b, tol=0.02) -> bool:
    return abs(a - b) <= tol
