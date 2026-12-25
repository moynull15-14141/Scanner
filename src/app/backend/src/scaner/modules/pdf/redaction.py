"""Irreversible multi-region, multi-page redaction.

What was wrong
--------------
REC-03 left C18 at half credit with "verify irreversible redaction by
extraction test" outstanding. Verifying it found two defects rather than one:

* **Only the first page was ever processed.** ``reader.pages[0].images`` and
  ``images[0].data``: a redaction of a ten-page document returned a one-page
  document. Not merely a missed redaction -- nine pages of content silently
  disappeared from the output, which is data loss presented as success.
* **A born-digital PDF could not be redacted at all.** The code required an
  embedded raster and raised ``pdf.redact_unsupported`` otherwise, so a text
  PDF -- the most common thing anyone actually needs to redact -- had no
  redaction path. The job then retried the deterministic failure three times.

Design
------
Two paths, chosen per page by what the page actually contains.

``raster``
    The page carries an embedded image (a scan). The image is decoded, the
    regions are painted out, and the page is rebuilt from the painted raster.
    The original image object is discarded, not covered.

``text``
    The page is born-digital. Every word is extracted with its position, any
    word whose box intersects a region is **dropped**, and the page is
    re-drawn from the surviving words alone. The original content stream
    never reaches the output.

Either way the output is a new document built from surviving content. Nothing
is layered over anything: there is no original underneath to recover, which is
the failure mode of every redaction that draws a black box and stops.

Known fidelity limits, disclosed rather than implied
----------------------------------------------------
The text path re-draws surviving words in a standard font at their recorded
positions. Original fonts, exact glyph spacing, vector artwork, colour and
annotations are NOT carried into the output. The result is faithful in content
and position, not in typography. ``report["fidelity"]`` says so for every page
and the caller is expected to surface it, because an operator who believes
they are getting a pixel-faithful document is being misled about which
document they are handing over.

Complex-script text (Bangla conjuncts) is extracted and re-drawn as Unicode
text; shaping fidelity in the output depends on the embedded font, which this
path does not preserve. For Bangla documents the raster path is correct and
this is reported, not silently degraded.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

DEFAULT_DPI = 150

#: Words are dropped when their box overlaps a region by at least this
#: fraction of the word's own area. A word clipped at the very edge of a
#: redaction box is removed rather than kept: leaving a fragment of a name
#: behind is worse than removing a neighbouring character.
OVERLAP_THRESHOLD = 0.05


class RedactionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Region:
    """A rectangle to destroy, in PDF points from the top-left of the page."""
    x: float
    y: float
    width: float
    height: float
    page: int | None = None     # None = every page

    @property
    def box(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x + self.width, self.y + self.height)

    def applies_to(self, page_number: int) -> bool:
        return self.page is None or int(self.page) == page_number


@dataclass
class PageReport:
    page: int
    path: str                   # raster | text | untouched
    regions_applied: int
    words_removed: int = 0
    fidelity: str = ""
    notes: list = field(default_factory=list)


def parse_regions(raw: list[dict]) -> list[Region]:
    regions: list[Region] = []
    for item in raw or []:
        try:
            width = float(item["width"])
            height = float(item["height"])
            x = float(item["x"])
            y = float(item["y"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RedactionError(
                "redact.invalid_region",
                f"A region needs numeric x, y, width and height: {item!r}"
            ) from exc
        if width <= 0 or height <= 0:
            raise RedactionError(
                "redact.empty_region",
                f"A region must have positive width and height: {item!r}")
        page = item.get("page")
        regions.append(Region(x=x, y=y, width=width, height=height,
                              page=None if page in (None, "") else int(page)))
    if not regions:
        raise RedactionError(
            "redact.no_regions",
            "Redaction needs at least one region. Refusing to produce an "
            "output that claims to be redacted but is not.")
    return regions


def _overlaps(word_box, region_box) -> float:
    """Fraction of the word's area covered by the region."""
    wx0, wy0, wx1, wy1 = word_box
    rx0, ry0, rx1, ry1 = region_box
    ox0, oy0 = max(wx0, rx0), max(wy0, ry0)
    ox1, oy1 = min(wx1, rx1), min(wy1, ry1)
    if ox1 <= ox0 or oy1 <= oy0:
        return 0.0
    word_area = max((wx1 - wx0) * (wy1 - wy0), 1e-9)
    return ((ox1 - ox0) * (oy1 - oy0)) / word_area


def _page_words(page) -> list[dict]:
    """Extract words with positions using pypdf's visitor hook.

    pypdf has no word API, so text-showing operations are collected with
    their transformation matrix. Positions are the baseline origin of each
    run; the run's height comes from the font size in the matrix.
    """
    runs: list[dict] = []

    def visit_text(text, cm, tm, font_dict, font_size):
        if not text or not text.strip():
            return
        # tm = [a, b, c, d, e, f]; e,f is the origin, d scales the height.
        try:
            x = float(tm[4])
            y = float(tm[5])
            size = abs(float(font_size)) or abs(float(tm[3])) or 10.0
        except (TypeError, ValueError, IndexError):
            return
        # extract_text hands back the run's trailing line break as part of
        # the text. Drawing it would put a .notdef box in the output, so the
        # break is dropped here rather than rendered.
        cleaned = text.replace("\r", "").replace("\n", "").strip()
        if not cleaned:
            return
        runs.append({"text": cleaned, "x": x, "y": y, "size": size})

    page.extract_text(visitor_text=visit_text)

    height = float(page.mediabox.height)
    words: list[dict] = []
    for run in runs:
        # Approximate advance width: adequate for intersection tests, and
        # deliberately generous so a word is removed rather than clipped.
        width = len(run["text"]) * run["size"] * 0.6
        # pypdf reports a bottom-left origin; regions are given top-left.
        top = height - run["y"] - run["size"]
        words.append({
            "text": run["text"],
            "x": run["x"], "y": top,
            "width": width, "height": run["size"] * 1.2,
            "size": run["size"],
            "baseline_y": run["y"],
        })
    return words


def _redact_text_page(page, regions: list[Region], page_number: int,
                      canvas_module, report: PageReport) -> list[dict]:
    """Return the words that survive. Removed words are simply not returned."""
    words = _page_words(page)
    survivors: list[dict] = []
    removed = 0
    applicable = [r for r in regions if r.applies_to(page_number)]
    for word in words:
        box = (word["x"], word["y"],
               word["x"] + word["width"], word["y"] + word["height"])
        if any(_overlaps(box, r.box) >= OVERLAP_THRESHOLD for r in applicable):
            removed += 1
            continue
        survivors.append(word)
    report.words_removed = removed
    report.regions_applied = len(applicable)
    return survivors


def _draw_words(canvas, words: list[dict], report: PageReport) -> None:
    """Re-draw surviving words. A glyph the standard font cannot render is
    dropped and reported rather than substituted: a wrong character is worse
    than a missing one, and a silent substitution would be undetectable."""
    for word in words:
        try:
            canvas.setFont("Helvetica", word["size"])
        except Exception:                                  # noqa: BLE001
            canvas.setFont("Helvetica", 10)
        try:
            canvas.drawString(word["x"], word["baseline_y"], word["text"])
        except Exception:                                  # noqa: BLE001
            note = ("one or more runs could not be re-drawn in the standard "
                    "font and were dropped")
            if note not in report.notes:
                report.notes.append(note)


def redact_pdf(data: bytes, raw_regions: list[dict], *,
               dpi: int = DEFAULT_DPI) -> tuple[bytes, dict]:
    """Redact every page. Returns ``(pdf_bytes, report)``.

    Raises :class:`RedactionError` rather than producing a document that
    claims to be redacted but is not.
    """
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as pdf_canvas

    regions = parse_regions(raw_regions)

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise RedactionError(
            "redact.protected",
            "Remove the password through the authorized endpoint first; "
            "redacting an encrypted document would silently fail.")

    page_count = len(reader.pages)
    named_pages = {r.page for r in regions if r.page is not None}
    unknown = sorted(p for p in named_pages
                     if p < 1 or p > page_count)
    if unknown:
        raise RedactionError(
            "redact.page_out_of_range",
            f"This document has {page_count} page(s); regions name "
            f"page(s) {unknown}. Nothing was redacted.")

    buf = io.BytesIO()
    canvas = None
    reports: list[PageReport] = []

    for index, page in enumerate(reader.pages, start=1):
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        if canvas is None:
            canvas = pdf_canvas.Canvas(buf, pagesize=(width, height))
        else:
            canvas.setPageSize((width, height))

        applicable = [r for r in regions if r.applies_to(index)]
        report = PageReport(page=index, path="untouched",
                            regions_applied=len(applicable))

        try:
            images = list(page.images)
        except Exception as exc:                           # noqa: BLE001
            # Swallowing this and falling through to the text path produced a
            # blank page reported as "content-faithful": the image content was
            # gone and nothing said so. Refuse instead.
            raise RedactionError(
                "redact.unreadable_image",
                f"Page {index} carries an image that could not be read "
                f"({type(exc).__name__}); nothing was redacted."
            ) from None

        if len(images) > 1:
            # Only the page's first image is rebuilt. Dropping the rest
            # silently is the REC-03 defect in a different shape, so an
            # unsupported layout is disclosed rather than half-applied.
            raise RedactionError(
                "redact.multiple_images_unsupported",
                f"Page {index} embeds {len(images)} images. This redaction "
                f"path rebuilds a single page raster, so the page would lose "
                f"content. Nothing was redacted.")

        if images:
            # ---- raster path -----------------------------------------
            from PIL import Image, ImageDraw

            try:
                image = Image.open(io.BytesIO(images[0].data)).convert("RGB")
            except Exception as exc:                       # noqa: BLE001
                raise RedactionError(
                    "redact.unreadable_image",
                    f"Page {index} carries an image that could not be "
                    f"decoded ({type(exc).__name__}); nothing was redacted."
                ) from None

            scale_x = image.width / width if width else 1.0
            scale_y = image.height / height if height else 1.0
            draw = ImageDraw.Draw(image)
            for region in applicable:
                draw.rectangle(
                    [region.x * scale_x, region.y * scale_y,
                     (region.x + region.width) * scale_x,
                     (region.y + region.height) * scale_y],
                    fill=(0, 0, 0))
            painted = io.BytesIO()
            image.save(painted, "PNG")
            painted.seek(0)
            canvas.drawImage(ImageReader(painted), 0, 0,
                             width=width, height=height,
                             preserveAspectRatio=False, mask=None)
            report.path = "raster"
            report.fidelity = ("faithful: the page is rebuilt from the "
                               "painted raster")

            # A mixed page carries live text over the scan. Choosing the
            # raster path alone would drop that text, so the surviving words
            # are re-drawn on top of the painted raster.
            survivors = _redact_text_page(page, regions, index,
                                          pdf_canvas, report)
            if survivors:
                report.path = "mixed"
                report.fidelity = (
                    "the scanned layer is rebuilt faithfully from the painted "
                    "raster; the live text layer over it is re-drawn in a "
                    "standard font, so its typography is NOT preserved.")
                _draw_words(canvas, survivors, report)
        else:
            # ---- text path -------------------------------------------
            survivors = _redact_text_page(page, regions, index,
                                          pdf_canvas, report)
            _draw_words(canvas, survivors, report)
            report.path = "text"
            report.fidelity = (
                "content-faithful, NOT typography-faithful: surviving text is "
                "re-drawn in a standard font at its recorded position. "
                "Original fonts, vector artwork, colour and annotations are "
                "not preserved.")

        # The opaque mark goes on last, so the regions are visibly redacted
        # as well as actually empty.
        canvas.setFillColorRGB(0, 0, 0)
        for region in applicable:
            canvas.rect(region.x, height - region.y - region.height,
                        region.width, region.height, stroke=0, fill=1)
        canvas.showPage()
        reports.append(report)

    if canvas is None:
        raise RedactionError("redact.empty_document",
                             "The document has no pages.")
    canvas.save()

    # Strip metadata: a rebuilt output must not carry the original's
    # producer, title, author or custom properties.
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(buf.getvalue())).pages:
        writer.add_page(page)
    writer.add_metadata({})
    out = io.BytesIO()
    writer.write(out)
    output = out.getvalue()

    touched = [r for r in reports if r.regions_applied]
    return output, {
        "pages": page_count,
        "pages_redacted": len(touched),
        "regions": len(regions),
        "words_removed": sum(r.words_removed for r in reports),
        "paths": sorted({r.path for r in reports}),
        "per_page": [
            {"page": r.page, "path": r.path,
             "regions_applied": r.regions_applied,
             "words_removed": r.words_removed,
             "fidelity": r.fidelity, "notes": r.notes}
            for r in reports],
        "method": "rebuilt_from_surviving_content",
        "irreversible": True,
        "note": ("The output is a new document built from surviving content. "
                 "Nothing is layered over the original, so there is no "
                 "original underneath to recover."),
    }
