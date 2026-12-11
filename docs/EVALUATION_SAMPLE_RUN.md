# Evaluation report (measured)

- Extractor: **rule-based heuristic**
- Documents: 64 (74 labeled invoices)

| Metric | Value |
|---|---|
| Document success rate (valid files) | 100.0% |
| Failure rate (valid files) | 0.0% |
| Corrupt files failed gracefully | 4/4 |
| Invoice detection recall | 83.8% |
| Field accuracy (overall) | 82.4% |
| Line items exact match | 74.3% |
| Hallucination on absent fields | 0.0% |
| Mean / median / p95 time per doc (s) | 0.296 / 0.029 / 0.918 |

## Field accuracy
| Field | Accuracy |
|---|---|
| invoice_number | 83.8% |
| invoice_date | 83.8% |
| supplier_name | 83.8% |
| customer_name | 81.1% |
| subtotal | 82.4% |
| tax | 82.4% |
| total | 83.8% |
| currency | 78.4% |

## By format
| Format | n | handled as expected | mean s |
|---|---|---|---|
| png | 6 | 6 | 0.705 |
| pdf_digital | 24 | 24 | 0.016 |
| xlsx | 7 | 7 | 0.041 |
| csv | 4 | 4 | 0.021 |
| pdf_scanned | 10 | 10 | 0.847 |
| jpg | 6 | 6 | 0.636 |
| tiff | 3 | 3 | 0.54 |
| corrupt | 4 | 4 | 0.011 |

Validation flags: {'expected_found': 15, 'expected_missed': 0, 'mismatch_flags_on_docs_without_printed_error': 19}

_Dataset is synthetic (see generate_dataset.py); real-world accuracy will differ._