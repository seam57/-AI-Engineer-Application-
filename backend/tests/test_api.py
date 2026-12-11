import io
import time

from .conftest import INVOICE_TEXT, make_pdf

H = {"X-API-Key": "test-key"}


def upload(client, name, data, ctype="application/octet-stream"):
    return client.post("/api/documents", files=[("files", (name, io.BytesIO(data), ctype))])


def pdf_bytes(tmp_path, text, name="t.pdf"):
    p = tmp_path / name
    make_pdf(str(p), [text])
    return p.read_bytes()


def wait_done(client, doc_id, timeout=20):
    t = time.time()
    while time.time() - t < timeout:
        s = client.get(f"/api/documents/{doc_id}/status").json()
        if s["status"] not in ("queued", "processing"):
            return s
        time.sleep(0.2)
    raise AssertionError("timeout")


def test_auth_required(client):
    r = client.get("/api/documents", headers={"X-API-Key": "wrong"})
    assert r.status_code == 401
    assert client.get("/health").json() == {"status": "ok"}


def test_upload_process_results_search_correct(client, tmp_path):
    r = upload(client, "inv.pdf", pdf_bytes(tmp_path, INVOICE_TEXT))
    assert r.status_code == 202
    res = r.json()["results"][0]
    assert res["accepted"] and res["status"] == "queued"
    doc_id = res["document_id"]
    assert wait_done(client, doc_id)["status"] == "done"

    d = client.get(f"/api/documents/{doc_id}").json()
    inv = d["invoices"][0]
    assert inv["invoice_number"] == "INV-1001" and inv["total"] == 71.5 and not inv["needs_review"]
    assert [e["stage"] for e in d["events"]][0] == "upload" and d["events"][-1]["stage"] == "complete"
    assert "INV-1001" in client.get(f"/api/documents/{doc_id}/text").json()["text"]

    # keyword + semantic search
    kw = client.get("/api/search", params={"q": "Globex", "mode": "keyword"}).json()
    assert any(x["document"]["id"] == doc_id for x in kw["results"])
    sem = client.get("/api/search", params={"q": "Acme Supplies invoice", "mode": "semantic"}).json()
    assert any(x["document"]["id"] == doc_id for x in sem["results"])
    lst = client.get("/api/documents", params={"supplier": "acme", "min_total": 70, "max_total": 72}).json()
    assert any(x["id"] == doc_id for x in lst["items"])

    # manual correction triggers revalidation
    p = client.patch(f"/api/invoices/{inv['id']}", json={"total": 80.0})
    assert p.status_code == 200
    body = p.json()
    assert body["corrected"] and body["needs_review"]
    assert any(i["code"] == "TOTAL_MISMATCH" for i in body["issues"])
    assert client.get(f"/api/documents/{doc_id}").json()["status"] == "needs_review"
    p = client.patch(f"/api/invoices/{inv['id']}", json={"total": 71.5})
    assert not p.json()["needs_review"]
    assert client.get(f"/api/documents/{doc_id}").json()["status"] == "done"
    assert client.patch(f"/api/invoices/{inv['id']}", json={"invoice_date": "garbage"}).status_code == 422


def test_duplicate_invoice_and_cross_mismatch(client, tmp_path):
    a = INVOICE_TEXT.replace("INV-1001", "INV-2001")
    ida = upload(client, "a.pdf", pdf_bytes(tmp_path, a, "a.pdf")).json()["results"][0]["document_id"]
    wait_done(client, ida)
    b = a + "\n"  # different bytes, same invoice
    idb = upload(client, "b.pdf", pdf_bytes(tmp_path, b, "b.pdf")).json()["results"][0]["document_id"]
    wait_done(client, idb)
    inv_b = client.get(f"/api/documents/{idb}").json()["invoices"][0]
    assert inv_b["needs_review"] and any(i["code"] == "DUPLICATE_INVOICE" for i in inv_b["issues"])
    c = a.replace("Total: 71.50", "Total: 99.00")
    idc = upload(client, "c.pdf", pdf_bytes(tmp_path, c, "c.pdf")).json()["results"][0]["document_id"]
    wait_done(client, idc)
    inv_c = client.get(f"/api/documents/{idc}").json()["invoices"][0]
    assert any(i["code"] == "CROSS_SOURCE_MISMATCH" for i in inv_c["issues"])


def test_identical_file_is_deduplicated(client, tmp_path):
    data = pdf_bytes(tmp_path, INVOICE_TEXT.replace("INV-1001", "INV-3001"), "d.pdf")
    first = upload(client, "d.pdf", data).json()["results"][0]
    wait_done(client, first["document_id"])
    second = upload(client, "d2.pdf", data).json()["results"][0]
    assert second["duplicate_file"] and second["document_id"] == first["document_id"]


def test_rejections_and_failures(client):
    r = upload(client, "evil.exe", b"MZ....").json()["results"][0]
    assert not r["accepted"] and "Unsupported" in r["error"]
    r = upload(client, "../../etc/passwd.pdf", b"not a pdf at all").json()["results"][0]
    assert r["status"] == "failed" and not r["accepted"]
    r = upload(client, "empty.csv", b"").json()["results"][0]
    assert r["status"] == "failed"
    # right magic bytes but corrupted body -> fails in worker with a readable error
    r = upload(client, "trunc.pdf", b"%PDF-1.4\n1 0 obj\n<< /Broken").json()["results"][0]
    st = wait_done(client, r["document_id"])
    assert st["status"] == "failed" and st["error"]


def test_reprocess_failed_job(client, tmp_path):
    r = upload(client, "late.pdf", b"%PDF-1.4\ntruncated").json()["results"][0]
    wait_done(client, r["document_id"])
    doc = client.get(f"/api/documents/{r['document_id']}").json()
    assert doc["status"] == "failed"
    # repair the stored file, then reprocess
    from app.db import SessionLocal
    from app.models import Document
    with SessionLocal() as s:
        path = s.get(Document, doc["id"]).stored_path
    open(path, "wb").write(pdf_bytes(tmp_path, INVOICE_TEXT.replace("INV-1001", "INV-4001"), "fix.pdf"))
    assert client.post(f"/api/documents/{doc['id']}/reprocess").status_code == 202
    assert wait_done(client, doc["id"])["status"] == "done"
    d = client.get(f"/api/documents/{doc['id']}").json()
    assert d["attempts"] == 2 and d["invoices"][0]["invoice_number"] == "INV-4001"


def test_non_invoice_flagged_not_invented(client, tmp_path):
    r = upload(client, "memo.pdf", pdf_bytes(tmp_path, "Meeting notes for the team.\nWe discussed lunch plans and the weekend.")).json()["results"][0]
    st = wait_done(client, r["document_id"])
    d = client.get(f"/api/documents/{r['document_id']}").json()
    assert st["status"] == "needs_review" and d["invoice_count"] == 0 and "No invoice" in d["note"]


def test_spreadsheet_upload_and_stats(client, tmp_path):
    csv = b"Invoice Number,Invoice Date,Supplier,Customer,Currency,Description,Qty,Unit Price,Line Total,Subtotal,Tax,Total\nC-7,2024-02-01,Acme,Globex,USD,Thing,2,5,10,10,1,11\n"
    r = upload(client, "s.csv", csv, "text/csv").json()["results"][0]
    assert wait_done(client, r["document_id"])["status"] == "done"
    inv = client.get(f"/api/documents/{r['document_id']}").json()["invoices"][0]
    assert inv["extraction_method"] == "spreadsheet" and inv["total"] == 11.0
    s = client.get("/api/stats").json()
    assert s["total"] >= 1 and 0 <= s["success_rate"] <= 1 and s["failure_rate"] is not None
