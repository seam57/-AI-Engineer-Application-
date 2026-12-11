import os
import sys
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ["CELERY_EAGER"] = "1"
os.environ["USE_LLM"] = "0"
os.environ["API_KEY"] = "test-key"
os.environ["EMBEDDING_BACKEND"] = "hash"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pymupdf  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

INVOICE_TEXT = """Acme Supplies Ltd
INVOICE
Invoice No: INV-1001
Invoice Date: 2024-03-05
Bill To:
Globex Corporation

Description          Qty   Unit Price   Total
Widget A              2        10.00    20.00
Widget B              3        15.00    45.00

Subtotal: 65.00
Tax (10%): 6.50
Total: 71.50
All amounts in USD
"""


def make_pdf(path, pages: list[str]):
    doc = pymupdf.open()
    for t in pages:
        p = doc.new_page()
        p.insert_text((50, 60), t, fontsize=10, fontname="cour")
    doc.save(path)
    doc.close()


def make_png(path, text=INVOICE_TEXT, size=(1240, 1000)):
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    font = None
    for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
               "C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/cour.ttf"):
        try:
            font = ImageFont.truetype(fp, 24)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default(size=24)
    d.multiline_text((40, 40), text, fill="black", font=font, spacing=6)
    img.save(path)


@pytest.fixture(scope="session")
def tmpdir_s():
    return tempfile.mkdtemp()


@pytest.fixture(scope="session")
def client():
    from app.main import app
    with TestClient(app, headers={"X-API-Key": "test-key"}) as c:
        yield c


@pytest.fixture()
def db():
    from app.db import SessionLocal, init_db
    init_db()
    with SessionLocal() as s:
        yield s