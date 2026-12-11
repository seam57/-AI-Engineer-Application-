# Architecture

```mermaid
flowchart LR
  U[React UI] -->|REST + X-API-Key| API[FastAPI]
  API -->|save file, metadata| PG[(PostgreSQL + pgvector)]
  API -->|enqueue job| R[(Redis)]
  R --> W[Celery worker]
  W --> RT{file type}
  RT -->|digital PDF| PDF[PyMuPDF text]
  RT -->|scanned PDF / image / TIFF| OCR[Tesseract OCR + preprocessing]
  RT -->|XLSX/XLS/CSV| SP[pandas/openpyxl parser]
  PDF & OCR --> SEG[Invoice segmentation]
  SEG --> EX[LLM extraction -> grounding check]
  SP --> VAL
  EX --> VAL[Validation rules + duplicate/cross-source checks]
  VAL --> PG
  W --> EMB[Embeddings -> chunks] --> PG
  U -->|search| API
```

## Data model

```mermaid
erDiagram
  documents ||--o{ invoices : has
  documents ||--o{ processing_events : logs
  documents ||--o{ chunks : indexed_as
  invoices ||--o{ validation_issues : has
  invoices ||--o{ chunks : indexed_as
  documents { int id PK  string filename  string sha256  string status  text text  int page_count  int processing_ms }
  invoices { int id PK  int document_id FK  string invoice_number  string invoice_date  string supplier_name  string customer_name  numeric subtotal  numeric tax  numeric total  string currency  json line_items  json field_confidence  bool needs_review }
  validation_issues { int id PK  int invoice_id FK  string code  string severity  string field  text message }
  processing_events { int id PK  int document_id FK  string stage  string status  text message  int duration_ms }
  chunks { int id PK  int document_id FK  int invoice_id FK  text text  vector embedding }
```

## Key design decisions

| Decision | Why |
|---|---|
| Python backend (FastAPI) instead of NestJS | OCR, PDF, pandas and LLM libraries are Python-native; one language for API and workers. |
| PostgreSQL + pgvector | One store for metadata, JSON results, full-text search and vector search. No extra vector DB to operate. |
| Celery + Redis | Durable background jobs (`acks_late`), concurrency control, retries; OCR/LLM never block the API. |
| Digital text first, OCR only for pages without text | A 1000-page PDF is mostly fast text extraction; OCR runs per page in batches with a thread pool. |
| Invoice segmentation | One large PDF/sheet can hold many invoices; a new invoice number starts a new record. |
| Grounding check after the LLM | Every extracted value must be found in the source text, otherwise it is nulled and flagged - the model cannot invent values. |
| Validation separate from extraction | Deterministic, unit-tested rules; the later duplicate is flagged, the original stays clean. |
| Human in the loop | Corrections re-run validation; approvals recorded; full history in `processing_events`. |
| SQLite fallback for tests/dev | Embedding column is `JSON` off-Postgres so the full test-suite runs without Docker. |

## Security
API-key auth on all routes (constant-time compare), server-generated file names (no path traversal), extension allow-list +
magic-byte check + size limit, ORM queries only (no SQL injection), non-root container, secrets in `.env`, document text
treated as data in the LLM prompt (prompt-injection guard), `nosniff`/`X-Frame-Options` headers.
