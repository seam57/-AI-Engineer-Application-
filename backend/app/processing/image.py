from PIL import Image, ImageSequence, UnidentifiedImageError

from ..config import settings
from .base import CorruptedFileError, Extracted, PageText
from .ocr import ocr_image


def extract_image(path: str, on_progress=None) -> Extracted:
    try:
        with Image.open(path) as im:
            im.load()
            frames = []
            for k, fr in enumerate(ImageSequence.Iterator(im)):
                if k >= settings.max_frames:
                    break
                frames.append(fr.convert("RGB").copy())
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, ValueError) as e:
        raise CorruptedFileError(f"Image cannot be read (corrupted or unsupported): {e}") from e
    if not frames:
        raise CorruptedFileError("Image has no frames.")
    pages, warnings = [], []
    for i, fr in enumerate(frames):
        text, conf = ocr_image(fr)
        pages.append(PageText(i + 1, text, "ocr", conf))
        if conf < settings.min_ocr_confidence:
            warnings.append(f"page {i + 1}: low OCR confidence ({conf:.0%})")
        if on_progress:
            on_progress((i + 1) / len(frames))
    return Extracted(pages=pages, method="ocr", page_count=len(pages), extraction_pages=pages, warnings=warnings)
