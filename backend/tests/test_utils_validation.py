from app.utils import parse_date, to_number
from app.validation import needs_review, validate_invoice


def good():
    return {"invoice_number": "A1", "invoice_date": "2024-01-02", "supplier_name": "S", "customer_name": "C",
            "subtotal": 100.0, "tax": 10.0, "total": 110.0, "currency": "USD",
            "line_items": [{"description": "x", "quantity": 2, "unit_price": 50.0, "line_total": 100.0}],
            "field_confidence": {}, "uncertain_fields": []}


def codes(d, **kw):
    return {(i["code"], i["field"]) for i in validate_invoice(d, **kw)}


def test_to_number_formats():
    assert to_number("$1,234.50") == 1234.5
    assert to_number("1.234,50") == 1234.5
    assert to_number("(100.00)") == -100.0
    assert to_number("12,5") == 12.5
    assert to_number("abc") is None and to_number(None) is None and to_number("") is None


def test_parse_date():
    assert parse_date("March 5, 2024") == "2024-03-05"
    assert parse_date("2024-03-05") == "2024-03-05"
    assert parse_date("not a date") is None


def test_clean_invoice_has_no_issues():
    assert validate_invoice(good()) == []


def test_missing_fields():
    d = good()
    d["invoice_number"] = None
    d["customer_name"] = None
    c = codes(d)
    assert ("MISSING_FIELD", "invoice_number") in c and ("MISSING_FIELD", "customer_name") in c
    assert needs_review(validate_invoice(d))


def test_total_mismatch():
    d = good()
    d["total"] = 120.0
    assert ("TOTAL_MISMATCH", "total") in codes(d)


def test_subtotal_mismatch_and_line_item_mismatch():
    d = good()
    d["subtotal"] = 90.0
    d["total"] = 100.0
    assert ("SUBTOTAL_MISMATCH", "subtotal") in codes(d)
    d = good()
    d["line_items"][0]["line_total"] = 99.0
    assert ("LINE_ITEM_MISMATCH", "line_items[1]") in codes(d)


def test_negative_and_future_date():
    d = good()
    d["tax"] = -5.0
    d["invoice_date"] = "2999-01-01"
    c = codes(d)
    assert ("NEGATIVE_AMOUNT", "tax") in c and ("FUTURE_DATE", "invoice_date") in c


def test_low_confidence_and_ocr_flags_review():
    d = good()
    d["field_confidence"] = {"total": 0.3}
    assert needs_review(validate_invoice(d))
    assert needs_review(validate_invoice(good(), source_confidence=0.2))
    assert not needs_review(validate_invoice(good(), source_confidence=0.95))
