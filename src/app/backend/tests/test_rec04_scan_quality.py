"""REC-04 section 4: difficult fixtures and "never silently crop".

§4 requires the difficult synthetic fixtures to be exercised -- blur,
clipping, tilt, clutter, low contrast -- and requires that important document
content is never silently cropped away.

Testing that found a gap. The clipping warning was only raised when a
document quad had been detected, so a document clipped *badly enough that
detection failed* -- the worse case -- was told only "draw the corners
manually". Manual corners cannot recover content that is not in the picture.

The tests below assert what the operator is told, fixture by fixture, rather
than that the call returned without raising.
"""
import io
import os
from pathlib import Path

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402

from scaner.modules.scan import processing  # noqa: E402

FIXTURES = (Path(__file__).resolve().parents[3]
            / "feasibility" / "fixtures" / "synthetic")

CLIPPED = "content_at_frame_edge_possibly_clipped"
NO_DOC = "no_document_detected_manual_corners_required"


def _fixture(name: str) -> bytes:
    path = FIXTURES / name
    if not path.exists():
        pytest.skip(f"fixture missing: {path}")
    return path.read_bytes()


def _analyze(name: str) -> dict:
    return processing.analyze(_fixture(name))


# ---------------------------------------------------------------------------
# Every difficult fixture is exercised and its verdict pinned
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,detected,required,forbidden", [
    ("01_clean_small_a4.png", True, [], [CLIPPED, NO_DOC]),
    ("02_rotated_18deg.png", True, [], [CLIPPED, NO_DOC]),
    ("03_perspective.png", True, [], [CLIPPED, NO_DOC]),
    ("04_low_contrast.png", False, ["low_contrast", NO_DOC], [CLIPPED]),
    ("05_blurred.png", True, ["possibly_blurred"], [CLIPPED, NO_DOC]),
    ("06_cluttered.png", True, [], [CLIPPED, NO_DOC]),
    ("07_multiple_documents.png", True,
     ["multiple_documents_ambiguous"], [CLIPPED]),
    ("08_partially_clipped.png", False, [NO_DOC, CLIPPED], []),
    ("09_invalid_no_document.png", False, [NO_DOC], [CLIPPED]),
    ("10_clean_shadow.png", True, [], [CLIPPED, NO_DOC]),
])
def test_each_difficult_fixture_reports_what_is_wrong_with_it(
        name, detected, required, forbidden):
    result = _analyze(name)
    warnings = result["warnings"]

    assert result["detected"] is detected, (
        f"{name}: detected={result['detected']}, expected {detected}; "
        f"warnings {warnings}")
    for warning in required:
        assert warning in warnings, \
            f"{name}: expected warning {warning!r}, got {warnings}"
    for warning in forbidden:
        assert warning not in warnings, \
            f"{name}: unexpected warning {warning!r} in {warnings}"


def test_a_clipped_document_is_told_it_is_clipped(_=None):
    """The gap this batch closed, stated on its own.

    Before, this fixture produced only "draw the corners manually" -- which
    reads as "the software could not find it", not "part of your document is
    not in the picture".
    """
    warnings = _analyze("08_partially_clipped.png")["warnings"]
    assert CLIPPED in warnings, (
        "a clipped document is still only told to draw corners manually; "
        f"got {warnings}")


def test_a_well_framed_document_is_not_called_clipped():
    """A warning that fires on good input trains the operator to ignore it."""
    for name in ("01_clean_small_a4.png", "02_rotated_18deg.png",
                 "03_perspective.png", "10_clean_shadow.png"):
        assert CLIPPED not in _analyze(name)["warnings"], \
            f"{name} was called clipped"


def test_an_image_with_no_document_is_not_called_clipped():
    """It has other problems; claiming this one would be noise."""
    assert CLIPPED not in _analyze("09_invalid_no_document.png")["warnings"]


# ---------------------------------------------------------------------------
# The detector's own guards
# ---------------------------------------------------------------------------

def test_a_near_uniform_image_is_not_reported_as_clipped():
    import numpy as np

    flat = np.full((200, 200, 3), 128, dtype=np.uint8)
    assert processing.content_at_frame_edge(flat) is False


def test_a_page_filling_the_whole_frame_is_reported_as_clipped():
    import numpy as np

    page = np.full((200, 200, 3), 240, dtype=np.uint8)
    page[90:110, 90:110] = 20          # some dark content, so Otsu has work
    assert processing.content_at_frame_edge(page) is True


def test_a_tiny_image_is_not_crashed_on():
    import numpy as np

    assert processing.content_at_frame_edge(
        np.full((4, 4, 3), 200, dtype=np.uint8)) is False


def test_specks_of_glare_are_not_mistaken_for_the_page():
    """The page is the largest bright region, not every bright pixel."""
    import numpy as np

    img = np.full((300, 300, 3), 20, dtype=np.uint8)
    img[100:200, 100:200] = 240        # the page, well inside the frame
    img[0:8, 0:8] = 255                # a speck of glare at the corner
    assert processing.content_at_frame_edge(img) is False


# ---------------------------------------------------------------------------
# Correction must not throw content away
# ---------------------------------------------------------------------------

def test_an_invalid_image_is_refused_and_says_so():
    result = processing.analyze(b"this is not an image")
    assert result["detected"] is False
    assert "invalid_image" in result["warnings"]
    assert result["quality"] is None


def test_the_original_is_never_modified_by_analysis():
    """Analysis is a read. Immutable originals are a section 3 requirement."""
    import hashlib

    data = _fixture("08_partially_clipped.png")
    before = hashlib.sha256(data).hexdigest()
    processing.analyze(data)
    assert hashlib.sha256(data).hexdigest() == before


@pytest.mark.parametrize("name", [
    "01_clean_small_a4.png", "02_rotated_18deg.png", "03_perspective.png",
    "05_blurred.png", "06_cluttered.png", "10_clean_shadow.png",
])
def test_the_detected_quad_stays_inside_the_image(name):
    """A corner outside the frame would crop in content that is not there."""
    result = _analyze(name)
    for x, y in result["corners"]:
        assert -0.001 <= x <= 1.001, f"{name}: corner x={x} outside the frame"
        assert -0.001 <= y <= 1.001, f"{name}: corner y={y} outside the frame"


@pytest.mark.parametrize("name", [
    "01_clean_small_a4.png", "02_rotated_18deg.png", "03_perspective.png",
])
def test_correction_returns_a_usable_image(name):
    from PIL import Image

    output = processing.process(_fixture(name))
    assert isinstance(output, bytes) and output, \
        f"{name}: correction produced nothing"
    image = Image.open(io.BytesIO(output))
    assert image.width > 50 and image.height > 50, \
        f"{name}: correction produced a {image.width}x{image.height} image"


def test_correction_keeps_everything_inside_the_corners_it_was_given():
    """The requirement, tested where it can actually be checked.

    A synthetic page with a marker in each of its four corners is corrected
    using corners that enclose all four. Every marker must survive. If
    perspective correction were shaving the edges, the markers nearest the
    boundary would be the first thing lost -- which on a real document is
    where the document number and the signature live.
    """
    import numpy as np
    from PIL import Image

    canvas = np.full((400, 600, 3), 30, dtype=np.uint8)
    # The page occupies the middle, on a dark background.
    canvas[50:350, 100:500] = 245
    marks = {"tl": (60, 110), "tr": (60, 480),
             "bl": (330, 110), "br": (330, 480)}
    for row, column in marks.values():
        canvas[row:row + 10, column:column + 10] = 0

    buf = io.BytesIO()
    Image.fromarray(canvas[:, :, ::-1]).save(buf, "PNG")

    corrected = processing.process(
        buf.getvalue(),
        corners=[[100 / 600, 50 / 400], [500 / 600, 50 / 400],
                 [500 / 600, 350 / 400], [100 / 600, 350 / 400]])
    out = np.array(Image.open(io.BytesIO(corrected)).convert("L"))

    height, width = out.shape
    # One quadrant per marker; each must still contain dark pixels.
    quadrants = {
        "tl": out[:height // 2, :width // 2],
        "tr": out[:height // 2, width // 2:],
        "bl": out[height // 2:, :width // 2],
        "br": out[height // 2:, width // 2:],
    }
    for corner, region in quadrants.items():
        assert (region < 100).any(), (
            f"the {corner} corner marker was cropped away by correction; "
            f"darkest pixel in that quadrant is {int(region.min())}")


def test_correction_refuses_an_image_it_cannot_decode():
    with pytest.raises(ValueError):
        processing.process(b"this is not an image")
