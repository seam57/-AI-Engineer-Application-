import re
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .utils import parse_date


class LineItem(BaseModel):
    description: Optional[str] = Field(None, max_length=500)
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None


class InvoiceUpdate(BaseModel):
    invoice_number: Optional[str] = Field(None, max_length=100)
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = Field(None, max_length=255)
    customer_name: Optional[str] = Field(None, max_length=255)
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: Optional[list[LineItem]] = Field(None, max_length=1000)
    approve: bool = False

    @field_validator("invoice_date")
    @classmethod
    def _date(cls, v):
        if v in (None, ""):
            return None
        iso = parse_date(v)
        if not iso:
            raise ValueError("invoice_date must be a valid date (YYYY-MM-DD)")
        return iso

    @field_validator("currency")
    @classmethod
    def _cur(cls, v):
        if v in (None, ""):
            return None
        v = v.upper()
        if not re.fullmatch(r"[A-Z]{3}", v):
            raise ValueError("currency must be a 3-letter ISO code")
        return v


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    severity: str
    field: Optional[str] = None
    message: Optional[str] = None


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: list = []
    field_confidence: dict = {}
    uncertain_fields: list = []
    extraction_method: Optional[str] = None
    source_confidence: Optional[float] = None
    source_ref: Optional[str] = None
    needs_review: bool = False
    reviewed: bool = False
    corrected: bool = False
    issues: list[IssueOut] = []


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    stage: Optional[str] = None
    status: Optional[str] = None
    message: Optional[str] = None
    duration_ms: Optional[int] = None
    created_at: datetime


def doc_summary(d) -> dict:
    inv = d.invoices[0] if d.invoices else None
    return {
        "id": d.id, "filename": d.filename, "ext": d.ext, "size_bytes": d.size_bytes, "status": d.status,
        "stage": d.stage, "progress": d.progress, "error": d.error, "note": d.note, "page_count": d.page_count,
        "extraction_method": d.extraction_method, "attempts": d.attempts, "processing_ms": d.processing_ms,
        "created_at": d.created_at, "updated_at": d.updated_at, "invoice_count": len(d.invoices),
        "needs_review": any(i.needs_review for i in d.invoices),
        "summary": {"invoice_number": inv.invoice_number, "supplier_name": inv.supplier_name,
                    "total": inv.total, "currency": inv.currency} if inv else None,
    }
