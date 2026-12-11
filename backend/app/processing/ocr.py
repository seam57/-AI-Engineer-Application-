import shutil

import pytesseract
from PIL import Image, ImageFile, ImageFilter, ImageOps

from ..config import settings
from .base import OCRUnavailableError, ProcessingError

ImageFile.LOAD_TRUNCATED_IMAGES = False


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def preprocess(img: Image.Image) -> Image.Image:
    """Grayscale, upscale small images, normalise contrast, denoise."""
    img = ImageOps.exif_transpose(img)
    img = img.convert("L")
    longest = max(img.size)
    if longest < 1600:
        scale = 1600 / longest
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    return img.filter(ImageFilter.MedianFilter(3))


def _run(img: Image.Image, psm: int) -> tuple[str, float]:
    try:
        d = pytesseract.image_to_data(
            img, lang=settings.ocr_lang, config=f"--psm {psm} -c preserve_interword_spaces=1",
            output_type=pytesseract.Output.DICT, timeout=settings.ocr_timeout)
    except RuntimeError as e:  # tesseract timeout
        raise ProcessingError(f"OCR timed out: {e}") from e
    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(d["text"]):
        if not str(word).strip():
            continue
        c = float(d["conf"][i])
        if c >= 0:
            confs.append(c)
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(word)
    text = "\n".join(" ".join(ws) for ws in lines.values())
    return text, (sum(confs) / len(confs) / 100.0) if confs else 0.0


def ocr_image(img: Image.Image) -> tuple[str, float]:
    """Return (text, mean word confidence 0-1). Layout mode --psm 6 (uniform block) worked best on invoices in our tests."""
    if not ocr_available():
        raise OCRUnavailableError("Tesseract OCR is not installed on the worker.")
    img = preprocess(img)
    return _run(img, 6)
