import re

import pandas as pd

from ..utils import clean_str, parse_date, to_number
from .base import CorruptedFileError, Extracted, PageText

ALIASES = {
    "invoice_number": ["invoice number", "invoice no", "invoice #", "invoice id", "inv no", "inv number", "invoice"],
    "invoice_date": ["invoice date", "inv date", "date", "issue date"],
    "supplier_name": ["supplier", "supplier name", "vendor", "vendor name", "seller"],
    "customer_name": ["customer", "customer name", "client", "buyer", "bill to"],
    "currency": ["currency", "ccy"],
    "subtotal": ["subtotal", "sub total", "net amount", "net total"],
    "tax": ["tax", "vat", "gst", "tax amount"],
    "total": ["total", "grand total", "total amount", "invoice total", "amount due"],
    "description": ["description", "item", "item description", "product", "line item"],
    "quantity": ["qty", "quantity"],
    "unit_price": ["unit price", "price", "rate", "unit cost"],
    "line_total": ["line total", "amount", "line amount", "item total"],
}
LOOKUP = {a: k for k, v in ALIASES.items() for a in v}
INVOICE_LEVEL = ["invoice_date", "supplier_name", "customer_name", "currency", "subtotal", "tax", "total"]


def _norm_header(x) -> str:
    return re.sub(r"\s+", " ", str(x).strip().lower().replace("_", " "))


def read_tables(path: str, ext: str) -> list[tuple[str, pd.DataFrame]]:
    try:
        if ext == ".csv":
            last = None
            for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
                try:
                    df = pd.read_csv(path, header=None, sep=None, engine="python", dtype=object,
                                     encoding=enc, on_bad_lines="skip", skip_blank_lines=True)
                    return [("csv", df)]
                except UnicodeDecodeError as e:
                    last = e
            raise CorruptedFileError(f"CSV encoding not supported: {last}")
        sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
        return list(sheets.items())
    except CorruptedFileError:
        raise
    except pd.errors.EmptyDataError as e:
        raise CorruptedFileError("Spreadsheet is empty.") from e
    except Exception as e:
        raise CorruptedFileError(f"Spreadsheet cannot be parsed (corrupted or unsupported): {e}") from e


def _detect_header(df: pd.DataFrame):
    for i in range(min(10, len(df))):
        hits = {LOOKUP[h] for h in (_norm_header(x) for x in df.iloc[i]) if h in LOOKUP}
        if len(hits) >= 2:
            return i
    return None


def _sheet_text(name: str, df: pd.DataFrame, limit_rows: int = 20000) -> str:
    return f"## Sheet: {name}\n" + df.head(limit_rows).to_csv(index=False, header=False)


def _first(series):
    for v in series:
        if clean_str(v) is not None:
            return v
    return None


def invoices_from_frame(df: pd.DataFrame, header_row: int, sheet: str) -> list[dict]:
    cols, seen = [], set()
    for j, h in enumerate(df.iloc[header_row]):
        key = LOOKUP.get(_norm_header(h), f"extra_{j}")
        if key in seen:
            key = f"dup_{key}_{j}"
        seen.add(key)
        cols.append(key)
    body = df.iloc[header_row + 1:].copy()
    body.columns = cols
    body["_row"] = body.index + 1
    body = body.dropna(how="all", subset=[c for c in cols])
    if body.empty:
        return []
    if "invoice_number" in cols:
        body["invoice_number"] = body["invoice_number"].map(clean_str).ffill()
        groups = [(k, g) for k, g in body.groupby("invoice_number", sort=False, dropna=True)]
    elif "total" in cols or "line_total" in cols:
        groups = [(None, body)]  # one invoice per sheet
    else:
        return []

    out = []
    for key, g in groups:
        def val(c):
            return _first(g[c]) if c in g.columns else None

        items = []
        for _, r in g.iterrows():
            it = {
                "description": clean_str(r.get("description")),
                "quantity": to_number(r.get("quantity")),
                "unit_price": to_number(r.get("unit_price")),
                "line_total": to_number(r.get("line_total")),
            }
            if any(v is not None for v in it.values()):
                items.append(it)
        inv = {
            "invoice_number": clean_str(key),
            "invoice_date": parse_date(val("invoice_date")),
            "supplier_name": clean_str(val("supplier_name")),
            "customer_name": clean_str(val("customer_name")),
            "subtotal": to_number(val("subtotal")),
            "tax": to_number(val("tax")),
            "total": to_number(val("total")),
            "currency": (clean_str(val("currency")) or "").upper()[:3] or None,
            "line_items": items,
            "method": "spreadsheet",
            "uncertain_fields": [],
            "source_ref": f"{sheet}!rows {int(g['_row'].min())}-{int(g['_row'].max())}",
        }
        inv["field_confidence"] = {k: 1.0 for k in
                                   ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                                    "subtotal", "tax", "total", "currency") if inv.get(k) is not None}
        inv["_text"] = _render(inv)
        out.append(inv)
    return out


def _render(inv: dict) -> str:
    head = (f"Invoice {inv['invoice_number']} | date {inv['invoice_date']} | supplier {inv['supplier_name']} | "
            f"customer {inv['customer_name']} | {inv['currency'] or ''} subtotal {inv['subtotal']} "
            f"tax {inv['tax']} total {inv['total']}")
    items = "; ".join(f"{i['description']} x{i['quantity']}" for i in inv["line_items"][:30])
    return head + ("\nItems: " + items if items else "")


def extract_spreadsheet(path: str, ext: str, on_progress=None) -> Extracted:
    tables = read_tables(path, ext)
    pages, extraction_pages, structured, warnings = [], [], [], []
    for idx, (name, df) in enumerate(tables, start=1):
        df = df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
        if df.empty:
            warnings.append(f"sheet '{name}' is empty")
            continue
        txt = _sheet_text(str(name), df)
        page = PageText(idx, txt, "sheet")
        pages.append(page)
        hdr = _detect_header(df)
        found = invoices_from_frame(df, hdr, str(name)) if hdr is not None else []
        if found:
            structured.extend(found)
        else:
            extraction_pages.append(page)
        if on_progress:
            on_progress(idx / len(tables))
    if not pages:
        raise CorruptedFileError("Spreadsheet contains no data.")
    return Extracted(pages=pages, method="spreadsheet", page_count=len(pages),
                     extraction_pages=extraction_pages, structured_invoices=structured, warnings=warnings)
