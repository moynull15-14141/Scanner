#!/usr/bin/env python3
"""SCANER-PH-02.03 local Tesseract OCR feasibility spike.

Generates clearly marked synthetic English/Bangla/mixed text fixtures and
evaluates workspace-local Tesseract (eng, ben, ben+eng) with CER/WER, exact
field accuracy, timing, child-process peak RSS, word boxes and confidence.
Synthetic data only; no external API.
"""
import csv
import hashlib
import json
import os
import statistics
import subprocess
import time
import unicodedata
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FIX_DIR = ROOT / "fixtures" / "ocr-synthetic"
GT_DIR = ROOT / "fixtures" / "ground-truth"
RES_DIR = ROOT / "results" / "ocr"
OUT_DIR = RES_DIR / "outputs"
PREVIEW_DIR = RES_DIR / "previews"
TESS_ROOT = ROOT / "tools" / "tesseract-root"
TESS_BIN = TESS_ROOT / "usr" / "bin" / "tesseract"
TESSDATA = TESS_ROOT / "usr" / "share" / "tesseract-ocr" / "5" / "tessdata"
for d in (FIX_DIR, GT_DIR, RES_DIR, OUT_DIR, PREVIEW_DIR):
    d.mkdir(parents=True, exist_ok=True)

W, H = 1240, 1754  # A4 at ~150 dpi rendering, declared 300 dpi to Tesseract
EN_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
EN_FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BN_FONT = "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf"
BN_FONT_B = "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def has_bengali(s):
    return any("\u0980" <= ch <= "\u09ff" for ch in s)


def get_font(line, size, bold=False):
    if has_bengali(line):
        return ImageFont.truetype(BN_FONT_B if bold else BN_FONT, size,
                                  layout_engine=ImageFont.Layout.RAQM)
    return ImageFont.truetype(EN_FONT_B if bold else EN_FONT, size)


def draw_line(dr, x, y, line, size, bold=False, fill=(15, 15, 15)):
    """Draw a line with per-script fonts.

    Noto Sans Bengali has no Latin glyphs (they render as boxes), so Latin
    letter runs use DejaVu Sans while Bengali/digit/punctuation runs use
    Noto Sans Bengali with RAQM shaping for correct conjuncts.
    """
    line_has_bn = has_bengali(line)
    runs = []
    for ch in line:
        is_latin = ch.isascii() and ch.isalpha()
        use_bn = line_has_bn and not is_latin
        if runs and runs[-1][0] == use_bn:
            runs[-1][1] += ch
        else:
            runs.append([use_bn, ch])
    cx = x
    for use_bn, seg in runs:
        f = (ImageFont.truetype(BN_FONT_B if bold else BN_FONT, size,
                                layout_engine=ImageFont.Layout.RAQM)
             if use_bn else ImageFont.truetype(EN_FONT_B if bold else EN_FONT, size))
        dr.text((cx, y + size), seg, font=f, fill=fill, anchor="ls",
                language="bn" if use_bn else None)
        cx += dr.textlength(seg, font=f, language="bn" if use_bn else None)
    return cx


ENG_LINES = [
    "Application Form",
    "Name: Arif Chowdhury",
    "Date: 12 January 2027",
    "Reference: SCN-2027-00142",
    "Amount: 12,500 BDT",
    "Phone: 01000-000000",
    "Address: House 12, Road 5, Dhaka",
    "Service: Document Processing",
    "Status: Pending Review",
]
ENG_FIELDS = ["Arif Chowdhury", "12 January 2027", "SCN-2027-00142",
              "12,500 BDT", "01000-000000", "Pending Review"]

BN_LINES = [
    "আবেদন ফরম",
    "নাম: আরিফ চৌধুরী",
    "তারিখ: ১২ জানুয়ারি ২০২৭",
    "রেফারেন্স: SCN-2027-00142",
    "পরিমাণ: ১২,৫০০ টাকা",
    "ফোন: ০১০০০-০০০০০০",
    "ঠিকানা: বাড়ি ১২, সড়ক ৫, ঢাকা",
    "সেবা: নথি প্রক্রিয়াকরণ",
    "অবস্থা: পর্যালোচনা বাকি",
]
BN_FIELDS = ["আরিফ চৌধুরী", "১২ জানুয়ারি ২০২৭", "SCN-2027-00142",
             "১২,৫০০ টাকা", "০১০০০-০০০০০০", "পর্যালোচনা বাকি"]

MIX_LINES = [
    "Application / আবেদন",
    "Name / নাম: Arif Chowdhury",
    "নাম (Bangla): আরিফ চৌধুরী",
    "Date / তারিখ: 12 January 2027",
    "Reference: SCN-2027-00142",
    "Amount / পরিমাণ: 12,500 BDT",
    "ঠিকানা: House 12, Road 5, Dhaka",
    "Status / অবস্থা: Pending / বাকি",
]
MIX_FIELDS = ["Arif Chowdhury", "আরিফ চৌধুরী", "12 January 2027",
              "SCN-2027-00142", "12,500 BDT", "Pending"]

BN_CONJUNCT_LINES = [
    "শিক্ষা ও স্বাস্থ্য",
    "শিক্ষার্থীরা প্রতিদিন বিদ্যালয়ে যায়।",
    "জ্ঞান ও প্রযুক্তি বিশ্ববিদ্যালয়ের শক্তি।",
    "ক্ষমতা নয়, সচেতনতাই প্রধান।",
    "স্ত্রী ও স্বামী একসঙ্গে আবেদন করেছেন।",
    "প্রক্রিয়াকরণ সম্পন্ন হলে জানানো হবে।",
    "রেফারেন্স: SCN-2027-00210",
    "তারিখ: ২৫ ডিসেম্বর ২০২৭",
]
BN_CONJUNCT_FIELDS = ["শিক্ষার্থীরা", "বিশ্ববিদ্যালয়ের", "সচেতনতাই",
                      "SCN-2027-00210", "২৫ ডিসেম্বর ২০২৭"]

ENG_PARA_LINES = [
    "Service Notice",
    "The office will remain open",
    "from Sunday to Thursday.",
    "Applicants must bring the",
    "original receipt and one copy",
    "of the application form.",
    "Reference: SCN-2027-00317",
    "Date: 3 February 2027",
    "Counter: 4",
]
ENG_PARA_FIELDS = ["Sunday to Thursday", "original receipt",
                   "SCN-2027-00317", "3 February 2027"]

MIX_TABLE_LINES = [
    "Field / ক্ষেত্র    Value / মান",
    "Name / নাম        Arif Chowdhury",
    "City / শহর        Dhaka / ঢাকা",
    "Amount / পরিমাণ   12,500 BDT",
    "Date / তারিখ      12 January 2027",
    "Ref / রেফারেন্স    SCN-2027-00142",
]
MIX_TABLE_FIELDS = ["Arif Chowdhury", "Dhaka", "ঢাকা", "12,500 BDT",
                    "12 January 2027", "SCN-2027-00142"]


def render(lines, title_size=58, body_size=44):
    img = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([28, 28, W - 29, H - 29], outline=(40, 40, 40), width=4)
    dr.text((W // 2, 105), "SYNTHETIC TEST DOCUMENT", font=get_font("SYNTHETIC", 44, True),
            fill=(160, 30, 30), anchor="mm")
    y = 230
    for i, line in enumerate(lines):
        size = title_size if i == 0 else body_size
        draw_line(dr, 110, y, line, size, bold=(i == 0))
        y += 96 if i == 0 else 88
    dr.text((W // 2, H - 110), "Fictitious synthetic content - not a real document",
            font=get_font("Fictitious", 30), fill=(90, 90, 90), anchor="mm")
    return img


def degrade(img, kind, seed=7):
    rng = np.random.default_rng(seed)
    arr = np.array(img)
    if kind == "clean":
        return img
    if kind == "blur_noise":
        arr = cv2.GaussianBlur(arr, (5, 5), 0)
        noise = rng.normal(0, 14, arr.shape[:2])[..., None]
        arr = np.clip(arr.astype(float) + noise, 0, 255).astype(np.uint8)
    elif kind == "low_contrast":
        arr = np.clip(arr.astype(float) * 0.45 + 140, 0, 255).astype(np.uint8)
        arr = cv2.GaussianBlur(arr, (3, 3), 0)
    elif kind == "low_res":
        small = cv2.resize(arr, (W // 3, H // 3), interpolation=cv2.INTER_AREA)
        arr = cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR)
    elif kind == "rotated_shadow":
        grad = np.linspace(1.0, 0.72, W)[None, :, None]
        arr = np.clip(arr.astype(float) * grad, 0, 255).astype(np.uint8)
        m = cv2.getRotationMatrix2D((W / 2, H / 2), 2.0, 1.0)
        arr = cv2.warpAffine(arr, m, (W, H), borderValue=(255, 255, 255))
    elif kind == "jpeg_blur":
        ok, enc = cv2.imencode(".jpg", cv2.cvtColor(arr, cv2.COLOR_RGB2BGR),
                               [cv2.IMWRITE_JPEG_QUALITY, 38])
        arr = cv2.cvtColor(cv2.imdecode(enc, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        arr = cv2.GaussianBlur(arr, (3, 3), 0)
    else:
        raise ValueError(kind)
    return Image.fromarray(arr)


FIXTURES = [
    ("01_eng_clean", "english", "clean", ENG_LINES, ENG_FIELDS),
    ("02_eng_degraded_blur_noise", "english", "blur_noise", ENG_LINES, ENG_FIELDS),
    ("03_ben_clean", "bangla", "clean", BN_LINES, BN_FIELDS),
    ("04_ben_degraded_blur_noise", "bangla", "blur_noise", BN_LINES, BN_FIELDS),
    ("05_mixed_clean", "mixed", "clean", MIX_LINES, MIX_FIELDS),
    ("06_mixed_degraded_jpeg_blur", "mixed", "jpeg_blur", MIX_LINES, MIX_FIELDS),
    ("07_eng_clean_paragraph", "english", "clean", ENG_PARA_LINES, ENG_PARA_FIELDS),
    ("08_ben_clean_conjuncts", "bangla", "clean", BN_CONJUNCT_LINES, BN_CONJUNCT_FIELDS),
    ("09_mixed_clean_table", "mixed", "clean", MIX_TABLE_LINES, MIX_TABLE_FIELDS),
    ("10_eng_degraded_rotated_shadow", "english", "rotated_shadow", ENG_LINES, ENG_FIELDS),
    ("11_ben_degraded_low_res", "bangla", "low_res", BN_LINES, BN_FIELDS),
    ("12_mixed_degraded_low_contrast", "mixed", "low_contrast", MIX_LINES, MIX_FIELDS),
]
PRIMARY = {"english": "eng", "bangla": "ben", "mixed": "ben+eng"}
CONFIGS = ["eng", "ben", "ben+eng"]


def generate():
    specs = []
    for fid, lang, kind, lines, fields in FIXTURES:
        img = degrade(render(lines), kind, seed=hash(fid) % 10000)
        path = FIX_DIR / f"{fid}.png"
        img.save(path, dpi=(300, 300))
        gt_text = "SYNTHETIC TEST DOCUMENT\n" + "\n".join(lines) + \
            "\nFictitious synthetic content - not a real document"
        specs.append({"id": fid, "language": lang, "variant": kind,
                      "file": f"fixtures/ocr-synthetic/{fid}.png",
                      "ground_truth_text": gt_text, "fields": fields,
                      "primary_config": PRIMARY[lang], "sha256": sha256(path)})
    (GT_DIR / "ocr_ground_truth.json").write_text(
        json.dumps({"fixtures": specs}, indent=2, ensure_ascii=False), encoding="utf-8")
    return specs


def normalize(s):
    return " ".join(unicodedata.normalize("NFC", s).split())


def levenshtein(a, b):
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def run_tesseract(image_path, lang):
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(TESS_ROOT / "usr" / "lib" / "x86_64-linux-gnu")
    env["TESSDATA_PREFIX"] = str(TESSDATA)
    env["OMP_THREAD_LIMIT"] = "2"  # lightweight CPU use
    tmp_out = ROOT / "tmp" / f"ocr_{os.getpid()}.tsv"
    t0 = time.perf_counter()
    with open(tmp_out, "wb") as fh:
        proc = subprocess.Popen(
            [str(TESS_BIN), str(image_path), "stdout", "-l", lang,
             "--psm", "6", "--dpi", "300", "tsv"],
            stdout=fh, stderr=subprocess.PIPE, env=env)
        _, status, rusage = os.wait4(proc.pid, 0)
        stderr = proc.stderr.read().decode("utf-8", "replace")
    elapsed = time.perf_counter() - t0
    tsv = tmp_out.read_text(encoding="utf-8", errors="replace")
    return {"tsv": tsv, "seconds": elapsed,
            "peak_rss_mb": round(rusage.ru_maxrss / 1024, 1),
            "exit_status": os.waitstatus_to_exitcode(status),
            "stderr": stderr.strip()[:300]}


def parse_tsv(tsv):
    words, lines = [], {}
    rows = list(csv.DictReader(tsv.splitlines(), delimiter="\t",
                                quoting=csv.QUOTE_NONE))
    for r in rows:
        try:
            conf = float(r.get("conf") or -1)
        except ValueError:
            conf = -1
        text = (r.get("text") or "").strip()
        if conf < 0 or not text:
            continue
        word = {"text": text, "conf": round(conf, 1),
                "left": int(r["left"]), "top": int(r["top"]),
                "width": int(r["width"]), "height": int(r["height"])}
        words.append(word)
        key = (r.get("block_num"), r.get("par_num"), r.get("line_num"))
        lines.setdefault(key, []).append(text)
    text = "\n".join(" ".join(v) for v in lines.values())
    return text, words


def evaluate(spec, config):
    run = run_tesseract(ROOT / spec["file"], config)
    text, words = parse_tsv(run["tsv"])
    gt = normalize(spec["ground_truth_text"])
    hyp = normalize(text)
    cer = levenshtein(gt, hyp) / max(len(gt), 1)
    wer = levenshtein(gt.split(), hyp.split()) / max(len(gt.split()), 1)
    found = [f for f in spec["fields"] if normalize(f) in hyp]
    missing = [f for f in spec["fields"] if normalize(f) not in hyp]
    confs = [w["conf"] for w in words]
    out_txt = OUT_DIR / f"{spec['id']}__{config.replace('+', '_')}.txt"
    out_txt.write_text(text + "\n", encoding="utf-8")
    return {
        "config": config, "cer": round(cer, 4), "wer": round(wer, 4),
        "field_exact_found": len(found), "field_total": len(spec["fields"]),
        "field_exact_accuracy": round(len(found) / max(len(spec["fields"]), 1), 4),
        "missing_fields": missing,
        "seconds": round(run["seconds"], 3), "peak_rss_mb": run["peak_rss_mb"],
        "exit_status": run["exit_status"], "stderr": run["stderr"],
        "word_count": len(words),
        "mean_confidence": round(statistics.mean(confs), 1) if confs else None,
        "median_confidence": round(statistics.median(confs), 1) if confs else None,
        "low_confidence_words_pct": (round(100 * sum(c < 60 for c in confs) / len(confs), 1)
                                     if confs else None),
        "output_text_file": f"results/ocr/outputs/{out_txt.name}",
        "ocr_text": text, "words": words,
    }


def contact_sheet(specs, results):
    by_id = {r["id"]: r for r in specs}
    res_by_id = {r["id"]: r for r in results}
    rows = ["01_eng_clean", "03_ben_clean", "06_mixed_degraded_jpeg_blur"]
    thumb_w, panel_w, label_h = 360, 520, 40
    cells = []
    for fid in rows:
        spec, res = by_id[fid], res_by_id[fid]
        rec = "eng" if spec["language"] == "english" else "ben+eng"
        prim = next(c for c in res["configs"] if c["config"] == rec)
        im = Image.open(ROOT / spec["file"]).convert("RGB")
        th = im.resize((thumb_w, int(im.height * thumb_w / im.width)))
        panel = Image.new("RGB", (panel_w, th.height), (250, 250, 248))
        dr = ImageDraw.Draw(panel)
        dr.text((14, 10), f"{fid}  [{rec}]  CER={prim['cer']} "
                f"WER={prim['wer']} fields={prim['field_exact_found']}/{prim['field_total']}",
                font=get_font("x", 21, True), fill=(0, 0, 0))
        y = 58
        for line in prim["ocr_text"].splitlines()[:22]:
            draw_line(dr, 14, y, line[:52], 24, fill=(20, 20, 20))
            y += 34
        row = Image.new("RGB", (thumb_w + panel_w + 12, th.height + label_h), (255, 255, 255))
        ImageDraw.Draw(row).text((8, 8), f"{fid} input (left) / OCR output (right)",
                                 font=get_font("x", 22, True), fill=(0, 0, 0))
        row.paste(th, (0, label_h))
        row.paste(panel, (thumb_w + 12, label_h))
        cells.append(row)
    sheet = Image.new("RGB", (cells[0].width, sum(c.height for c in cells) + 8),
                      (255, 255, 255))
    y = 0
    for c in cells:
        sheet.paste(c, (0, y))
        y += c.height + 4
    path = PREVIEW_DIR / "contact-sheet.png"
    sheet.save(path)
    return path


def main():
    specs = generate()
    results = []
    for spec in specs:  # sequential, lightweight
        configs = [evaluate(spec, cfg) for cfg in CONFIGS]
        results.append({**{k: spec[k] for k in
                           ("id", "language", "variant", "file", "primary_config")},
                        "configs": configs,
                        "sha256_before": spec["sha256"],
                        "sha256_after": sha256(ROOT / spec["file"]),
                        "source_unchanged": sha256(ROOT / spec["file"]) == spec["sha256"]})
        prim = next(c for c in configs if c["config"] == spec["primary_config"])
        print(spec["id"], spec["primary_config"], "CER", prim["cer"], "WER", prim["wer"],
              "fields", f"{prim['field_exact_found']}/{prim['field_total']}",
              f"{prim['seconds']}s", f"RSS {prim['peak_rss_mb']}MB",
              "conf", prim["mean_confidence"], "missing", prim["missing_fields"])

    def agg(rows):
        prims = [next(c for c in r["configs"] if c["config"] == r["primary_config"])
                 for r in rows]
        if not prims:
            return None
        return {"fixtures": len(prims),
                "mean_cer": round(statistics.mean(p["cer"] for p in prims), 4),
                "mean_wer": round(statistics.mean(p["wer"] for p in prims), 4),
                "field_exact_accuracy": round(
                    sum(p["field_exact_found"] for p in prims) /
                    max(sum(p["field_total"] for p in prims), 1), 4),
                "mean_seconds": round(statistics.mean(p["seconds"] for p in prims), 3),
                "max_peak_rss_mb": max(p["peak_rss_mb"] for p in prims)}

    summary = {
        "fixtures": len(results),
        "clean_primary": agg([r for r in results if r["variant"] == "clean"]),
        "degraded_primary": agg([r for r in results if r["variant"] != "clean"]),
        "by_language_primary": {lang: agg([r for r in results if r["language"] == lang])
                                for lang in ("english", "bangla", "mixed")},
        "all_sources_unchanged": all(r["source_unchanged"] for r in results),
    }
    sheet = contact_sheet(specs, results)
    summary["contact_sheet"] = f"results/ocr/previews/{sheet.name}"
    payload = {"batch": "SCANER-PH-02.03", "summary": summary, "results": results}
    (RES_DIR / "results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(RES_DIR / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "language", "variant", "config", "primary", "cer", "wer",
                    "fields_found", "fields_total", "seconds", "peak_rss_mb",
                    "mean_confidence", "word_count", "missing_fields"])
        for r in results:
            for c in r["configs"]:
                w.writerow([r["id"], r["language"], r["variant"], c["config"],
                            c["config"] == r["primary_config"], c["cer"], c["wer"],
                            c["field_exact_found"], c["field_total"], c["seconds"],
                            c["peak_rss_mb"], c["mean_confidence"], c["word_count"],
                            "; ".join(c["missing_fields"])])
    lines = ["# SCANER-PH-02.03 — Measured OCR Results (primary config)", "",
             f"- Clean: {summary['clean_primary']}",
             f"- Degraded: {summary['degraded_primary']}",
             f"- All source files unchanged: {summary['all_sources_unchanged']}", "",
             "| Fixture | Lang | Variant | Config | CER | WER | Fields | s | RSS MB | Mean conf |",
             "|---|---|---|---|---:|---:|---|---:|---:|---:|"]
    for r in results:
        c = next(x for x in r["configs"] if x["config"] == r["primary_config"])
        lines.append(f"| {r['id']} | {r['language']} | {r['variant']} | {c['config']} | "
                     f"{c['cer']} | {c['wer']} | {c['field_exact_found']}/{c['field_total']} | "
                     f"{c['seconds']} | {c['peak_rss_mb']} | {c['mean_confidence']} |")
    (RES_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
