import os

from .base import Extracted, UnsupportedFileError  # noqa: F401
from .image import extract_image
from .pdf import extract_pdf
from .spreadsheet import extract_spreadsheet

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
SHEET_EXT = {".xlsx", ".xls", ".csv"}
ALLOWED_EXT = IMAGE_EXT | SHEET_EXT | {".pdf"}


def extract(path: str, ext: str, on_progress=None) -> Extracted:
    ext = ext.lower()
    if not os.path.exists(path):
        raise UnsupportedFileError("Stored file is missing on disk.")
    if ext == ".pdf":
        return extract_pdf(path, on_progress)
    if ext in IMAGE_EXT:
        return extract_image(path, on_progress)
    if ext in SHEET_EXT:
        return extract_spreadsheet(path, ext, on_progress)
    raise UnsupportedFileError(f"Unsupported file type: {ext}")
