#!/usr/bin/env python3
"""SCANER-PH-02.02 image-processing feasibility spike.

Generates clearly marked synthetic document fixtures, runs lightweight CPU
document detection / cropping / perspective correction / quality assessment,
and evaluates IoU against recorded ground-truth corners. Synthetic data only.
"""
import csv
import hashlib
import json
import math
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FIX_DIR = ROOT / "fixtures" / "synthetic"
GT_DIR = ROOT / "fixtures" / "ground-truth"
OUT_DIR = ROOT / "results" / "outputs"
PREVIEW_DIR = ROOT / "results" / "previews"
RESULTS_DIR = ROOT / "results"
for d in (FIX_DIR, GT_DIR, OUT_DIR, PREVIEW_DIR, RESULTS_DIR, ROOT / "tmp"):
    d.mkdir(parents=True, exist_ok=True)

CANVAS_W, CANVAS_H = 1000, 1400  # A4-ratio canvas
DOC_W, DOC_H = 700, 990
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
MARKERS = [(220, 30, 30), (30, 170, 60), (30, 80, 220), (230, 150, 0)]  # TL TR BR BL (RGB)


def font(size, bold=True):
    try:
        return ImageFont.truetype(FONT if bold else FONT_REG, size)
    except Exception:
        return ImageFont.load_default()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_document(label, fill=(252, 252, 250), border=(25, 25, 30), text=(30, 30, 35),
                  line=(120, 125, 135)):
    img = Image.new("RGB", (DOC_W, DOC_H), fill)
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, DOC_W - 1, DOC_H - 1], outline=border, width=7)
    # critical-content markers near each corner (inset, must survive cropping)
    pos = [(38, 38), (DOC_W - 78, 38), (DOC_W - 78, DOC_H - 78), (38, DOC_H - 78)]
    for (x, y), c in zip(pos, MARKERS):
        dr.rectangle([x, y, x + 40, y + 40], fill=c)
    dr.text((DOC_W // 2, 120), "SYNTHETIC TEST", font=font(52), fill=text, anchor="mm")
    dr.text((DOC_W // 2, 180), "DOCUMENT", font=font(52), fill=text, anchor="mm")
    dr.text((DOC_W // 2, 240), label, font=font(30, bold=False), fill=text, anchor="mm")
    dr.text((DOC_W // 2, 292), "Fictitious content - not a real document",
            font=font(24, bold=False), fill=text, anchor="mm")
    y = 370
    for i in range(9):
        w = DOC_W - 160 - (i % 3) * 90
        dr.line([(80, y), (80 + w, y)], fill=line, width=7)
        y += 58
    dr.text((DOC_W // 2, DOC_H - 120), "CRITICAL FOOTER LINE", font=font(30),
            fill=text, anchor="mm")
    return np.array(img)[:, :, ::-1].copy()  # to BGR


def composite(bg, doc_bgr, corners):
    src = np.float32([[0, 0], [DOC_W - 1, 0], [DOC_W - 1, DOC_H - 1], [0, DOC_H - 1]])
    dst = np.float32(corners)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(doc_bgr, m, (CANVAS_W, CANVAS_H))
    mask = cv2.warpPerspective(np.full((DOC_H, DOC_W), 255, np.uint8), m,
                               (CANVAS_W, CANVAS_H))
    out = bg.copy()
    out[mask > 0] = warped[mask > 0]
    return out


def rotated_corners(cx, cy, w, h, deg):
    a = math.radians(deg)
    pts = []
    for x, y in [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]:
        pts.append([cx + x * math.cos(a) - y * math.sin(a),
                    cy + x * math.sin(a) + y * math.cos(a)])
    return pts


def solid(color_bgr):
    return np.full((CANVAS_H, CANVAS_W, 3), color_bgr, np.uint8)


def generate_fixtures():
    rng = np.random.default_rng(20261224)
    specs = []

    def add(fid, desc, img, corners, expectation, supported_clean=False):
        path = FIX_DIR / f"{fid}.png"
        cv2.imwrite(str(path), img)
        specs.append({
            "id": fid, "description": desc, "file": f"fixtures/synthetic/{fid}.png",
            "ground_truth_corners": corners, "expectation": expectation,
            "supported_clean": supported_clean, "sha256": sha256(path),
        })

    # 01 clean small document on A4-ratio background
    c = [[270, 330], [730, 330], [730, 1010], [270, 1010]]
    add("01_clean_small_a4", "Small document centred on A4-ratio background",
        composite(solid((190, 182, 176)), make_document("FIXTURE 01"), c), [c],
        "auto_detect", supported_clean=True)

    # 02 rotated document
    c = rotated_corners(500, 700, 540, 780, 18)
    add("02_rotated_18deg", "Document rotated 18 degrees",
        composite(solid((70, 85, 80)), make_document("FIXTURE 02"), c), [c],
        "auto_detect", supported_clean=True)

    # 03 perspective-distorted document
    c = [[215, 235], [825, 345], [745, 1185], [150, 1045]]
    add("03_perspective", "Perspective-distorted document",
        composite(solid((95, 80, 70)), make_document("FIXTURE 03"), c), [c],
        "auto_detect", supported_clean=True)

    # 04 low contrast
    c = [[220, 260], [780, 260], [780, 1140], [220, 1140]]
    doc = make_document("FIXTURE 04", fill=(233, 233, 230), border=(205, 205, 202),
                        text=(185, 185, 182), line=(210, 210, 207))
    add("04_low_contrast", "Low-contrast document on similar background",
        composite(solid((216, 216, 213)), doc, c), [c], "challenge")

    # 05 blurred
    c = rotated_corners(500, 700, 560, 800, -8)
    img = composite(solid((80, 80, 95)), make_document("FIXTURE 05"), c)
    img = cv2.GaussianBlur(img, (21, 21), 0)
    add("05_blurred", "Blurred document (Gaussian blur, kernel 21)", img, [c], "challenge")

    # 06 cluttered background
    bg = solid((150, 145, 140))
    for _ in range(90):
        x, y = int(rng.integers(0, CANVAS_W)), int(rng.integers(0, CANVAS_H))
        col = tuple(int(v) for v in rng.integers(40, 230, 3))
        if rng.random() < 0.5:
            cv2.circle(bg, (x, y), int(rng.integers(8, 55)), col, -1)
        else:
            cv2.rectangle(bg, (x, y), (x + int(rng.integers(15, 110)),
                                        y + int(rng.integers(10, 70))), col, -1)
    for _ in range(25):
        p1 = (int(rng.integers(0, CANVAS_W)), int(rng.integers(0, CANVAS_H)))
        p2 = (int(rng.integers(0, CANVAS_W)), int(rng.integers(0, CANVAS_H)))
        cv2.line(bg, p1, p2, tuple(int(v) for v in rng.integers(40, 230, 3)), 3)
    c = rotated_corners(500, 700, 560, 800, 6)
    add("06_cluttered", "Document on cluttered background",
        composite(bg, make_document("FIXTURE 06"), c), [c], "challenge")

    # 07 multiple documents (ambiguous by design)
    bg = solid((85, 90, 100))
    c1 = [[70, 330], [450, 330], [450, 920], [70, 920]]
    c2 = [[550, 430], [930, 430], [930, 1020], [550, 1020]]
    img = composite(bg, make_document("FIXTURE 07A"), c1)
    img = composite(img, make_document("FIXTURE 07B"), c2)
    add("07_multiple_documents", "Two documents in one frame (ambiguous)",
        img, [c1, c2], "ambiguous_manual_required")

    # 08 partially clipped document
    c = [[-130, 270], [620, 205], [705, 1125], [-45, 1225]]
    add("08_partially_clipped", "Document partially outside the frame",
        composite(solid((75, 95, 85)), make_document("FIXTURE 08"), c), [c],
        "partial_manual_required")

    # 09 invalid input: no document, only noise
    noise = rng.integers(90, 170, (CANVAS_H, CANVAS_W, 3), dtype=np.uint8)
    noise = cv2.GaussianBlur(noise, (9, 9), 0)
    add("09_invalid_no_document", "Invalid input: background noise, no document",
        noise, [], "no_detection_expected")

    # 10 clean slight rotation with soft shadow
    c = rotated_corners(500, 690, 570, 810, -6)
    bg = solid((165, 160, 150))
    shadow = np.zeros((CANVAS_H, CANVAS_W), np.uint8)
    cv2.fillPoly(shadow, [np.array([[x + 26, y + 34] for x, y in c], np.int32)], 90)
    shadow = cv2.GaussianBlur(shadow, (41, 41), 0)
    bg = cv2.subtract(bg, cv2.merge([shadow] * 3))
    add("10_clean_shadow", "Clean document, slight rotation, soft shadow",
        composite(bg, make_document("FIXTURE 10"), c), [c],
        "auto_detect", supported_clean=True)

    gt = {"canvas": [CANVAS_W, CANVAS_H], "corner_order": "TL,TR,BR,BL",
          "fixtures": specs}
    (GT_DIR / "ground_truth.json").write_text(json.dumps(gt, indent=2))
    return specs


# ---------- geometry ----------
def order_corners(pts):
    pts = np.array(pts, dtype=np.float64).reshape(4, 2)
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                     pts[np.argmax(s)], pts[np.argmax(d)]])


def poly_area(p):
    if p is None or len(p) < 3:
        return 0.0
    p = np.array(p, dtype=np.float64)
    return abs(np.dot(p[:, 0], np.roll(p[:, 1], -1)) -
               np.dot(p[:, 1], np.roll(p[:, 0], -1))) / 2.0


def clip_polygon(subject, clip):
    """Sutherland-Hodgman; clip polygon must be convex (either winding)."""
    def inside(p, a, b, sign):
        return sign * ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) >= -1e-9

    def intersect(p1, p2, a, b):
        d1 = (b[0] - a[0]) * (p1[1] - a[1]) - (b[1] - a[1]) * (p1[0] - a[0])
        d2 = (b[0] - a[0]) * (p2[1] - a[1]) - (b[1] - a[1]) * (p2[0] - a[0])
        t = d1 / (d1 - d2) if (d1 - d2) != 0 else 0.0
        return [p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])]

    clip = [list(map(float, p)) for p in clip]
    signed = sum((clip[i][0] * clip[(i + 1) % len(clip)][1] -
                  clip[(i + 1) % len(clip)][0] * clip[i][1]) for i in range(len(clip)))
    sign = 1.0 if signed > 0 else -1.0
    out = [list(map(float, p)) for p in subject]
    for i in range(len(clip)):
        a, b = clip[i], clip[(i + 1) % len(clip)]
        inp, out = out, []
        if not inp:
            break
        prev = inp[-1]
        for cur in inp:
            if inside(cur, a, b, sign):
                if not inside(prev, a, b, sign):
                    out.append(intersect(prev, cur, a, b))
                out.append(cur)
            elif inside(prev, a, b, sign):
                out.append(intersect(prev, cur, a, b))
            prev = cur
    return out


def iou_and_retention(detected, ground_truth):
    inter = poly_area(clip_polygon(detected, ground_truth)) if detected is not None else 0.0
    a_det, a_gt = poly_area(detected), poly_area(ground_truth)
    union = a_det + a_gt - inter
    return (inter / union if union else 0.0), (inter / a_gt if a_gt else 0.0)


# ---------- detection ----------
def edge_support(quad, edges_dilated):
    pts = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        n = max(int(np.linalg.norm(b - a) / 4), 2)
        for t in np.linspace(0, 1, n):
            pts.append(a + t * (b - a))
    hits = 0
    h, w = edges_dilated.shape
    for x, y in pts:
        xi, yi = int(round(x)), int(round(y))
        if 0 <= xi < w and 0 <= yi < h and edges_dilated[yi, xi] > 0:
            hits += 1
    return hits / max(len(pts), 1)


def candidates_from_mask(mask, edges_dilated, img_area, strategy):
    found = []
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
        area = cv2.contourArea(cnt)
        ratio = area / img_area
        if ratio < 0.07 or ratio > 0.93:
            continue
        peri = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.02 * peri, True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        quad = order_corners(approx.reshape(4, 2))
        sides = [np.linalg.norm(quad[(i + 1) % 4] - quad[i]) for i in range(4)]
        if min(sides) < 90:
            continue
        rect_area = cv2.minAreaRect(approx)[1]
        rectangularity = area / max(rect_area[0] * rect_area[1], 1)
        support = edge_support(quad, edges_dilated)
        score = 0.55 * support + 0.25 * rectangularity + 0.20 * min(ratio / 0.45, 1.0)
        found.append({"quad": quad, "area_ratio": ratio, "edge_support": support,
                      "rectangularity": rectangularity, "score": score,
                      "strategy": strategy})
    return found


def detect(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    edges_dilated = cv2.dilate(edges, np.ones((7, 7), np.uint8))
    img_area = img.shape[0] * img.shape[1]
    cands = []
    cands += candidates_from_mask(
        cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)),
        edges_dilated, img_area, "canny")
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cands += candidates_from_mask(otsu, edges_dilated, img_area, "otsu")
    cands += candidates_from_mask(cv2.bitwise_not(otsu), edges_dilated, img_area, "otsu_inv")
    adapt = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  cv2.THRESH_BINARY, 51, 10)
    cands += candidates_from_mask(adapt, edges_dilated, img_area, "adaptive")
    cands += candidates_from_mask(cv2.bitwise_not(adapt), edges_dilated, img_area,
                                  "adaptive_inv")
    # keep only credible candidates, dedupe overlapping ones (keep best score)
    cands = [c for c in cands if c["edge_support"] >= 0.45 and c["score"] >= 0.55]
    cands.sort(key=lambda c: c["score"], reverse=True)
    kept = []
    for c in cands:
        if all(iou_and_retention(c["quad"], k["quad"])[0] < 0.75 for k in kept):
            kept.append(c)
    return kept


def warp_correct(img, quad):
    quad = order_corners(quad)
    w = int(max(np.linalg.norm(quad[1] - quad[0]), np.linalg.norm(quad[2] - quad[3])))
    h = int(max(np.linalg.norm(quad[3] - quad[0]), np.linalg.norm(quad[2] - quad[1])))
    w, h = max(w, 50), max(h, 50)
    dst = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    m = cv2.getPerspectiveTransform(np.float32(quad), dst)
    return cv2.warpPerspective(img, m, (w, h)), (w, h)


def enhance(img):
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2BGR)
    return cv2.convertScaleAbs(out, alpha=1.05, beta=4)  # mild brightness/contrast


def quality(img, quad=None):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean, std = float(gray.mean()), float(gray.std())
    warnings = []
    if blur_var < 80:
        warnings.append("possibly_blurred")
    if mean < 70:
        warnings.append("too_dark")
    if mean > 235:
        warnings.append("too_bright")
    if std < 25:
        warnings.append("low_contrast")
    if quad is not None:
        h, w = gray.shape
        if (quad[:, 0].min() <= 3 or quad[:, 1].min() <= 3 or
                quad[:, 0].max() >= w - 4 or quad[:, 1].max() >= h - 4):
            warnings.append("touches_frame_edge_possibly_clipped")
    return {"laplacian_variance": round(blur_var, 1), "mean_brightness": round(mean, 1),
            "contrast_std": round(std, 1), "warnings": warnings}


def marker_retention(warped_bgr):
    """Fraction of the 4 corner markers detectable in the corrected output."""
    if warped_bgr is None:
        return None
    rgb = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2RGB).astype(int)
    found = 0
    for c in MARKERS:
        dist = np.abs(rgb - np.array(c)).sum(axis=2)
        if int((dist < 160).sum()) >= 40:
            found += 1
    return found / len(MARKERS)


def process(spec):
    path = ROOT / spec["file"]
    img = cv2.imread(str(path))
    t0 = time.perf_counter()
    kept = detect(img)
    status, quad, strategy = "no_detection", None, None
    ambiguous = False
    if kept:
        top = kept[0]
        rivals = [k for k in kept[1:]
                  if iou_and_retention(k["quad"], top["quad"])[0] < 0.30
                  and k["area_ratio"] >= 0.10 and k["edge_support"] >= 0.60
                  and k["score"] >= top["score"] - 0.12]
        if rivals:
            ambiguous = True
            status = "ambiguous_multiple_documents"
        else:
            quad, strategy, status = top["quad"], top["strategy"], "auto_detected"
    q = quality(img, quad)
    if status == "auto_detected" and "touches_frame_edge_possibly_clipped" in q["warnings"]:
        status = "detected_but_possibly_clipped"
    warped = enhanced = None
    out_size = None
    manual_used = False
    if quad is not None:
        warped, out_size = warp_correct(img, quad)
        enhanced = enhance(warped)
    elif spec["ground_truth_corners"]:
        # manual four-corner fallback, simulated with ground-truth corners
        manual_used = True
        warped, out_size = warp_correct(img, np.array(spec["ground_truth_corners"][0],
                                                      dtype=np.float64))
        enhanced = enhance(warped)
    elapsed_ms = (time.perf_counter() - t0) * 1000

    iou = retention = None
    if quad is not None and spec["ground_truth_corners"]:
        # best-matching ground-truth document
        pairs = [iou_and_retention(quad, np.array(g, dtype=np.float64))
                 for g in spec["ground_truth_corners"]]
        iou, retention = max(pairs, key=lambda p: p[0])
    angle = None
    if quad is not None:
        top_edge = quad[1] - quad[0]
        angle = round(float(math.degrees(math.atan2(top_edge[1], top_edge[0]))), 2)

    out_file = None
    if enhanced is not None:
        suffix = "manual_fallback" if manual_used else "corrected"
        out_path = OUT_DIR / f"{spec['id']}_{suffix}.png"
        cv2.imwrite(str(out_path), enhanced)
        out_file = f"results/outputs/{out_path.name}"

    return {
        "id": spec["id"], "description": spec["description"],
        "expectation": spec["expectation"], "supported_clean": spec["supported_clean"],
        "status": status, "strategy": strategy,
        "detected_corners": (np.round(quad, 1).tolist() if quad is not None else None),
        "candidate_count": len(kept),
        "iou": (round(iou, 4) if iou is not None else None),
        "critical_content_retention_geometric": (round(retention, 4)
                                                 if retention is not None else None),
        "corner_marker_retention": marker_retention(warped),
        "detected_top_edge_angle_deg": angle,
        "output_size": out_size, "output_file": out_file,
        "manual_fallback_used": manual_used,
        "quality": q, "processing_ms": round(elapsed_ms, 1),
        "sha256_before": spec["sha256"], "sha256_after": sha256(path),
        "source_unchanged": sha256(path) == spec["sha256"],
    }


def contact_sheet(specs, results):
    by_id = {r["id"]: r for r in results}
    rows = ["01_clean_small_a4", "03_perspective", "06_cluttered", "07_multiple_documents"]
    thumb_w, label_h = 380, 44
    cells = []
    for fid in rows:
        spec = next(s for s in specs if s["id"] == fid)
        res = by_id[fid]
        inp = cv2.imread(str(ROOT / spec["file"]))
        if res["detected_corners"]:
            cv2.polylines(inp, [np.array(res["detected_corners"], np.int32)], True,
                          (0, 0, 255), 5)
        for g in spec["ground_truth_corners"]:
            cv2.polylines(inp, [np.array(g, np.int32)], True, (0, 200, 0), 3)
        out = (cv2.imread(str(ROOT / res["output_file"]))
               if res["output_file"] else np.full((900, 640, 3), 60, np.uint8))
        pair = []
        for im, label in [(inp, f"{fid} input"),
                          (out, f"output: {res['status']} IoU={res['iou']}")]:
            scale = thumb_w / im.shape[1]
            th = cv2.resize(im, (thumb_w, int(im.shape[0] * scale)))
            canvas = Image.new("RGB", (thumb_w, th.shape[0] + label_h), (255, 255, 255))
            canvas.paste(Image.fromarray(cv2.cvtColor(th, cv2.COLOR_BGR2RGB)), (0, label_h))
            ImageDraw.Draw(canvas).text((8, 10), label, font=font(19), fill=(0, 0, 0))
            pair.append(canvas)
        h = max(p.height for p in pair)
        row = Image.new("RGB", (thumb_w * 2 + 12, h), (255, 255, 255))
        row.paste(pair[0], (0, 0))
        row.paste(pair[1], (thumb_w + 12, 0))
        cells.append(row)
    sheet = Image.new("RGB", (cells[0].width, sum(c.height for c in cells) + 12),
                      (255, 255, 255))
    y = 0
    for c in cells:
        sheet.paste(c, (0, y))
        y += c.height + 4
    path = PREVIEW_DIR / "contact-sheet.png"
    sheet.save(path)
    return path


def main():
    specs = generate_fixtures()
    results = [process(s) for s in specs]  # sequential, lightweight
    sheet = contact_sheet(specs, results)

    clean = [r for r in results if r["supported_clean"]]
    clean_pass = [r for r in clean if r["iou"] is not None and r["iou"] >= 0.90]
    summary = {
        "fixtures": len(results),
        "supported_clean": len(clean),
        "supported_clean_iou_gte_0_90": len(clean_pass),
        "mean_processing_ms": round(sum(r["processing_ms"] for r in results) / len(results), 1),
        "all_sources_unchanged": all(r["source_unchanged"] for r in results),
        "contact_sheet": f"results/previews/{sheet.name}",
    }
    payload = {"batch": "SCANER-PH-02.02", "summary": summary, "results": results}
    (RESULTS_DIR / "results.json").write_text(json.dumps(payload, indent=2))
    with open(RESULTS_DIR / "results.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "expectation", "status", "iou", "retention_geometric",
                    "marker_retention", "processing_ms", "warnings", "source_unchanged"])
        for r in results:
            w.writerow([r["id"], r["expectation"], r["status"], r["iou"],
                        r["critical_content_retention_geometric"],
                        r["corner_marker_retention"], r["processing_ms"],
                        ";".join(r["quality"]["warnings"]), r["source_unchanged"]])

    lines = ["# SCANER-PH-02.02 — Measured Results", "",
             f"- Fixtures: {summary['fixtures']}",
             f"- Supported clean fixtures with IoU >= 0.90: "
             f"{summary['supported_clean_iou_gte_0_90']}/{summary['supported_clean']}",
             f"- Mean processing time: {summary['mean_processing_ms']} ms/fixture",
             f"- All source files unchanged: {summary['all_sources_unchanged']}", "",
             "| Fixture | Status | IoU | Retention | Markers | ms | Warnings |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['id']} | {r['status']} | {r['iou']} | "
                     f"{r['critical_content_retention_geometric']} | "
                     f"{r['corner_marker_retention']} | {r['processing_ms']} | "
                     f"{', '.join(r['quality']['warnings']) or '-'} |")
    (RESULTS_DIR / "report.md").write_text("\n".join(lines) + "\n")
    print(json.dumps(summary, indent=2))
    for r in results:
        print(r["id"], r["status"], "IoU=", r["iou"], "ret=",
              r["critical_content_retention_geometric"], "markers=",
              r["corner_marker_retention"], f"{r['processing_ms']}ms",
              r["quality"]["warnings"])


if __name__ == "__main__":
    main()
