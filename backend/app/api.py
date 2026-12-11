import hashlib
import json
import os
import re
import secrets
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session, defer, selectinload

from .config import settings
from .db import get_db
from .models import Document, Invoice, ProcessingEvent
from .pipeline import refresh_doc_status, revalidate
from .processing.router import ALLOWED_EXT
from .schemas import EventOut, InvoiceOut, InvoiceUpdate, doc_summary
from .search import query_documents, semantic_search, snippet
from .tasks import enqueue
from .utils import clean_str, norm_key


def require_api_key(x_api_key: str | None = Header(default=None)):
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(401, "Invalid or missing API key")


router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])

MAGIC = {
    ".pdf": lambda h: b"%PDF" in h[:1024],
    ".png": lambda h: h.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda h: h.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda h: h.startswith(b"\xff\xd8\xff"),
    ".tif": lambda h: h[:4] in (b"II*\x00", b"MM\x00*"),
    ".tiff": lambda h: h[:4] in (b"II*\x00", b"MM\x00*"),
    ".xlsx": lambda h: h.startswith(b"PK\x03\x04"),
    ".xls": lambda h: h.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
    ".csv": lambda h: b"\x00" not in h,
}


def safe_name(name: str | None) -> str:
    base = os.path.basename((name or "upload").replace("\\", "/"))
    return re.sub(r"[\x00-\x1f]", "", base)[:255] or "upload"


async def _save(db: Session, f: UploadFile):
    name = safe_name(f.filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXT:
        return {"filename": name, "accepted": False,
                "error": f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXT))}"}
    os.makedirs(settings.upload_dir, exist_ok=True)
    stored = os.path.join(settings.upload_dir, f"{uuid4().hex}{ext}")  # server-generated name: no path traversal
    limit, size, head, h = settings.max_upload_mb * 1024 * 1024, 0, b"", hashlib.sha256()
    too_big = False
    with open(stored, "wb") as out:
        while chunk := await f.read(1024 * 1024):
            if not head:
                head = chunk[:1024]
            size += len(chunk)
            if size > limit:
                too_big = True
                break
            h.update(chunk)
            out.write(chunk)
    if too_big:
        os.remove(stored)
        return {"filename": name, "accepted": False, "error": f"File exceeds {settings.max_upload_mb} MB limit"}
    digest = h.hexdigest()
    existing = db.query(Document).filter(Document.sha256 == digest, Document.status != "failed").first() if size else None
    if existing:
        os.remove(stored)
        return {"filename": name, "accepted": True, "duplicate_file": True, "document_id": existing.id,
                "status": existing.status}
    doc = Document(filename=name, ext=ext, stored_path=stored, size_bytes=size, sha256=digest, status="queued",
                   stage="queued", progress=0)
    pre_error = None
    if size == 0:
        pre_error = "File is empty."
    elif not MAGIC[ext](head):
        pre_error = f"File content does not look like a valid {ext} file (corrupted or wrong extension)."
    if pre_error:
        doc.status, doc.error, doc.stage = "failed", pre_error, "failed"
    db.add(doc)
    db.flush()
    db.add(ProcessingEvent(document_id=doc.id, stage="upload", status="error" if pre_error else "ok",
                           message=pre_error or f"{size} bytes received"))
    db.commit()
    return {"filename": name, "accepted": not pre_error, "document_id": doc.id, "status": doc.status,
            "error": pre_error, "_enqueue": not pre_error}


@router.post("/documents", status_code=202)
async def upload_documents(background: BackgroundTasks, files: list[UploadFile] = File(...),
                           db: Session = Depends(get_db)):
    if not files:
        raise HTTPException(400, "No files provided")
    if len(files) > settings.max_files_per_request:
        raise HTTPException(413, f"At most {settings.max_files_per_request} files per request")
    results = []
    for f in files:
        r = await _save(db, f)
        if r.pop("_enqueue", False):
            enqueue(r["document_id"], background)
        results.append(r)
    return {"results": results}


@router.get("/documents")
def list_documents(q: str | None = None, status: str | None = None, supplier: str | None = None,
                   customer: str | None = None, currency: str | None = None, needs_review: bool | None = None,
                   invoice_number: str | None = None, date_from: str | None = None, date_to: str | None = None,
                   min_total: float | None = None, max_total: float | None = None,
                   limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    query = query_documents(db, q, status, supplier, customer, currency, needs_review, date_from, date_to,
                            min_total, max_total, invoice_number)
    total = query.with_entities(func.count(Document.id)).scalar()
    rows = (query.options(defer(Document.text), selectinload(Document.invoices))
            .order_by(Document.id.desc()).limit(limit).offset(offset).all())
    return {"total": total, "items": [doc_summary(d) for d in rows]}


def _get_doc(db, doc_id) -> Document:
    doc = db.get(Document, doc_id, options=[defer(Document.text)])
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    doc = _get_doc(db, doc_id)
    return {**doc_summary(doc),
            "invoices": [InvoiceOut.model_validate(i) for i in doc.invoices],
            "events": [EventOut.model_validate(e) for e in doc.events]}


@router.get("/documents/{doc_id}/status")
def get_status(doc_id: int, db: Session = Depends(get_db)):
    d = _get_doc(db, doc_id)
    return {"id": d.id, "status": d.status, "stage": d.stage, "progress": d.progress, "error": d.error}


@router.get("/documents/{doc_id}/text")
def get_text(doc_id: int, offset: int = Query(0, ge=0), limit: int = Query(20000, ge=1, le=200000),
             db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    t = doc.text or ""
    return {"id": doc.id, "length": len(t), "offset": offset, "text": t[offset:offset + limit]}


@router.get("/documents/{doc_id}/file")
def download(doc_id: int, db: Session = Depends(get_db)):
    doc = _get_doc(db, doc_id)
    if not os.path.exists(doc.stored_path):
        raise HTTPException(404, "File missing on disk")
    return FileResponse(doc.stored_path, filename=doc.filename)


@router.post("/documents/{doc_id}/reprocess", status_code=202)
def reprocess(doc_id: int, background: BackgroundTasks, db: Session = Depends(get_db)):
    doc = _get_doc(db, doc_id)
    if doc.status in ("queued", "processing"):
        raise HTTPException(409, f"Document is already {doc.status}")
    doc.status, doc.stage, doc.progress, doc.error = "queued", "queued", 0, None
    db.add(ProcessingEvent(document_id=doc.id, stage="reprocess", status="ok", message="Reprocessing requested"))
    db.commit()
    enqueue(doc.id, background)
    return {"id": doc.id, "status": doc.status}


@router.post("/documents/reprocess-failed", status_code=202)
def reprocess_failed(background: BackgroundTasks, db: Session = Depends(get_db)):
    ids = [d.id for d in db.query(Document).options(defer(Document.text)).filter(Document.status == "failed").all()]
    for i in ids:
        d = db.get(Document, i)
        d.status, d.stage, d.progress, d.error = "queued", "queued", 0, None
        db.add(ProcessingEvent(document_id=i, stage="reprocess", status="ok", message="Bulk reprocess of failed jobs"))
    db.commit()
    for i in ids:
        enqueue(i, background)
    return {"requeued": ids}


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    doc = _get_doc(db, doc_id)
    path = doc.stored_path
    db.delete(doc)
    db.commit()
    if not db.query(Document).filter(Document.stored_path == path).first() and os.path.exists(path):
        os.remove(path)


# ---------------------------------------------------------------- invoices
def _get_invoice(db, inv_id) -> Invoice:
    inv = db.get(Invoice, inv_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


@router.get("/invoices/{inv_id}", response_model=InvoiceOut)
def get_invoice(inv_id: int, db: Session = Depends(get_db)):
    return _get_invoice(db, inv_id)


@router.patch("/invoices/{inv_id}", response_model=InvoiceOut)
def correct_invoice(inv_id: int, body: InvoiceUpdate, db: Session = Depends(get_db)):
    inv = _get_invoice(db, inv_id)
    data = body.model_dump(exclude_unset=True)
    approve = data.pop("approve", False)
    changes, conf = {}, dict(inv.field_confidence or {})
    for k, new in data.items():
        if k in ("invoice_number", "supplier_name", "customer_name"):
            new = clean_str(new)
        old = getattr(inv, k)
        if old != new:
            changes[k] = {"from": old, "to": new}
            setattr(inv, k, new)
            conf[k] = 1.0  # human-verified
    inv.field_confidence = conf
    inv.invoice_number_norm, inv.supplier_norm = norm_key(inv.invoice_number), norm_key(inv.supplier_name)
    if changes:
        inv.corrected = True
        inv.uncertain_fields = [u for u in (inv.uncertain_fields or []) if u.get("field") not in changes]
        db.add(ProcessingEvent(document_id=inv.document_id, stage="manual_correction", status="ok",
                               message=json.dumps({"invoice_id": inv.id, "changes": changes}, default=str)[:4000]))
    inv.reviewed = approve
    revalidate(db, inv)
    refresh_doc_status(db, db.get(Document, inv.document_id, options=[defer(Document.text)]))
    db.commit()
    db.refresh(inv)
    return inv


@router.post("/invoices/{inv_id}/approve", response_model=InvoiceOut)
def approve_invoice(inv_id: int, db: Session = Depends(get_db)):
    return correct_invoice(inv_id, InvoiceUpdate(approve=True), db)


# ---------------------------------------------------------------- search & stats
@router.get("/search")
def search(q: str = Query(..., min_length=1, max_length=500), mode: str = Query("hybrid", pattern="^(keyword|semantic|hybrid)$"),
           status: str | None = None, supplier: str | None = None, currency: str | None = None,
           needs_review: bool | None = None, date_from: str | None = None, date_to: str | None = None,
           min_total: float | None = None, max_total: float | None = None,
           limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    from .models import Chunk

    filters = dict(status=status, supplier=supplier, currency=currency, needs_review=needs_review,
                   date_from=date_from, date_to=date_to, min_total=min_total, max_total=max_total)
    hits: dict[int, dict] = {}
    if mode in ("keyword", "hybrid"):
        docs = (query_documents(db, q, **filters).options(defer(Document.text), selectinload(Document.invoices))
                .order_by(Document.id.desc()).limit(limit).all())
        for d in docs:
            c = db.query(Chunk.text).filter(Chunk.document_id == d.id, Chunk.text.ilike(f"%{q}%")).first()
            hits[d.id] = {"document": doc_summary(d), "match": "keyword", "score": None,
                          "snippet": snippet(c[0], q) if c else (d.filename)}
    if mode in ("semantic", "hybrid"):
        sem = semantic_search(db, q, limit)
        if any(v is not None for v in filters.values()):
            allowed = {i for (i,) in query_documents(db, None, **filters).with_entities(Document.id).all()}
            sem = [s for s in sem if s["document_id"] in allowed]
        for s in sem:
            if s["document_id"] in hits:
                hits[s["document_id"]]["score"] = s["score"]
                continue
            d = db.get(Document, s["document_id"], options=[defer(Document.text), selectinload(Document.invoices)])
            hits[d.id] = {"document": doc_summary(d), "match": "semantic", "score": s["score"], "snippet": s["snippet"]}
    results = list(hits.values())[:limit]
    return {"query": q, "mode": mode, "count": len(results), "results": results}


@router.get("/stats")
def stats(db: Session = Depends(get_db)):
    by = dict(db.query(Document.status, func.count(Document.id)).group_by(Document.status).all())
    finished = sum(by.get(s, 0) for s in ("done", "needs_review", "failed"))
    ok = by.get("done", 0) + by.get("needs_review", 0)
    avg = db.query(func.avg(Document.processing_ms)).filter(Document.processing_ms.isnot(None)).scalar()
    return {"by_status": by, "total": sum(by.values()),
            "success_rate": round(ok / finished, 4) if finished else None,
            "failure_rate": round(by.get("failed", 0) / finished, 4) if finished else None,
            "avg_processing_ms": round(avg) if avg else None}
