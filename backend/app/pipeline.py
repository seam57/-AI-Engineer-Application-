import logging
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session

from .config import settings
from .embeddings import embed
from .extraction import extract_invoice, is_empty
from .models import Chunk, Document, Invoice, ProcessingEvent, ValidationIssue
from .processing import extract
from .processing.base import ProcessingError
from .processing.segments import chunk_text, segment_pages
from .utils import norm_key
from .validation import duplicate_issues, invoice_to_dict, needs_review, validate_invoice

log = logging.getLogger(__name__)
INVOICE_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total",
                  "currency")


def _clean(s):
    return s.replace("\x00", "") if isinstance(s, str) else s


def event(db, doc, stage, status, message=None, ms=None):
    db.add(ProcessingEvent(document_id=doc.id, stage=stage, status=status, message=_clean(message), duration_ms=ms))


def _progress(db, doc, stage, pct):
    doc.stage, doc.progress = stage, int(pct)
    db.commit()


def revalidate(db: Session, inv: Invoice):
    db.query(ValidationIssue).filter(ValidationIssue.invoice_id == inv.id).delete()
    issues = validate_invoice(invoice_to_dict(inv), inv.source_confidence) + duplicate_issues(db, inv)
    for i in issues:
        db.add(ValidationIssue(invoice_id=inv.id, document_id=inv.document_id, **i))
    inv.needs_review = (not inv.reviewed) and needs_review(issues)
    return issues


def refresh_doc_status(db: Session, doc: Document):
    if doc.status in ("done", "needs_review"):
        invs = db.query(Invoice).filter(Invoice.document_id == doc.id).all()
        doc.status = "needs_review" if (not invs or any(i.needs_review for i in invs)) else "done"


def run_pipeline(db: Session, doc_id: int):
    doc = db.get(Document, doc_id)
    if doc is None:
        return
    t0 = time.perf_counter()
    doc.status, doc.error, doc.note, doc.progress, doc.stage = "processing", None, None, 0, "starting"
    doc.attempts = (doc.attempts or 0) + 1
    db.query(ValidationIssue).filter(ValidationIssue.document_id == doc.id).delete()
    db.query(Chunk).filter(Chunk.document_id == doc.id).delete()
    db.query(Invoice).filter(Invoice.document_id == doc.id).delete()
    event(db, doc, "start", "ok", f"attempt {doc.attempts}")
    db.commit()
    try:
        t = time.perf_counter()
        ex = extract(doc.stored_path, doc.ext, on_progress=lambda f: _progress(db, doc, "extracting_text", 5 + 35 * f))
        event(db, doc, "extract_text", "ok",
              f"{ex.page_count} page(s), method={ex.method}" + ("; " + "; ".join(ex.warnings[:5]) if ex.warnings else ""),
              int((time.perf_counter() - t) * 1000))
        doc.page_count, doc.extraction_method = ex.page_count, ex.method
        doc.text = _clean("\n\n".join(p.text for p in ex.pages)[: settings.max_text_chars])
        _progress(db, doc, "ai_extraction", 45)

        t = time.perf_counter()
        items = []
        for d in ex.structured_invoices:
            txt, ref = d.pop("_text", ""), d.pop("source_ref", None)
            items.append({"data": d, "text": txt, "conf": None, "ref": ref})
        segs = segment_pages(ex.extraction_pages)
        with ThreadPoolExecutor(max_workers=max(1, settings.llm_workers)) as pool:
            results = list(pool.map(lambda s: (s, extract_invoice(s.text)), segs))
        for seg, d in results:
            if not is_empty(d):
                ref = f"page {seg.page_start}" if seg.page_start == seg.page_end else f"pages {seg.page_start}-{seg.page_end}"
                items.append({"data": d, "text": seg.text, "conf": seg.confidence, "ref": ref})
        warn = [d["warning"] for _, d in results if d.get("warning")]
        event(db, doc, "ai_extraction", "warning" if warn else "ok",
              f"{len(items)} invoice(s) found" + (f"; {warn[0]}" if warn else ""), int((time.perf_counter() - t) * 1000))
        _progress(db, doc, "validation", 75)

        t = time.perf_counter()
        created = []
        for it in items:
            d = it["data"]
            inv = Invoice(document_id=doc.id, **{k: _clean(d.get(k)) for k in INVOICE_FIELDS},
                          line_items=d.get("line_items") or [], field_confidence=d.get("field_confidence") or {},
                          uncertain_fields=d.get("uncertain_fields") or [], extraction_method=d.get("method"),
                          source_confidence=it["conf"], source_ref=it["ref"])
            inv.invoice_number_norm = norm_key(inv.invoice_number)
            inv.supplier_norm = norm_key(inv.supplier_name)
            db.add(inv)
            created.append((inv, it))
        db.flush()
        for inv, _ in created:
            revalidate(db, inv)
        event(db, doc, "validation", "ok", f"{sum(1 for i, _ in created if i.needs_review)} need review",
              int((time.perf_counter() - t) * 1000))
        _progress(db, doc, "indexing", 85)

        t = time.perf_counter()
        rows = []
        for inv, it in created:
            rows.append((inv.id, None, None, f"{inv.supplier_name or ''} invoice {inv.invoice_number or ''} "
                         f"customer {inv.customer_name or ''} date {inv.invoice_date or ''} "
                         f"total {inv.currency or ''} {inv.total if inv.total is not None else ''}"))
            rows += [(inv.id, None, None, c) for c in chunk_text(it["text"])]
        if not created:
            rows = [(None, p.page, p.page, c) for p in ex.pages for c in chunk_text(p.text)]
        rows = rows[: settings.max_chunks_per_doc]
        for s in range(0, len(rows), 64):
            batch = rows[s:s + 64]
            for (inv_id, ps, pe, txt), vec in zip(batch, embed([_clean(r[3]) for r in batch])):
                db.add(Chunk(document_id=doc.id, invoice_id=inv_id, page_start=ps, page_end=pe,
                             text=_clean(txt), embedding=vec))
        event(db, doc, "indexing", "ok", f"{len(rows)} chunk(s) embedded", int((time.perf_counter() - t) * 1000))

        if not created:
            doc.status, doc.note = "needs_review", "No invoice data detected in this document."
        else:
            doc.status = "needs_review" if any(i.needs_review for i, _ in created) else "done"
        doc.processing_ms = int((time.perf_counter() - t0) * 1000)
        doc.stage, doc.progress = "complete", 100
        event(db, doc, "complete", doc.status, None, doc.processing_ms)
        db.commit()
    except ProcessingError as e:
        _fail(db, doc_id, str(e), t0)
    except Exception as e:  # noqa: BLE001 - never leave a job stuck in 'processing'
        log.exception("pipeline crashed for document %s", doc_id)
        _fail(db, doc_id, f"Unexpected error: {type(e).__name__}: {e}", t0)


def _fail(db: Session, doc_id: int, msg: str, t0: float):
    db.rollback()
    doc = db.get(Document, doc_id)
    doc.status, doc.error, doc.stage = "failed", msg[:2000], "failed"
    doc.processing_ms = int((time.perf_counter() - t0) * 1000)
    event(db, doc, "failed", "error", msg[:2000], doc.processing_ms)
    db.commit()
