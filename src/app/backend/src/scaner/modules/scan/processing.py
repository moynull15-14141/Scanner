"""Smart Scan Studio image processing.

Detection pipeline ported from the tested PH-02.02 feasibility spike:
multi-strategy classical OpenCV (Canny, Otsu, adaptive threshold),
quadrilateral scoring, perspective warp, mild CLAHE enhancement, explicit
confidence/ambiguity/quality gates, manual four-corner fallback.
"""
import cv2
import numpy as np


def order_corners(pts):
    pts = np.array(pts, dtype=np.float64).reshape(4, 2)
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)],
                     pts[np.argmax(s)], pts[np.argmax(d)]])


def _poly_area(p):
    p = np.array(p, dtype=np.float64)
    return abs(np.dot(p[:, 0], np.roll(p[:, 1], -1)) -
               np.dot(p[:, 1], np.roll(p[:, 0], -1))) / 2.0


def _clip_polygon(subject, clip):
    def inside(p, a, b, sign):
        return sign * ((b[0] - a[0]) * (p[1] - a[1]) -
                       (b[1] - a[1]) * (p[0] - a[0])) >= -1e-9

    def intersect(p1, p2, a, b):
        d1 = (b[0] - a[0]) * (p1[1] - a[1]) - (b[1] - a[1]) * (p1[0] - a[0])
        d2 = (b[0] - a[0]) * (p2[1] - a[1]) - (b[1] - a[1]) * (p2[0] - a[0])
        t = d1 / (d1 - d2) if (d1 - d2) != 0 else 0.0
        return [p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])]

    clip = [list(map(float, p)) for p in clip]
    signed = sum(clip[i][0] * clip[(i + 1) % 4][1] -
                 clip[(i + 1) % 4][0] * clip[i][1] for i in range(4))
    sign = 1.0 if signed > 0 else -1.0
    out = [list(map(float, p)) for p in subject]
    for i in range(4):
        a, b = clip[i], clip[(i + 1) % 4]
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


def _iou(a, b):
    inter = _poly_area(_clip_polygon(a, b)) if _clip_polygon(a, b) else 0.0
    union = _poly_area(a) + _poly_area(b) - inter
    return inter / union if union else 0.0


def _edge_support(quad, edges_dilated):
    pts = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        n = max(int(np.linalg.norm(b - a) / 4), 2)
        for t in np.linspace(0, 1, n):
            pts.append(a + t * (b - a))
    h, w = edges_dilated.shape
    hits = sum(1 for x, y in pts
               if 0 <= int(round(x)) < w and 0 <= int(round(y)) < h
               and edges_dilated[int(round(y)), int(round(x))] > 0)
    return hits / max(len(pts), 1)


def _candidates(mask, edges_dilated, img_area, strategy):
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
        rect = cv2.minAreaRect(approx)[1]
        rectangularity = area / max(rect[0] * rect[1], 1)
        support = _edge_support(quad, edges_dilated)
        score = 0.55 * support + 0.25 * rectangularity + 0.20 * min(ratio / 0.45, 1.0)
        found.append({"quad": quad, "area_ratio": ratio, "edge_support": support,
                      "score": score, "strategy": strategy})
    return found


def detect(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    dilated = cv2.dilate(edges, np.ones((7, 7), np.uint8))
    area = img.shape[0] * img.shape[1]
    cands = []
    cands += _candidates(cv2.morphologyEx(edges, cv2.MORPH_CLOSE,
                                          np.ones((5, 5), np.uint8)),
                         dilated, area, "canny")
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    cands += _candidates(otsu, dilated, area, "otsu")
    cands += _candidates(cv2.bitwise_not(otsu), dilated, area, "otsu_inv")
    adapt = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  cv2.THRESH_BINARY, 51, 10)
    cands += _candidates(adapt, dilated, area, "adaptive")
    cands += _candidates(cv2.bitwise_not(adapt), dilated, area, "adaptive_inv")
    cands = [c for c in cands if c["edge_support"] >= 0.45 and c["score"] >= 0.55]
    cands.sort(key=lambda c: c["score"], reverse=True)
    kept = []
    for c in cands:
        if all(_iou(c["quad"], k["quad"]) < 0.75 for k in kept):
            kept.append(c)
    return kept


def content_at_frame_edge(img, band_px: int = 6,
                          coverage: float = 0.35,
                          min_contrast: float = 15.0) -> bool:
    """Does the page itself run off the edge of the frame?

    The clipping warning used to need a detected quad, so a document clipped
    *badly enough that detection failed* -- the worse case -- was told only
    "draw the corners manually". Manual corners cannot recover content that
    is not in the image, and section 4 says never to crop away important
    content silently.

    The page is the largest bright region against an Otsu threshold. Taking
    the largest connected component rather than all bright pixels matters:
    specks of glare elsewhere in the frame are not the document.

    Two guards against crying wolf, both measured on the fixture set:

    * ``min_contrast`` -- a near-uniform image (a photo of a desk with no
      document, contrast std 2.6) thresholds into noise, and noise touches
      every band. Such an image has other problems and gets other warnings;
      claiming it is "possibly clipped" would teach the operator to ignore
      the warning that matters.
    * ``coverage`` -- the clipped fixture covers 62% of a band; the
      no-document fixture's noise reaches 30%. The threshold sits between
      them, not at the edge of either.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    if height <= band_px * 2 or width <= band_px * 2:
        return False
    if float(gray.std()) < min_contrast:
        return False

    _, binary = cv2.threshold(gray, 0, 255,
                              cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = (binary > 0).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if count > 1:
        largest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        mask = (labels == largest).astype(np.uint8)

    bands = (mask[:band_px, :], mask[-band_px:, :],
             mask[:, :band_px], mask[:, -band_px:])
    return any(band.size and float((band > 0).mean()) > coverage
               for band in bands)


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
        quad = np.array(quad, dtype=np.float64)
        if (quad[:, 0].min() <= 3 or quad[:, 1].min() <= 3 or
                quad[:, 0].max() >= w - 4 or quad[:, 1].max() >= h - 4):
            warnings.append("touches_frame_edge_possibly_clipped")
    return {"laplacian_variance": round(blur_var, 1),
            "mean_brightness": round(mean, 1), "contrast_std": round(std, 1),
            "warnings": warnings}


def decode(data: bytes):
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return img


def analyze(data: bytes) -> dict:
    img = decode(data)
    if img is None:
        return {"detected": False, "corners": None, "candidates": 0,
                "ambiguous": False, "quality": None,
                "warnings": ["invalid_image"]}
    h, w = img.shape[:2]
    cands = detect(img)
    warnings = []
    corners = None
    if cands:
        quad = cands[0]["quad"]
        corners = [[float(x / w), float(y / h)] for x, y in quad]
    else:
        warnings.append("no_document_detected_manual_corners_required")
    ambiguous = len(cands) > 1
    if ambiguous:
        warnings.append("multiple_documents_ambiguous")
    q = quality(img, cands[0]["quad"] if cands else None)
    warnings.extend(q["warnings"])
    if not cands and content_at_frame_edge(img):
        # Say what is actually wrong. "Draw the corners yourself" is not an
        # answer when part of the document is not in the picture.
        warnings.append("content_at_frame_edge_possibly_clipped")
    return {"detected": bool(cands), "corners": corners,
            "candidates": len(cands), "ambiguous": ambiguous,
            "score": round(cands[0]["score"], 3) if cands else None,
            "strategy": cands[0]["strategy"] if cands else None,
            "width": w, "height": h, "quality": q, "warnings": warnings}


def process(data: bytes, *, corners=None, rotation=0, brightness=0,
            contrast=0, grayscale=False, enhance=False, deskew=False) -> bytes:
    img = decode(data)
    if img is None:
        raise ValueError("invalid_image")
    h, w = img.shape[:2]
    if corners:
        quad = np.array([[c[0] * w, c[1] * h] for c in corners], dtype=np.float64)
        quad = order_corners(quad)
        out_w = int(max(np.linalg.norm(quad[1] - quad[0]),
                        np.linalg.norm(quad[2] - quad[3])))
        out_h = int(max(np.linalg.norm(quad[3] - quad[0]),
                        np.linalg.norm(quad[2] - quad[1])))
        out_w, out_h = max(out_w, 50), max(out_h, 50)
        dst = np.float32([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1],
                          [0, out_h - 1]])
        m = cv2.getPerspectiveTransform(np.float32(quad), dst)
        img = cv2.warpPerspective(img, m, (out_w, out_h))
    if deskew and not corners:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
        coords = cv2.findNonZero(edges)
        if coords is not None:
            angle = cv2.minAreaRect(coords)[-1]
            if angle < -45:
                angle += 90
            if abs(angle) > 0.3:
                center = (img.shape[1] // 2, img.shape[0] // 2)
                m = cv2.getRotationMatrix2D(center, angle, 1.0)
                img = cv2.warpAffine(img, m, (img.shape[1], img.shape[0]),
                                     borderMode=cv2.BORDER_REPLICATE)
    for _ in range((rotation // 90) % 4):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if enhance:
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        l_ch = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l_ch)
        img = cv2.cvtColor(cv2.merge([l_ch, a_ch, b_ch]), cv2.COLOR_LAB2BGR)
    alpha = 1.0 + max(-90, min(90, contrast)) / 100.0
    beta = max(-100, min(100, brightness))
    if alpha != 1.0 or beta != 0:
        img = cv2.convertScaleAbs(img, alpha=alpha, beta=beta)
    if grayscale:
        img = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY),
                           cv2.COLOR_GRAY2BGR)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("encode_failed")
    return buf.tobytes()


def compose_a4(front: bytes, back: bytes | None, margin_mm: float = 12,
               orientation: str = "portrait", spacing_mm: float = 8,
               scale_percent: float = 100, placement: str = "center") -> bytes:
    """Front/back pairing on A4 @200dpi, margins, preserved aspect ratio."""
    dpi = 200
    page_w, page_h = int(210 / 25.4 * dpi), int(297 / 25.4 * dpi)
    if orientation == "landscape":
        page_w, page_h = page_h, page_w
    margin = int(margin_mm / 25.4 * dpi)
    canvas = np.full((page_h, page_w, 3), 255, np.uint8)
    images = [decode(front)] + ([decode(back)] if back else [])
    if any(i is None for i in images):
        raise ValueError("invalid_image")
    spacing = int(spacing_mm / 25.4 * dpi)
    slot_h = (page_h - 2 * margin - spacing * (len(images) - 1)) // len(images)
    slot_w = page_w - 2 * margin
    for idx, img in enumerate(images):
        scale = min(slot_w / img.shape[1], slot_h / img.shape[0]) \
            * max(0.2, min(1.0, scale_percent / 100.0))
        resized = cv2.resize(img, (max(1, int(img.shape[1] * scale)),
                                   max(1, int(img.shape[0] * scale))))
        slot_y = margin + idx * (slot_h + spacing)
        if placement == "top":
            y = slot_y
        elif placement == "bottom":
            y = slot_y + slot_h - resized.shape[0]
        else:
            y = slot_y + (slot_h - resized.shape[0]) // 2
        if placement == "left":
            x = margin
        elif placement == "right":
            x = margin + slot_w - resized.shape[1]
        else:
            x = margin + (slot_w - resized.shape[1]) // 2
        canvas[y:y + resized.shape[0], x:x + resized.shape[1]] = resized
    ok, buf = cv2.imencode(".png", canvas)
    if not ok:
        raise ValueError("encode_failed")
    return buf.tobytes()


def images_to_a4_pdf(images: list[bytes], margin_pt: float = 36) -> bytes:
    """Multi-page A4 PDF via ReportLab (PH-02.05 validated stack)."""
    import io as _io

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as pdf_canvas

    buf = _io.BytesIO()
    page_w, page_h = A4
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    for data in images:
        img = decode(data)
        if img is None:
            raise ValueError("invalid_image")
        ih, iw = img.shape[:2]
        scale = min((page_w - 2 * margin_pt) / iw, (page_h - 2 * margin_pt) / ih)
        w, h = iw * scale, ih * scale
        c.drawImage(ImageReader(_io.BytesIO(data)),
                    (page_w - w) / 2, (page_h - h) / 2, width=w, height=h,
                    preserveAspectRatio=True, mask="auto")
        c.showPage()
    c.save()
    return buf.getvalue()
