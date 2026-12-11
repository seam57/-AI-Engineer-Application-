import re
from dataclasses import dataclass

from ..utils import norm_key
from .base import PageText

INV_NO = re.compile(r"invoice\s*(?:no\b\.?|number\b|num\b\.?|#|id\b)\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9\-/_.]*)", re.I)


@dataclass
class Segment:
    page_start: int
    page_end: int
    text: str
    confidence: float | None


def segment_pages(pages: list[PageText]) -> list[Segment]:
    """Group consecutive pages into one segment per invoice (new invoice number => new segment)."""
    segs: list[dict] = []
    cur, cur_no = None, None
    for p in pages:
        m = INV_NO.search(p.text or "")
        no = norm_key(m.group(1)) if m else None
        if cur is None or (no and cur_no and no != cur_no):
            cur = {"s": p.page, "e": p.page, "t": [p.text or ""], "c": [p.confidence], "no": no}
            segs.append(cur)
            cur_no = no
        else:
            cur["e"] = p.page
            cur["t"].append(p.text or "")
            cur["c"].append(p.confidence)
            if no and cur_no is None:
                cur_no = no
    out = []
    for s in segs:
        confs = [c for c in s["c"] if c is not None]
        out.append(Segment(s["s"], s["e"], "\n\n".join(s["t"]), min(confs) if confs else None))
    return out


def chunk_text(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    chunks, i = [], 0
    while i < len(text):
        chunks.append(text[i:i + size])
        if i + size >= len(text):
            break
        i += size - overlap
    return chunks
