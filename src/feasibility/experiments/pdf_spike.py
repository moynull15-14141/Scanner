#!/usr/bin/env python3
"""SCANER-PH-02.05 PDF processing & forms feasibility spike (synthetic only)."""
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from identity_spike import run_tesseract_cfg
from ocr_spike import ROOT, levenshtein, normalize, parse_tsv, sha256

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FIX = ROOT / "fixtures" / "pdf-synthetic"
RES = ROOT / "results" / "pdf"
OUT = RES / "outputs"
for d in (FIX, RES, OUT):
    d.mkdir(parents=True, exist_ok=True)
MARGIN = 36  # points (0.5 inch)
pdfmetrics.registerFont(TTFont("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("NotoBN", "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf"))

ENG_TEXT = ["SYNTHETIC TEST DOCUMENT", "Name: Arif Chowdhury",
            "Reference: SCN-2027-00142", "Date: 12 January 2027",
            "Amount: 12,500 BDT", "Status: Pending Review"]
BN_TEXT = ["সিনথেটিক পরীক্ষা নথি", "নাম: আরিফ চৌধুরী",
           "রেফারেন্স: SCN-2027-00142", "তারিখ: ১২ জানুয়ারি ২০২৭",
           "পরিমাণ: ১২,৫০০ টাকা", "অবস্থা: পর্যালোচনা বাকি"]
TEST_PASSWORD = "synthetic-test-password"


def image_to_a4_pdf(image_path, out_path, orientation="portrait"):
    page = A4 if orientation == "portrait" else landscape(A4)
    pw, ph = page
    img = Image.open(image_path)
    iw, ih = img.size
    avail_w, avail_h = pw - 2 * MARGIN, ph - 2 * MARGIN
    scale = min(avail_w / iw, avail_h / ih)
    w, h = iw * scale, ih * scale
    x, y = (pw - w) / 2, (ph - h) / 2
    c = canvas.Canvas(str(out_path), pagesize=page)
    src = str(image_path) if str(image_path).lower().endswith((".jpg", ".jpeg")) else ImageReader(img)
    c.drawImage(src, x, y, width=w, height=h)
    c.showPage()
    c.save()
    return {"page_size_pt": [round(pw, 1), round(ph, 1)], "margin_pt": MARGIN,
            "placed_rect_pt": [round(x, 1), round(y, 1), round(w, 1), round(h, 1)],
            "source_aspect": round(iw / ih, 4), "placed_aspect": round(w / h, 4),
            "aspect_preserved": abs(iw / ih - w / h) < 0.001}


def native_text_pdf(lines, out_path, font="DejaVu"):
    c = canvas.Canvas(str(out_path), pagesize=A4)
    y = A4[1] - 90
    for i, line in enumerate(lines):
        size = 20 if i == 0 else 15
        x = 72
        # per-script runs: NotoBN has no Latin glyphs, DejaVu has no Bengali
        runs = []
        for ch in line:
            is_bn = "\u0980" <= ch <= "\u09ff"
            if runs and runs[-1][0] == is_bn:
                runs[-1][1] += ch
            else:
                runs.append([is_bn, ch])
        for is_bn, seg in runs:
            f = "NotoBN" if is_bn else "DejaVu"
            c.setFont(f, size)
            c.drawString(x, y, seg)
            x += pdfmetrics.stringWidth(seg, f, size)
        y -= 42
    c.showPage()
    c.save()


def searchable_pdf(image_path, words, out_path):
    """Image page + invisible OCR text layer positioned by word boxes."""
    img = Image.open(image_path)
    iw, ih = img.size
    pw, ph = A4
    scale = min((pw - 2 * MARGIN) / iw, (ph - 2 * MARGIN) / ih)
    w, h = iw * scale, ih * scale
    x0, y0 = (pw - w) / 2, (ph - h) / 2
    c = canvas.Canvas(str(out_path), pagesize=A4)
    c.drawImage(ImageReader(img), x0, y0, width=w, height=h)
    for word in words:
        font = "NotoBN" if any("\u0980" <= ch <= "\u09ff" for ch in word["text"]) else "DejaVu"
        size = max(word["height"] * scale * 0.9, 6)
        c.setFont(font, size)
        t = c.beginText()
        t.setTextRenderMode(3)  # invisible
        t.setTextOrigin(x0 + word["left"] * scale,
                        y0 + h - (word["top"] + word["height"]) * scale)
        t.textOut(word["text"])
        c.drawText(t)
    c.showPage()
    c.save()


def acroform_pdf(out_path):
    c = canvas.Canvas(str(out_path), pagesize=A4)
    c.setFont("DejaVu", 18)
    c.drawString(72, A4[1] - 90, "SYNTHETIC ACROFORM TEST")
    form = c.acroForm
    c.setFont("DejaVu", 13)
    c.drawString(72, A4[1] - 150, "Full Name:")
    form.textfield(name="full_name", x=190, y=A4[1] - 160, width=300, height=24)
    c.drawString(72, A4[1] - 210, "Date of Birth:")
    form.textfield(name="date_of_birth", x=190, y=A4[1] - 220, width=180, height=24)
    c.drawString(72, A4[1] - 270, "Service:")
    form.choice(value="Document Processing", name="service", x=190, y=A4[1] - 280, width=220, height=24,
                options=["Document Processing", "Travel Support", "Other"])
    c.drawString(72, A4[1] - 330, "Consent:")
    form.checkbox(name="consent", x=190, y=A4[1] - 340, size=18)
    c.showPage()
    c.save()


def extract_text(path, password=None):
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        ok = reader.decrypt(password or "")
        if not ok:
            return {"encrypted": True, "decrypt_ok": False, "pages": None,
                    "text": ""}
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    return {"encrypted": reader.is_encrypted, "decrypt_ok": True,
            "pages": len(reader.pages), "text": text,
            "page_sizes_pt": [[float(p.mediabox.width), float(p.mediabox.height)]
                              for p in reader.pages],
            "rotations": [p.rotation for p in reader.pages]}


def cer(gt, hyp):
    g, h = normalize(gt), normalize(hyp)
    return round(levenshtein(g, h) / max(len(g), 1), 4)


def main():
    tests = []
    sources = {}

    def record(name, ok, detail, seconds):
        tests.append({"test": name, "passed": bool(ok), "detail": detail,
                      "seconds": round(seconds, 3)})
        print(("PASS" if ok else "FAIL"), name, detail)

    eng_img = ROOT / "fixtures/ocr-synthetic/01_eng_clean.png"
    bn_img = ROOT / "fixtures/ocr-synthetic/03_ben_clean.png"
    mix_img = ROOT / "fixtures/ocr-synthetic/05_mixed_clean.png"
    for p in (eng_img, bn_img, mix_img):
        sources[str(p)] = sha256(p)

    # 1 image-to-A4 portrait/landscape, margins, aspect
    t0 = time.perf_counter()
    info_p = image_to_a4_pdf(eng_img, OUT / "image_a4_portrait.pdf", "portrait")
    info_l = image_to_a4_pdf(mix_img, OUT / "image_a4_landscape.pdf", "landscape")
    record("image_to_a4_portrait", info_p["aspect_preserved"], info_p, time.perf_counter() - t0)
    record("image_to_a4_landscape", info_l["aspect_preserved"], info_l, time.perf_counter() - t0)

    # 2 native text PDFs + extraction (English and Bangla)
    native_text_pdf(ENG_TEXT, FIX / "native_english.pdf", "DejaVu")
    native_text_pdf(BN_TEXT, FIX / "native_bangla.pdf", "NotoBN")
    for name, lines in (("native_english", ENG_TEXT), ("native_bangla", BN_TEXT)):
        t0 = time.perf_counter()
        ex = extract_text(FIX / f"{name}.pdf")
        gt = "\n".join(lines)
        cer_nospace = round(levenshtein(normalize(gt).replace(" ", ""),
                                        normalize(ex["text"]).replace(" ", ""))
                            / max(len(normalize(gt).replace(" ", "")), 1), 4)
        record(f"{name}_text_extraction", cer_nospace < 0.02,
               {"cer": cer(gt, ex["text"]), "cer_no_whitespace": cer_nospace,
                "extracted": ex["text"][:160]},
               time.perf_counter() - t0)

    # 3 scanned (image-only) PDF: no native text, then OCR searchable layer
    t0 = time.perf_counter()
    ex = extract_text(OUT / "image_a4_portrait.pdf")
    record("scanned_pdf_has_no_native_text", ex["text"].strip() == "",
           {"extracted_chars": len(ex["text"].strip())}, time.perf_counter() - t0)
    for label, img, lang, gt_lines in (
            ("english", eng_img, "eng", None), ("bangla", bn_img, "ben+eng", None),
            ("mixed", mix_img, "ben+eng", None)):
        t0 = time.perf_counter()
        run = run_tesseract_cfg(img, lang)
        text, words = parse_tsv(run["tsv"])
        out = OUT / f"searchable_{label}.pdf"
        searchable_pdf(img, words, out)
        ex = extract_text(out)
        # compare searchable-layer extraction against OCR text itself
        record(f"searchable_pdf_{label}", len(words) > 0 and cer(text, ex["text"]) < 0.10,
               {"ocr_words": len(words), "layer_vs_ocr_cer": cer(text, ex["text"]),
                "extracted_sample": ex["text"][:140]}, time.perf_counter() - t0)

    # 4 editable extracted text: extract, edit, regenerate, verify
    t0 = time.perf_counter()
    ex = extract_text(FIX / "native_english.pdf")
    edited = ex["text"].replace("Pending Review", "Approved")
    native_text_pdf([ln for ln in edited.splitlines() if ln.strip()],
                    OUT / "edited_text.pdf", "DejaVu")
    ex2 = extract_text(OUT / "edited_text.pdf")
    record("editable_extracted_text", "Approved" in ex2["text"] and
           "Pending Review" not in ex2["text"], {"edited_sample": ex2["text"][:140]},
           time.perf_counter() - t0)

    # 5 merge / split / reorder / rotate / extract pages
    t0 = time.perf_counter()
    writer = PdfWriter()
    for p in (FIX / "native_english.pdf", FIX / "native_bangla.pdf",
              OUT / "image_a4_portrait.pdf"):
        for page in PdfReader(str(p)).pages:
            writer.add_page(page)
    with open(OUT / "merged_3pages.pdf", "wb") as f:
        writer.write(f)
    merged = extract_text(OUT / "merged_3pages.pdf")
    record("merge_3_pdfs", merged["pages"] == 3, {"pages": merged["pages"]},
           time.perf_counter() - t0)

    t0 = time.perf_counter()
    reader = PdfReader(str(OUT / "merged_3pages.pdf"))
    writer = PdfWriter()
    writer.add_page(reader.pages[1])  # split out page 2 only
    with open(OUT / "split_page2.pdf", "wb") as f:
        writer.write(f)
    split = extract_text(OUT / "split_page2.pdf")
    record("split_single_page", split["pages"] == 1 and "আরিফ" in split["text"],
           {"pages": split["pages"]}, time.perf_counter() - t0)

    t0 = time.perf_counter()
    writer = PdfWriter()
    for idx in (2, 0, 1):  # reorder
        writer.add_page(reader.pages[idx])
    writer.pages[0].rotate(90)
    with open(OUT / "reordered_rotated.pdf", "wb") as f:
        writer.write(f)
    rr = extract_text(OUT / "reordered_rotated.pdf")
    record("reorder_and_rotate", rr["pages"] == 3 and rr["rotations"][0] == 90,
           {"rotations": rr["rotations"]}, time.perf_counter() - t0)

    # 6 basic compression: recompress image + content streams
    t0 = time.perf_counter()
    big = Image.open(ROOT / "fixtures/synthetic/06_cluttered.png").convert("RGB")
    big_path = FIX / "large_image.png"
    big.save(big_path)
    image_to_a4_pdf(big_path, OUT / "uncompressed_image.pdf")
    small = big.resize((big.width // 2, big.height // 2))
    small_path = ROOT / "tmp" / "pdf_small.jpg"
    small.save(small_path, quality=72)
    image_to_a4_pdf(small_path, OUT / "compressed_image.pdf")  # JPEG path embedded as DCT
    reader = PdfReader(str(OUT / "compressed_image.pdf"))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    for page in writer.pages:
        page.compress_content_streams()
    with open(OUT / "compressed_final.pdf", "wb") as f:
        writer.write(f)
    sizes = {n: (OUT / n).stat().st_size for n in
             ("uncompressed_image.pdf", "compressed_image.pdf", "compressed_final.pdf")}
    record("basic_compression", sizes["compressed_final.pdf"] < sizes["uncompressed_image.pdf"],
           {"sizes_bytes": sizes,
            "reduction_pct": round(100 * (1 - sizes["compressed_final.pdf"] /
                                          sizes["uncompressed_image.pdf"]), 1)},
           time.perf_counter() - t0)

    # 7 AcroForm discovery and filling
    t0 = time.perf_counter()
    acroform_pdf(FIX / "acroform_synthetic.pdf")
    reader = PdfReader(str(FIX / "acroform_synthetic.pdf"))
    fields = reader.get_fields() or {}
    writer = PdfWriter()
    writer.append(reader)
    values = {"full_name": "Arif Chowdhury", "date_of_birth": "1990-01-15",
              "service": "Document Processing", "consent": "/Yes"}
    writer.update_page_form_field_values(writer.pages[0], values, auto_regenerate=False)
    with open(OUT / "acroform_filled.pdf", "wb") as f:
        writer.write(f)
    filled = PdfReader(str(OUT / "acroform_filled.pdf")).get_fields() or {}
    filled_values = {k: (v.get("/V") if v else None) for k, v in filled.items()}
    record("acroform_discovery_and_filling",
           set(fields) == {"full_name", "date_of_birth", "service", "consent"}
           and filled_values.get("full_name") == "Arif Chowdhury",
           {"discovered_fields": sorted(fields), "filled_values":
            {k: str(v) for k, v in filled_values.items()}}, time.perf_counter() - t0)

    # 8 authorized test password: encrypt, wrong password fails, correct opens
    t0 = time.perf_counter()
    reader = PdfReader(str(FIX / "native_english.pdf"))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password=TEST_PASSWORD, owner_password=TEST_PASSWORD + "-owner")
    with open(OUT / "password_protected.pdf", "wb") as f:
        writer.write(f)
    wrong = extract_text(OUT / "password_protected.pdf", password="wrong-password")
    right = extract_text(OUT / "password_protected.pdf", password=TEST_PASSWORD)
    record("password_protected_pdf",
           wrong["decrypt_ok"] is False and right["decrypt_ok"] and
           "Arif Chowdhury" in right["text"],
           {"wrong_password_decrypt_ok": wrong["decrypt_ok"],
            "authorized_decrypt_ok": right["decrypt_ok"]}, time.perf_counter() - t0)

    unchanged = all(sha256(Path(p)) == h for p, h in sources.items())
    summary = {"tests": len(tests), "passed": sum(t["passed"] for t in tests),
               "source_images_unchanged": unchanged,
               "dependencies": {"pypdf": "5.1.0", "reportlab": "4.2.5",
                                "chardet": "7.8.0 (reportlab transitive)",
                                "poppler_system": "24.02.0 (inspection only)",
                                "tesseract_workspace_local": "5.3.4"}}
    payload = {"batch": "SCANER-PH-02.05", "summary": summary, "tests": tests,
               "limitations": [
                   "XFA forms: pypdf/ReportLab do not render or fill XFA; XFA PDFs need a dedicated engine and are out of scope.",
                   "Signed PDFs: signature validation/preservation not tested; rewriting a signed PDF with pypdf can invalidate signatures.",
                   "Bangla native-text generation with ReportLab TTFont has no complex-text shaping; searchable-layer Bangla relies on OCR word text and extraction fidelity was measured, visual shaping of generated Bangla must be checked before production use.",
                   "Compression tested is image downscale/re-encode plus content-stream compression, not full PDF optimization (font subsetting/object streams).",
                   "Password handling tested only with an authorized synthetic test password; no password recovery or bypass attempted."]}
    (RES / "results.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                                      encoding="utf-8")
    with open(RES / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["test", "passed", "seconds", "detail"])
        for t in tests:
            w.writerow([t["test"], t["passed"], t["seconds"],
                        json.dumps(t["detail"], ensure_ascii=False)])
    lines = ["# SCANER-PH-02.05 — PDF Measured Results", "",
             f"- Passed: {summary['passed']}/{summary['tests']}",
             f"- Source images unchanged: {unchanged}", ""]
    for t in tests:
        lines.append(f"- {'PASS' if t['passed'] else 'FAIL'} {t['test']} "
                     f"({t['seconds']}s): {json.dumps(t['detail'], ensure_ascii=False)}")
    (RES / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
