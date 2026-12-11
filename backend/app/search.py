import numpy as np
from sqlalchemy import func, or_, text as sql_text
from sqlalchemy.orm import Session

from .config import settings
from .embeddings import embed
from .models import Chunk, Document, Invoice


def query_documents(db: Session, q: str | None = None, status: str | None = None, supplier: str | None = None,
                    customer: str | None = None, currency: str | None = None, needs_review: bool | None = None,
                    date_from: str | None = None, date_to: str | None = None, min_total: float | None = None,
                    max_total: float | None = None, invoice_number: str | None = None):
    query = db.query(Document)
    if status:
        query = query.filter(Document.status == status)
    inv_filters = []
    if supplier:
        inv_filters.append(Invoice.supplier_name.ilike(f"%{supplier}%"))
    if customer:
        inv_filters.append(Invoice.customer_name.ilike(f"%{customer}%"))
    if currency:
        inv_filters.append(Invoice.currency == currency.upper())
    if needs_review is not None:
        inv_filters.append(Invoice.needs_review == needs_review)
    if date_from:
        inv_filters.append(Invoice.invoice_date >= date_from)
    if date_to:
        inv_filters.append(Invoice.invoice_date <= date_to)
    if min_total is not None:
        inv_filters.append(Invoice.total >= min_total)
    if max_total is not None:
        inv_filters.append(Invoice.total <= max_total)
    if invoice_number:
        inv_filters.append(Invoice.invoice_number.ilike(f"%{invoice_number}%"))
    if inv_filters:
        query = query.filter(Document.id.in_(db.query(Invoice.document_id).filter(*inv_filters)))
    if q:
        like = f"%{q}%"
        inv_match = db.query(Invoice.document_id).filter(or_(
            Invoice.invoice_number.ilike(like), Invoice.supplier_name.ilike(like), Invoice.customer_name.ilike(like)))
        if db.get_bind().dialect.name == "postgresql":
            text_match = func.to_tsvector("simple", func.coalesce(Document.text, "")).op("@@")(
                func.plainto_tsquery("simple", q))
        else:
            text_match = Document.text.ilike(like)
        query = query.filter(or_(Document.filename.ilike(like), Document.id.in_(inv_match), text_match))
    return query


def snippet(text: str | None, q: str, width: int = 160) -> str:
    if not text:
        return ""
    i = text.lower().find(q.lower())
    if i < 0:
        return text[:width].replace("\n", " ")
    s = max(0, i - width // 2)
    return text[s:s + width].replace("\n", " ")


def semantic_search(db: Session, q: str, limit: int = 20) -> list[dict]:
    qv = embed([q])[0]
    if db.get_bind().dialect.name == "postgresql":
        vec = "[" + ",".join(f"{x:.6f}" for x in qv) + "]"
        rows = db.execute(sql_text(
            "SELECT id, document_id, invoice_id, text, 1 - (embedding <=> CAST(:v AS vector)) AS score "
            "FROM chunks ORDER BY embedding <=> CAST(:v AS vector) LIMIT :k"), {"v": vec, "k": limit * 4}).mappings().all()
        scored = [(r["document_id"], r["invoice_id"], r["text"], float(r["score"])) for r in rows]
    else:
        chunks = db.query(Chunk.document_id, Chunk.invoice_id, Chunk.text, Chunk.embedding).all()
        if not chunks:
            return []
        mat = np.array([c.embedding for c in chunks], dtype=np.float32)
        sims = mat @ np.array(qv, dtype=np.float32)
        scored = [(c.document_id, c.invoice_id, c.text, float(s)) for c, s in zip(chunks, sims)]
        scored.sort(key=lambda x: -x[3])
    best: dict[int, dict] = {}
    for doc_id, inv_id, txt, score in scored:
        if score < settings.semantic_min_score or doc_id in best:
            continue
        best[doc_id] = {"document_id": doc_id, "invoice_id": inv_id, "score": round(score, 4),
                        "snippet": txt[:200].replace("\n", " ")}
        if len(best) >= limit:
            break
    return list(best.values())
