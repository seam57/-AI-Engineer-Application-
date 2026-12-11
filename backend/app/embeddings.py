import hashlib
import re

import numpy as np

from .config import settings

_model = None


def _hash_one(text: str) -> list[float]:
    """Dependency-free hashed bag-of-words embedding (lexical, NOT truly semantic). Dev/test fallback."""
    v = np.zeros(settings.embedding_dim, dtype=np.float32)
    toks = re.findall(r"\w+", (text or "").lower())
    for t in toks + [a + "_" + b for a, b in zip(toks, toks[1:])]:
        h = int(hashlib.md5(t.encode()).hexdigest(), 16)
        v[h % settings.embedding_dim] += 1.0 if (h >> 64) & 1 else -1.0
    n = np.linalg.norm(v)
    return (v / n).tolist() if n else v.tolist()


def _st(texts: list[str]) -> list[list[float]]:
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(settings.embedding_model)
    return _model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    if settings.embedding_backend == "st":
        return _st(texts)
    return [_hash_one(t) for t in texts]
