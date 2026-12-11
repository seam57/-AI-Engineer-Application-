"""Generate a labeled SYNTHETIC invoice dataset (digital PDF, scanned PDF, PNG/JPG/TIFF, XLSX, CSV).
Ground truth is exactly what is printed on each document (so missing fields are labeled null).

    python eval/generate_dataset.py --n 60 --out eval/data --seed 42
"""
import argparse
import json
import os
import random

import pandas as pd
import pymupdf
from PIL import Image, ImageFilter

SUPPLIERS = ["Acme Supplies Ltd", "Northwind Traders", "Blue Harbor Logistics", "Delta Office Mart",
             "Sunrise Electronics", "Pioneer Printing Co", "Greenfield Foods Ltd", "Kestrel Engineering"]
CUSTOMERS = ["Globex Corporation", "Initech LLC", "Umbrella Trading", "Wayne Enterprises", "Stark Industries",
             "Hooli Inc", "Wonka Confectionery", "Cyberdyne Systems"]
ITEMS = ["Widget A", "Widget B", "Printer Paper", "Toner Cartridge", "USB Cable", "Consulting Hour",
         "Shipping Crate", "Safety Gloves", "LED Panel", "Maintenance Plan"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
FORMATS = (["pdf_digital"] * 24 + ["pdf_scanned"] * 10 + ["png"] * 6 + ["jpg"] * 6 + ["tiff"] * 3 + ["xlsx"] * 7 + ["csv"] * 4)


def make_truth(rng, idx):
    n_items = rng.randint(1, 5)
    items = []
    for _ in range(n_items):
        q, p = rng.randint(1, 9), round(rng.uniform(2, 250), 2)
        items.append({"description": rng.choice(ITEMS) + f" {rng.choice('ABCDEFG')}{rng.randint(1, 99)}",
                      "quantity": float(q), "unit_price": p, "line_total": round(q * p, 2)})
    sub = round(sum(i["line_total"] for i in items), 2)
    rate = rng.choice([0, 0.05, 0.1, 0.15])
    tax = round(sub * rate, 2)
    d = {"invoice_number": f"INV-{2024}-{idx:04d}", "invoice_date": f"2024-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
         "supplier_name": rng.choice(SUPPLIERS), "customer_name": rng.choice(CUSTOMERS), "subtotal": sub, "tax": tax,
         "total": round(sub + tax, 2), "currency": rng.choice(["USD", "EUR", "GBP"]), "line_items": items, "_rate": rate}
    flags = []
    if rng.random() < 0.15:  # arithmetic error printed on the document
        d["total"] = round(d["total"] + rng.choice([5.0, 12.5, -7.0]), 2)
        flags.append("TOTAL_MISMATCH")
    if rng.random() < 0.10:  # field absent from the document
        d["customer_name"] = None
    return d, flags


def money(v, cur, style):
    s = f"{v:,.2f}"
    return {"USD": "$", "EUR": "€", "GBP": "£"}[cur] + s if style == "symbol" else s


def render_text(t, tpl):
    sym = tpl == "B"
    st = "symbol" if sym else "plain"
    cur = t["currency"]
    L = [t["supplier_name"], "INVOICE" if tpl == "A" else "TAX INVOICE"]
    if tpl == "A":
        L += [f"Invoice No: {t['invoice_number']}", f"Invoice Date: {t['invoice_date']}"]
        if t["customer_name"]:
            L += ["Bill To:", t["customer_name"]]
    else:
        y, m, d = t["invoice_date"].split("-")
        L += [f"Invoice #: {t['invoice_number']}", f"Date: {MONTHS[int(m) - 1]} {int(d)}, {y}"]
        if t["customer_name"]:
            L += [f"Customer: {t['customer_name']}"]
    L += ["", f"{'Description':<24}{'Qty':>4}{'Unit Price':>14}{'Total':>14}"]
    for i in t["line_items"]:
        L.append(f"{i['description']:<24}{int(i['quantity']):>4}{money(i['unit_price'], cur, st):>14}{money(i['line_total'], cur, st):>14}")
    L += ["", f"Subtotal: {money(t['subtotal'], cur, st)}", f"Tax ({int(t['_rate'] * 100)}%): {money(t['tax'], cur, st)}",
          f"{'Grand Total' if tpl == 'B' else 'Total'}: {money(t['total'], cur, st)}"]
    if not sym:
        L.append(f"All amounts in {cur}")
    return "\n".join(L)


def write_pdf(path, texts):
    doc = pymupdf.open()
    for t in texts:
        doc.new_page().insert_text((50, 60), t, fontsize=10, fontname="cour")
    doc.save(path)
    doc.close()


def degrade(img, rng, severity):
    img = img.rotate(rng.uniform(-1.2, 1.2) * severity, expand=True, fillcolor="white", resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(0.4 + 0.4 * severity))
    px = img.load()
    w, h = img.size
    for _ in range(int(w * h * 0.002 * severity)):
        x, y, v = rng.randrange(w), rng.randrange(h), rng.randint(0, 255)
        px[x, y] = (v, v, v)
    return img


def render_image(text, rng, severity=1.0):
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 60), text, fontsize=10, fontname="cour")
    pix = doc[0].get_pixmap(dpi=150)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    doc.close()
    return degrade(img, rng, severity)


def write_sheet(path, truths, fmt):
    cols = ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Currency", "Description", "Qty", "Unit Price",
            "Line Total", "Subtotal", "Tax", "Total"]
    rows = []
    for t in truths:
        for k, it in enumerate(t["line_items"]):
            first = k == 0
            rows.append([t["invoice_number"], t["invoice_date"], t["supplier_name"], t["customer_name"], t["currency"],
                         it["description"], it["quantity"], it["unit_price"], it["line_total"],
                         t["subtotal"] if first else None, t["tax"] if first else None, t["total"] if first else None])
    df = pd.DataFrame(rows, columns=cols)
    if fmt == "csv":
        df.to_csv(path, index=False)
    else:
        with pd.ExcelWriter(path) as w:
            df.to_excel(w, sheet_name="Invoices", index=False)
            pd.DataFrame([["Exported by ERP"]]).to_excel(w, sheet_name="Info", index=False, header=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--out", default="eval/data")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    os.makedirs(a.out, exist_ok=True)
    labels, counter = [], 1
    fmts = [FORMATS[i % len(FORMATS)] for i in range(a.n)]
    rng.shuffle(fmts)
    for fmt in fmts:
        k = 3 if (fmt == "pdf_digital" and rng.random() < 0.15) else 1  # some multi-invoice PDFs
        if fmt in ("xlsx", "csv"):
            k = rng.choice([1, 3])
        truths, flags = [], []
        for _ in range(k):
            t, f = make_truth(rng, counter)
            counter += 1
            truths.append(t)
            flags.append(f)
        tpl = rng.choice("AB")
        name = f"doc_{counter:04d}_{fmt}"
        texts = [render_text(t, tpl) for t in truths]
        if fmt == "pdf_digital":
            fn = name + ".pdf"
            write_pdf(os.path.join(a.out, fn), texts)
        elif fmt == "pdf_scanned":
            fn = name + ".pdf"
            doc = pymupdf.open()
            img = render_image(texts[0], rng, severity=rng.choice([1.0, 2.0]))
            tmp = os.path.join(a.out, "_tmp.png")
            img.save(tmp)
            page = doc.new_page()
            page.insert_image(page.rect, filename=tmp)
            doc.save(os.path.join(a.out, fn))
            os.remove(tmp)
        elif fmt in ("png", "jpg", "tiff"):
            fn = f"{name}.{fmt}"
            img = render_image(texts[0], rng, severity=rng.choice([1.0, 1.5, 2.5]))
            img.save(os.path.join(a.out, fn), quality=60 if fmt == "jpg" else None)
        else:
            fn = f"{name}.{fmt}"
            write_sheet(os.path.join(a.out, fn), truths, fmt)
        clean = [{k2: v for k2, v in t.items() if not k2.startswith("_")} for t in truths]
        labels.append({"file": fn, "format": fmt, "expect": "success", "invoices": clean,
                       "expected_flags": sorted({x for f in flags for x in f})})
    # failure scenarios (should FAIL gracefully, never crash)
    with open(os.path.join(a.out, "corrupt_garbage.pdf"), "wb") as f:
        f.write(b"this is not a pdf")
    with open(os.path.join(a.out, "corrupt_truncated.pdf"), "wb") as f:
        f.write(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog")
    with open(os.path.join(a.out, "corrupt_image.png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + os.urandom(200))
    open(os.path.join(a.out, "empty.csv"), "w").close()
    for fn in ("corrupt_garbage.pdf", "corrupt_truncated.pdf", "corrupt_image.png", "empty.csv"):
        labels.append({"file": fn, "format": "corrupt", "expect": "failure", "invoices": [], "expected_flags": []})
    json.dump(labels, open(os.path.join(a.out, "labels.json"), "w"), indent=1)
    print(f"wrote {len(labels)} files to {a.out}")


if __name__ == "__main__":
    main()
