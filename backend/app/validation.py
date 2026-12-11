from datetime import date, timedelta

from sqlalchemy.orm import Session

from .config import settings
from .models import Invoice
from .utils import close, norm_key, parse_date

REQUIRED_ERROR = ["invoice_number", "invoice_date", "supplier_name", "total"]
REQUIRED_WARN = ["customer_name", "currency", "subtotal", "tax"]
REVIEW_WARNING_CODES = {"LOW_CONFIDENCE", "LOW_OCR_CONFIDENCE", "UNVERIFIED_VALUE"}


def _i(code, severity, field, message):
    return {"code": code, "severity": severity, "field": field, "message": message}


def invoice_to_dict(inv: Invoice) -> dict:
    return {k: getattr(inv, k) for k in ("invoice_number", "invoice_date", "supplier_name", "customer_name",
                                          "subtotal", "tax", "total", "currency", "line_items",
                                          "field_confidence", "uncertain_fields")}


def validate_invoice(d: dict, source_confidence: float | None = None) -> list[dict]:
    """Pure validation of one invoice dict. Returns a list of issues."""
    issues = []
    for f in REQUIRED_ERROR:
        if d.get(f) in (None, ""):
            issues.append(_i("MISSING_FIELD", "error", f, f"Required field '{f}' is missing."))
    for f in REQUIRED_WARN:
        if d.get(f) in (None, ""):
            issues.append(_i("MISSING_FIELD", "warning", f, f"Field '{f}' is missing."))
    items = d.get("line_items") or []
    if not items:
        issues.append(_i("MISSING_FIELD", "warning", "line_items", "No line items were found."))

    for f in ("subtotal", "tax", "total"):
        v = d.get(f)
        if v is not None and v < 0:
            issues.append(_i("NEGATIVE_AMOUNT", "error", f, f"'{f}' is negative ({v})."))
    if d.get("total") == 0:
        issues.append(_i("ZERO_TOTAL", "warning", "total", "Total is zero."))

    iso = parse_date(d.get("invoice_date"))
    if d.get("invoice_date") and not iso:
        issues.append(_i("INVALID_DATE", "error", "invoice_date", "Invoice date is not a valid date."))
    elif iso:
        dt = date.fromisoformat(iso)
        if dt > date.today() + timedelta(days=1):
            issues.append(_i("FUTURE_DATE", "warning", "invoice_date", f"Invoice date {iso} is in the future."))
        if dt.year < 1990:
            issues.append(_i("INVALID_DATE", "warning", "invoice_date", f"Invoice date {iso} looks implausible."))

    tol = settings.amount_tolerance + 0.01 * len(items)
    sums = []
    for n, it in enumerate(items, 1):
        q, p, lt = it.get("quantity"), it.get("unit_price"), it.get("line_total")
        for k, v in (("quantity", q), ("unit_price", p), ("line_total", lt)):
            if v is not None and v < 0:
                issues.append(_i("NEGATIVE_AMOUNT", "error", f"line_items[{n}].{k}", f"Line {n}: {k} is negative."))
        if q is not None and p is not None and lt is not None and not close(q * p, lt, settings.amount_tolerance + 0.005 * abs(lt)):
            issues.append(_i("LINE_ITEM_MISMATCH", "error", f"line_items[{n}]",
                             f"Line {n}: quantity {q} x unit price {p} = {round(q * p, 2)}, but line total is {lt}."))
        if lt is not None:
            sums.append(lt)

    items_sum = round(sum(sums), 2) if sums and len(sums) == len(items) else None
    sub, tax, tot = d.get("subtotal"), d.get("tax"), d.get("total")
    if sub is not None and items_sum is not None and not close(sub, items_sum, tol):
        issues.append(_i("SUBTOTAL_MISMATCH", "error", "subtotal",
                         f"Subtotal {sub} does not match the sum of line items {items_sum}."))
    base = sub if sub is not None else items_sum
    if base is not None and tax is not None and tot is not None and not close(base + tax, tot, tol):
        issues.append(_i("TOTAL_MISMATCH", "error", "total",
                         f"Total {tot} does not equal subtotal {base} + tax {tax} = {round(base + tax, 2)}."))
    if sub and tax is not None and sub > 0 and tax / sub > 0.5:
        issues.append(_i("TAX_RATE_SUSPICIOUS", "warning", "tax", f"Tax is {tax / sub:.0%} of subtotal."))

    for f, c in (d.get("field_confidence") or {}).items():
        if d.get(f) is not None and c is not None and c < settings.low_confidence:
            issues.append(_i("LOW_CONFIDENCE", "warning", f, f"Low extraction confidence for '{f}' ({c:.0%})."))
    for u in d.get("uncertain_fields") or []:
        issues.append(_i("UNVERIFIED_VALUE", "warning", u.get("field"),
                         f"Proposed value for '{u.get('field')}' was not found in the document text and was discarded."))
    if source_confidence is not None and source_confidence < settings.min_ocr_confidence:
        issues.append(_i("LOW_OCR_CONFIDENCE", "warning", None,
                         f"Poor scan quality: OCR confidence {source_confidence:.0%}. Verify all values."))
    return issues


def duplicate_issues(db: Session, inv: Invoice) -> list[dict]:
    """Compare with earlier records (lower id) so only the later duplicate is flagged.
    Covers pdf-pdf and pdf-excel cross verification for the same invoice number."""
    if not inv.invoice_number_norm:
        return []
    q = db.query(Invoice).filter(Invoice.invoice_number_norm == inv.invoice_number_norm, Invoice.id < inv.id)
    out = []
    for o in q.all():
        if inv.supplier_norm and o.supplier_norm and inv.supplier_norm != o.supplier_norm:
            continue
        where = f"document #{o.document_id} (invoice #{o.id})"
        if inv.total is not None and o.total is not None and not close(inv.total, o.total, settings.amount_tolerance):
            out.append(_i("CROSS_SOURCE_MISMATCH", "error", "total",
                          f"Same invoice number as {where} but total differs ({inv.total} vs {o.total})."))
        else:
            out.append(_i("DUPLICATE_INVOICE", "error", "invoice_number", f"Duplicate of {where}."))
        for f in ("invoice_date", "customer_name"):
            a, b = getattr(inv, f), getattr(o, f)
            if a and b and norm_key(a) != norm_key(b):
                out.append(_i("CROSS_SOURCE_MISMATCH", "warning", f, f"{f} differs from {where}: '{a}' vs '{b}'."))
    return out


def needs_review(issues: list[dict]) -> bool:
    return any(i["severity"] == "error" or i["code"] in REVIEW_WARNING_CODES for i in issues)
