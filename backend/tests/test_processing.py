@pytest.mark.skipif(not ocr_available(), reason="tesseract not installed")
def test_ocr_image_and_scanned_pdf(tmp_path, monkeypatch):
    p = tmp_path / "scan.png"
    make_png(str(p))
    ex = extract(str(p), ".png")
    assert ex.method == "ocr" and "INV-1001" in ex.pages[0].text and ex.pages[0].confidence > 0.6
    # image-only PDF -> falls back to OCR
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, filename=str(p))
    pdf = tmp_path / "scan.pdf"
    doc.save(str(pdf))
    # Digit accuracy on rasterised PDFs depends on the Tesseract build and render DPI (some builds misread
    # 0->6 at 200 DPI), so pin a high DPI here to keep the test deterministic. See README "Known limitations".
    from app.config import settings
    monkeypatch.setattr(settings, "ocr_dpi", 300)
    ex = extract(str(pdf), ".pdf")
    assert ex.method == "ocr" and "INV-1001" in ex.pages[0].text