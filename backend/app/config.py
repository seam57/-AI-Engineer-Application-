import os


def _b(name: str, default: str) -> bool:
    return os.getenv(name, default).lower() in ("1", "true", "yes")


class Settings:
    database_url = os.getenv("DATABASE_URL", "sqlite:///./dev.db")
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    upload_dir = os.getenv("UPLOAD_DIR", "./uploads")
    max_upload_mb = int(os.getenv("MAX_UPLOAD_MB", "100"))
    max_files_per_request = int(os.getenv("MAX_FILES_PER_REQUEST", "50"))
    api_key = os.getenv("API_KEY", "dev-key")
    cors_origins = [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o]

    # background processing: eager = run in-process (no Redis needed, good for dev/tests)
    celery_eager = _b("CELERY_EAGER", "1")

    # OCR / parsing
    ocr_lang = os.getenv("OCR_LANG", "eng")
    ocr_dpi = int(os.getenv("OCR_DPI", "200"))
    ocr_workers = int(os.getenv("OCR_WORKERS", "2"))
    ocr_timeout = int(os.getenv("OCR_TIMEOUT", "90"))
    min_text_chars = int(os.getenv("MIN_TEXT_CHARS", "30"))
    max_frames = int(os.getenv("MAX_FRAMES", "500"))
    max_text_chars = int(os.getenv("MAX_TEXT_CHARS", "8000000"))
    min_ocr_confidence = float(os.getenv("MIN_OCR_CONFIDENCE", "0.6"))

    # LLM extraction
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    llm_model = os.getenv("LLM_MODEL", "claude-sonnet-4-6")
    use_llm = _b("USE_LLM", "1")
    llm_max_chars = int(os.getenv("LLM_MAX_CHARS", "24000"))
    llm_workers = int(os.getenv("LLM_WORKERS", "4"))
    low_confidence = float(os.getenv("LOW_CONFIDENCE", "0.6"))

    # validation
    amount_tolerance = float(os.getenv("AMOUNT_TOLERANCE", "0.02"))

    # embeddings / search
    embedding_backend = os.getenv("EMBEDDING_BACKEND", "hash")  # hash | st
    embedding_model = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    embedding_dim = 384
    semantic_min_score = float(os.getenv("SEMANTIC_MIN_SCORE", "0.12"))
    max_chunks_per_doc = int(os.getenv("MAX_CHUNKS_PER_DOC", "5000"))


settings = Settings()
