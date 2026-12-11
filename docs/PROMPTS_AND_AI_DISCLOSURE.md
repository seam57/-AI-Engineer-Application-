# AI prompts and disclosure

## Runtime prompt (used by the application)
The extraction prompt lives in `backend/app/extraction/prompts.py` (system prompt + user template). Key rules:
never invent/infer/calculate values, return `null` when absent, copy an `evidence` snippet, give a confidence,
ISO dates, treat document text as data. Output is additionally verified by `extraction/grounding.py`.

## AI-assisted development disclosure
- Tool used: Claude (Anthropic) assisted with this project: initial scaffold (backend, tests, evaluation scripts,
  frontend, Docker setup) and later review/fixes, generated from the assignment text.
- Human work: <EDIT: write what YOU personally did - e.g. read and understood the code, ran the tests and evaluation,
  chose the stack, tested the UI, recorded the walkthrough. Only list what is true.>
- Development prompts (summary): (1) the assignment text, asking for a full implementation of Tasks 1-7;
  (2) a request to review the project against the assignment; (3) a request to fix the issues found.
- Known review findings that were fixed with AI help: OCR test fragile across Tesseract builds (test now pins DPI),
  evaluation numbers inconsistent across files (stale report removed, README regenerated from `eval/report.md`).
- All metrics in `eval/report.md` come from running `eval/run_eval.py`; tests were run with `pytest` (27 passing).