"""Run the real pipeline over the labeled dataset and report measured metrics.

    python eval/run_eval.py --data eval/data --out eval/report
Set ANTHROPIC_API_KEY (and USE_LLM=1) to evaluate the LLM extractor; without it the rule-based extractor is measured.
"""
import argparse
import json
import os
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/eval.db"
os.environ.setdefault("CELERY_EAGER", "1")

from app.config import settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import Document, Invoice  # noqa: E402
from app.pipeline import run_pipeline  # noqa: E402
from app.utils import norm_key  # noqa: E402

FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]


def eq(f, a, b):
    if a is None or b is None:
        return a is None and b is None
    if f in ("subtotal", "tax", "total"):
        return abs(float(a) - float(b)) < 0.005
    return norm_key(a) == norm_key(b)


def items_match(pred, truth):
    if len(pred) != len(truth):
        return False
    return all(abs((p.get("line_total") or -1) - t["line_total"]) < 0.005 and abs((p.get("quantity") or -1) - t["quantity"]) < 0.005
               for p, t in zip(pred, truth))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(ROOT, "eval", "data"))
    ap.add_argument("--out", default=os.path.join(ROOT, "eval", "report"))
    a = ap.parse_args()
    labels = json.load(open(os.path.join(a.data, "labels.json")))
    init_db()
    per_doc, fmt_stats = [], {}
    f_ok = {f: 0 for f in FIELDS}
    f_tot = {f: 0 for f in FIELDS}
    halluc = null_total = 0
    inv_found = inv_truth = items_ok = items_tot = 0
    flag_tp = flag_fn = flag_fp = 0
    for lab in labels:
        path = os.path.abspath(os.path.join(a.data, lab["file"]))
        ext = os.path.splitext(path)[1].lower()
        with SessionLocal() as db:
            doc = Document(filename=lab["file"], ext=ext, stored_path=path, size_bytes=os.path.getsize(path), status="queued")
            db.add(doc)
            db.commit()
            t = time.perf_counter()
            run_pipeline(db, doc.id)
            dt = time.perf_counter() - t
            doc = db.get(Document, doc.id)
            invs = db.query(Invoice).filter(Invoice.document_id == doc.id).all()
            codes = {i.code for inv in invs for i in inv.issues}
            status = doc.status
            preds = {norm_key(i.invoice_number): i for i in invs if i.invoice_number}
            rec = {"file": lab["file"], "format": lab["format"], "status": status, "seconds": round(dt, 3), "error": doc.error}
            expect_ok = lab["expect"] == "success"
            processed_ok = status != "failed"
            rec["outcome_as_expected"] = processed_ok == expect_ok
            if expect_ok:
                for t_inv in lab["invoices"]:
                    inv_truth += 1
                    p = preds.get(norm_key(t_inv["invoice_number"]))
                    if p:
                        inv_found += 1
                    for f in FIELDS:
                        f_tot[f] += 1
                        pv = getattr(p, f) if p else None
                        f_ok[f] += eq(f, pv, t_inv[f])
                        if t_inv[f] is None:
                            null_total += 1
                            halluc += pv is not None
                    items_tot += 1
                    items_ok += bool(p) and items_match(p.line_items or [], t_inv["line_items"])
                exp = set(lab["expected_flags"])
                flag_tp += len(exp & codes)
                flag_fn += len(exp - codes)
                flag_fp += len({"TOTAL_MISMATCH", "SUBTOTAL_MISMATCH"} & codes - exp)
            per_doc.append(rec)
            s = fmt_stats.setdefault(lab["format"], {"n": 0, "as_expected": 0, "secs": []})
            s["n"] += 1
            s["as_expected"] += rec["outcome_as_expected"]
            s["secs"].append(dt)
    secs = [d["seconds"] for d in per_doc]
    good = [d for d, l in zip(per_doc, labels) if l["expect"] == "success"]
    bad = [d for d, l in zip(per_doc, labels) if l["expect"] == "failure"]
    tot_f, ok_f = sum(f_tot.values()), sum(f_ok.values())
    rep = {
        "environment": {"extractor": "llm" if (settings.use_llm and settings.anthropic_api_key) else "rule-based heuristic",
                        "llm_model": settings.llm_model if settings.anthropic_api_key else None,
                        "documents": len(labels), "invoices_labeled": inv_truth},
        "document_success_rate": round(sum(d["status"] != "failed" for d in good) / len(good), 4),
        "document_failure_rate_on_valid_files": round(sum(d["status"] == "failed" for d in good) / len(good), 4),
        "corrupt_files_handled_gracefully": f"{sum(d['status'] == 'failed' and bool(d['error']) for d in bad)}/{len(bad)}",
        "invoice_detection_recall": round(inv_found / inv_truth, 4),
        "field_accuracy_overall": round(ok_f / tot_f, 4),
        "field_accuracy_by_field": {f: round(f_ok[f] / f_tot[f], 4) for f in FIELDS},
        "line_items_exact_match_rate": round(items_ok / items_tot, 4),
        "hallucination_rate_on_absent_fields": round(halluc / null_total, 4) if null_total else None,
        "validation_flags": {"expected_found": flag_tp, "expected_missed": flag_fn, "mismatch_flags_on_docs_without_printed_error": flag_fp},
        "processing_time_seconds": {"mean": round(statistics.mean(secs), 3), "median": round(statistics.median(secs), 3),
                                    "p95": round(sorted(secs)[int(0.95 * (len(secs) - 1))], 3), "max": max(secs)},
        "by_format": {k: {"n": v["n"], "as_expected": v["as_expected"], "mean_seconds": round(statistics.mean(v["secs"]), 3)}
                      for k, v in fmt_stats.items()},
        "needs_review_documents": sum(d["status"] == "needs_review" for d in per_doc),
        "documents": per_doc,
    }
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    json.dump(rep, open(a.out + ".json", "w"), indent=1)
    md = ["# Evaluation report (measured)", "", f"- Extractor: **{rep['environment']['extractor']}**",
          f"- Documents: {len(labels)} ({inv_truth} labeled invoices)", "",
          "| Metric | Value |", "|---|---|",
          f"| Document success rate (valid files) | {rep['document_success_rate']:.1%} |",
          f"| Failure rate (valid files) | {rep['document_failure_rate_on_valid_files']:.1%} |",
          f"| Corrupt files failed gracefully | {rep['corrupt_files_handled_gracefully']} |",
          f"| Invoice detection recall | {rep['invoice_detection_recall']:.1%} |",
          f"| Field accuracy (overall) | {rep['field_accuracy_overall']:.1%} |",
          f"| Line items exact match | {rep['line_items_exact_match_rate']:.1%} |",
          f"| Hallucination on absent fields | {rep['hallucination_rate_on_absent_fields']:.1%} |",
          f"| Mean / median / p95 time per doc (s) | {rep['processing_time_seconds']['mean']} / {rep['processing_time_seconds']['median']} / {rep['processing_time_seconds']['p95']} |",
          "", "## Field accuracy", "| Field | Accuracy |", "|---|---|"]
    md += [f"| {f} | {v:.1%} |" for f, v in rep["field_accuracy_by_field"].items()]
    md += ["", "## By format", "| Format | n | handled as expected | mean s |", "|---|---|---|---|"]
    md += [f"| {k} | {v['n']} | {v['as_expected']} | {v['mean_seconds']} |" for k, v in rep["by_format"].items()]
    md += ["", f"Validation flags: {rep['validation_flags']}", "",
           "_Dataset is synthetic (see generate_dataset.py); real-world accuracy will differ._"]
    open(a.out + ".md", "w").write("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
