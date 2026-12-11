from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, ForeignKey, Index, Integer,
                        Numeric, String, Text, TypeDecorator)
from sqlalchemy.orm import relationship

from .config import settings
from .db import Base

try:
    from pgvector.sqlalchemy import Vector
except ImportError:  # pragma: no cover
    Vector = None


class EmbeddingType(TypeDecorator):
    """pgvector on PostgreSQL, JSON elsewhere (SQLite for tests/dev)."""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql" and Vector is not None:
            return dialect.type_descriptor(Vector(settings.embedding_dim))
        return dialect.type_descriptor(JSON())


def now():
    return datetime.now(timezone.utc)


Money = Numeric(18, 2, asdecimal=False)


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    filename = Column(String(255), nullable=False)
    ext = Column(String(10), nullable=False)
    stored_path = Column(String(512), nullable=False)
    size_bytes = Column(Integer, default=0)
    sha256 = Column(String(64), index=True)
    status = Column(String(20), default="queued", index=True)  # queued|processing|done|needs_review|failed
    stage = Column(String(40))
    progress = Column(Integer, default=0)
    error = Column(Text)
    note = Column(Text)
    page_count = Column(Integer)
    extraction_method = Column(String(30))
    attempts = Column(Integer, default=0)
    processing_ms = Column(Integer)
    text = Column(Text)
    created_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now)

    invoices = relationship("Invoice", back_populates="document", cascade="all, delete-orphan")
    events = relationship("ProcessingEvent", back_populates="document", cascade="all, delete-orphan",
                          order_by="ProcessingEvent.id")


class Invoice(Base):
    __tablename__ = "invoices"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False)
    invoice_number = Column(String(100))
    invoice_number_norm = Column(String(100), index=True)
    invoice_date = Column(String(10))  # ISO yyyy-mm-dd
    supplier_name = Column(String(255))
    supplier_norm = Column(String(255))
    customer_name = Column(String(255))
    subtotal = Column(Money)
    tax = Column(Money)
    total = Column(Money)
    currency = Column(String(3))
    line_items = Column(JSON, default=list)
    field_confidence = Column(JSON, default=dict)
    uncertain_fields = Column(JSON, default=list)
    extraction_method = Column(String(30))
    source_confidence = Column(Float)  # OCR confidence 0-1, None for digital text
    source_ref = Column(String(100))   # pages / sheet rows
    needs_review = Column(Boolean, default=False, index=True)
    reviewed = Column(Boolean, default=False)
    corrected = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now)

    document = relationship("Document", back_populates="invoices")
    issues = relationship("ValidationIssue", back_populates="invoice", cascade="all, delete-orphan",
                          order_by="ValidationIssue.id")


class ValidationIssue(Base):
    __tablename__ = "validation_issues"
    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), index=True, nullable=False)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False)
    code = Column(String(40), nullable=False)
    severity = Column(String(10), nullable=False)  # error | warning
    field = Column(String(40))
    message = Column(Text)
    invoice = relationship("Invoice", back_populates="issues")


class ProcessingEvent(Base):
    __tablename__ = "processing_events"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False)
    stage = Column(String(40))
    status = Column(String(20))
    message = Column(Text)
    duration_ms = Column(Integer)
    created_at = Column(DateTime(timezone=True), default=now)
    document = relationship("Document", back_populates="events")


class Chunk(Base):
    __tablename__ = "chunks"
    id = Column(Integer, primary_key=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    page_start = Column(Integer)
    page_end = Column(Integer)
    text = Column(Text, nullable=False)
    embedding = Column(EmbeddingType)


Index("ix_invoices_supplier_norm", Invoice.supplier_norm)
