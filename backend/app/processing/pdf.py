from concurrent.futures import ThreadPoolExecutor

import pymupdf as fitz  # PyMuPDF
from PIL import Image

from ..config import settings
from .base import CorruptedFileError, Extracted, PageText, ProcessingError
from .ocr import ocr_image


def extract_pdf(path: str, on_progress=None, batch: int = 16) -> Extracted:
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise CorruptedFileError(f"PDF cannot be opened (corrupted or not a PDF): {e}") from e
    try:
        if doc.needs_pass:
            raise ProcessingError("PDF is password protected.")
        n = doc.page_count
        if n == 0:
            raise CorruptedFileError("PDF has no pages.")
        pages: list[PageText | None] = [None] * n
        warnings: list[str] = []
        to_ocr: list[int] = []
        for i in range(n):
            try:
                t = doc[i].get_text("text")
            except Exception:
                t = ""
            if len(t.strip()) >= settings.min_text_chars:
                pages[i] = PageText(i + 1, t, "text")
            else:
                to_ocr.append(i)
        if on_progress:
            on_progress(0.2 if to_ocr else 1.0)

        done = 0
        for s in range(0, len(to_ocr), batch):
            idxs = to_ocr[s:s + batch]
            imgs = []
            for i in idxs:
                try:
                    pix = doc[i].get_pixmap(dpi=settings.ocr_dpi)
                    imgs.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
                except Exception as e:
                    imgs.append(None)
                    warnings.append(f"page {i + 1}: render failed ({e})")
            with ThreadPoolExecutor(max_workers=max(1, settings.ocr_workers)) as ex:
                results = list(ex.map(lambda im: ocr_image(im) if im is not None else None, imgs))
            for i, r in zip(idxs, results):
                if r is None:
                    pages[i] = PageText(i + 1, "", "failed", 0.0)
                else:
                    pages[i] = PageText(i + 1, r[0], "ocr", r[1])
            done += len(idxs)
            if on_progress:
                on_progress(0.2 + 0.8 * done / len(to_ocr))

        failed = sum(1 for p in pages if p.method == "failed")
        if failed > n / 2:
            raise CorruptedFileError("More than half of the pages could not be read.")
        method = "ocr" if len(to_ocr) == n else ("text" if not to_ocr else "mixed")
        return Extracted(pages=pages, method=method, page_count=n, extraction_pages=pages, warnings=warnings)
    finally:
        doc.close()
