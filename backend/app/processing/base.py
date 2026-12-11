from dataclasses import dataclass, field


class ProcessingError(Exception):
    """Non-retryable failure with a user-readable message."""


class CorruptedFileError(ProcessingError):
    pass


class UnsupportedFileError(ProcessingError):
    pass


class OCRUnavailableError(ProcessingError):
    pass


@dataclass
class PageText:
    page: int
    text: str
    method: str  # text | ocr | sheet | failed
    confidence: float | None = None  # 0-1 for OCR pages


@dataclass
class Extracted:
    pages: list[PageText]
    method: str
    page_count: int
    extraction_pages: list[PageText] = field(default_factory=list)  # pages that go through AI extraction
    structured_invoices: list[dict] = field(default_factory=list)   # directly parsed (spreadsheets)
    warnings: list[str] = field(default_factory=list)
