# AI-Powered Document Intelligence System

Upload invoices (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) -> text/OCR/spreadsheet parsing -> LLM extraction (with a
no-invention guard) -> validation -> searchable API + React UI with manual correction.

Stack: **FastAPI · Celery + Redis · PostgreSQL + pgvector · Tesseract · PyMuPDF · pandas/openpyxl · Claude API · React (Vite)**.
Architecture diagram + DB schema: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).
AI prompts and AI-assistance disclosure: [`docs/PROMPTS_AND_AI_DISCLOSURE.md`](docs/PROMPTS_AND_AI_DISCLOSURE.md).

## Run with Docker
```bash
cp .env.example .env          # set API_KEY, optionally ANTHROPIC_API_KEY
docker compose up --build     # first build is slow (installs torch for semantic search)
# UI:  http://localhost:8080      API docs: http://localhost:8000/docs
```
Faster build without real semantic embeddings: `INSTALL_ML=0 EMBEDDING_BACKEND=hash docker compose up --build`.
No `ANTHROPIC_API_KEY`? The system falls back to the rule-based extractor (clearly labelled in each result).

## Run locally without Docker (SQLite, in-process jobs)
This is the setup used for development, tests and the evaluation below.

1. Install **Tesseract OCR**
   - Windows: installer from https://github.com/UB-Mannheim/tesseract/wiki, then add `C:\Program Files\Tesseract-OCR` to PATH
   - macOS: `brew install tesseract` · Ubuntu: `sudo apt install tesseract-ocr`
   - Check: `tesseract --version`
2. Backend (terminal 1)
```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate        # Git Bash on Windows. Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
export CELERY_EAGER=1                # PowerShell: $env:CELERY_EAGER="1"
uvicorn app.main:app --reload        # API_KEY defaults to "dev-key"
```
   API docs: http://127.0.0.1:8000/docs · health: http://127.0.0.1:8000/health
3. Frontend (terminal 2)
```bash
cd frontend
npm install
npm run dev                          # http://localhost:5173
```
Optional: set `ANTHROPIC_API_KEY` before starting the backend to use the LLM extractor instead of the rule-based one.

## Tests
```bash
cd backend && python -m pytest -q       # 27 tests: parsing, OCR, extraction, grounding, validation, API, failures
```
Covers digital/scanned PDFs, multi-page + multi-invoice PDFs, multi-sheet XLSX, CSV, corrupted PDF/image/XLSX/CSV, wrong
extension, oversize/unsupported types, duplicates, cross-source mismatch, correction -> revalidation, failed-job reprocess.

## Evaluation (actual measured metrics)
```bash
python eval/generate_dataset.py --n 60 --out eval/data --seed 42   # labeled synthetic dataset (+4 corrupt files)
python eval/run_eval.py                                            # writes eval/report.json and eval/report.md
ANTHROPIC_API_KEY=... python eval/run_eval.py --out eval/report_llm   # optional: evaluate the LLM extractor
```
Results of my run (rule-based extractor, 64 synthetic documents incl. 4 corrupt files, Windows, CPU only;
full output in `eval/report.md` and `eval/report.json`):

| Metric | Result |
|---|---|
| Document success rate (valid files) | 100.0% |
| Failure rate (valid files) | 0.0% |
| Corrupt files failed gracefully | 4/4 |
| Invoice detection recall | 83.8% |
| Field accuracy (overall) | 82.6% |
| Line items exact match | 74.3% |
| Hallucination on absent fields | 0.0% |
| Time per document (mean / median / p95) | 1.23s / 0.22s / 1.34s |

Analysis
- Digital PDFs, XLSX and CSV are parsed reliably. The accuracy loss comes from deliberately degraded scans
  (blur, noise, rotation), where Tesseract misreads digits or labels.
- The validation layer flags many of these as `SUBTOTAL_MISMATCH` / `TOTAL_MISMATCH`, so they go to manual
  review instead of being silently accepted.
- Absent fields are returned as `null`; no values were invented (0% hallucination on absent fields).
- The first OCR call is slower (Tesseract warm-up), which inflates the PNG mean time.

Limitations of this evaluation: the dataset is synthetic, so real-world accuracy will differ, and the LLM extractor
was not evaluated in this run.

## API (all under `/api`, header `X-API-Key`)
| Method | Path | Purpose |
|---|---|---|
| POST | `/documents` | Upload many files (multipart `files`) -> 202, per-file result |
| GET | `/documents` | List + filters (`q,status,supplier,customer,currency,needs_review,date_from,date_to,min_total,max_total`) |
| GET | `/documents/{id}` · `/status` · `/text` · `/file` | Details + issues + history · live progress · extracted text · original |
| POST | `/documents/{id}/reprocess` · `/documents/reprocess-failed` | Re-run failed/any job |
| PATCH | `/invoices/{id}` | Manual correction (+`approve`), re-validates |
| POST | `/invoices/{id}/approve` | Mark reviewed |
| GET | `/search?q=&mode=keyword\|semantic\|hybrid` | Keyword (Postgres FTS) + vector search with the same filters |
| GET | `/stats` | Counts, success/failure rate, avg processing time |

## Validation rules
Missing required fields · invalid/future dates · negative amounts · `qty x unit price != line total` · `sum(lines) != subtotal`
· `subtotal + tax != total` · suspicious tax rate · low extraction/OCR confidence · values the LLM proposed that are not in the
document (discarded) · duplicate invoice · same invoice number with a different total in another file (PDF-vs-PDF and
PDF-vs-Excel cross-check). Any error or low-confidence flag sets `needs_review`.

## Scalability notes
Per-page OCR in batches with a thread pool; segment-level LLM calls in parallel; pgvector HNSW + GIN full-text indexes;
workers scale horizontally (`docker compose up --scale worker=4`); large uploads streamed to disk, never held in memory.

## Security notes
API-key auth on all routes, server-generated file names (no path traversal), extension allow-list + magic-byte check +
size limit, ORM queries only, non-root container, secrets in `.env`, document text treated as data in the LLM prompt.

## Known limitations
Single shared API key (no per-user auth/JWT or rate limiting); no Alembic migrations (`create_all`); ambiguous `dd/mm`
dates are parsed month-first by the rule-based path; no table-structure OCR (line items from scans depend on text layout);
handwriting unsupported. The Docker setup was not exercised end-to-end; development, tests and evaluation ran on
SQLite + in-process jobs with Tesseract. Semantic search with the default `hash` embedding is lexical; real semantic
search needs `EMBEDDING_BACKEND=st` (sentence-transformers) on PostgreSQL + pgvector.