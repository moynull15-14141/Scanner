"""Local Tesseract OCR engine (PH-02.03 validated configuration).

Image bytes are piped via stdin; no plaintext temporary files are written.
Language default ben+eng for Bangladeshi mixed documents.
"""
import csv
import io
import os
import subprocess
from pathlib import Path

LANGUAGES = {"eng", "ben", "ben+eng"}


def _tools_dir() -> Path:
    """Workspace-local third-party engine directory."""
    # app/backend/src/scaner/modules/ocr -> <project>/feasibility/tools
    return Path(__file__).resolve().parents[6] / "feasibility" / "tools"


def _tesseract_root() -> Path | None:
    """Locate a bundled engine root, if one is present.

    Supports both layouts: the original Linux relocatable root
    (``<root>/usr/bin/tesseract``) and a Windows portable directory
    (``<root>/tesseract.exe``). Resolves F-OCR-001 (discovery assumed a
    Linux ``usr/`` layout, so a bundled engine could never be found on
    Windows and OCR depended entirely on an explicit binary path).
    """
    env = os.environ.get("SCANER_TESSERACT_ROOT", "")
    if env:
        return Path(env)
    tools = _tools_dir()
    for candidate in (tools / "tesseract-win", tools / "tesseract-root"):
        if candidate.exists():
            return candidate
    return None


def _root_layout(root: Path) -> tuple[str, Path] | None:
    """Return (binary, tessdata) for a bundled root, or None if unrecognised."""
    windows_binary = root / "tesseract.exe"
    if windows_binary.exists():
        return str(windows_binary), root / "tessdata"
    posix_binary = root / "usr" / "bin" / "tesseract"
    if posix_binary.exists():
        return (str(posix_binary),
                root / "usr" / "share" / "tesseract-ocr" / "5" / "tessdata")
    return None


def _env() -> tuple[str, dict]:
    """Resolve the engine binary and the environment it runs in.

    Order: explicit ``SCANER_TESSERACT_BIN``, then a bundled root, then the
    engine on PATH. An explicit binary wins so the documented Windows setup
    (``SCANER_TESSERACT_BIN``) is always authoritative.
    """
    env = dict(os.environ)
    explicit = os.environ.get("SCANER_TESSERACT_BIN", "").strip()
    if explicit:
        return explicit, env

    root = _tesseract_root()
    if root is not None:
        layout = _root_layout(root)
        if layout is not None:
            binary, tessdata = layout
            if tessdata.exists():
                env["TESSDATA_PREFIX"] = str(tessdata)
            lib = root / "usr" / "lib" / "x86_64-linux-gnu"
            if lib.exists():
                env["LD_LIBRARY_PATH"] = (
                    str(lib) + os.pathsep + env.get("LD_LIBRARY_PATH", ""))
            return binary, env

    return "tesseract", env


def engine_version() -> str:
    binary, env = _env()
    try:
        out = subprocess.run([binary, "--version"], capture_output=True,
                             text=True, env=env, timeout=15)
        return out.stdout.splitlines()[0].strip() if out.stdout else "unknown"
    except Exception:
        return "unavailable"


def run_ocr(image_bytes: bytes, language: str = "ben+eng") -> dict:
    if language not in LANGUAGES:
        raise ValueError("unsupported_language")
    binary, env = _env()
    proc = subprocess.run(
        [binary, "stdin", "stdout", "-l", language, "--psm", "6",
         "--dpi", "300", "tsv"],
        input=image_bytes, capture_output=True, env=env, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError("ocr_engine_failed")
    rows = list(csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", "replace")),
                               delimiter="\t", quoting=csv.QUOTE_NONE))
    words, lines = [], {}
    for row in rows:
        try:
            conf = float(row.get("conf") or -1)
            level = int(row.get("level") or 0)
        except ValueError:
            continue
        text = (row.get("text") or "").strip()
        if level != 5 or not text:
            continue
        word = {"text": text, "confidence": round(conf, 1),
                "x": int(row["left"]), "y": int(row["top"]),
                "width": int(row["width"]), "height": int(row["height"]),
                "block": int(row["block_num"]), "paragraph": int(row["par_num"]),
                "line": int(row["line_num"]), "word": int(row["word_num"])}
        words.append(word)
        lines.setdefault((word["block"], word["paragraph"], word["line"]),
                         []).append(text)
    raw_text = "\n".join(" ".join(v) for v in lines.values())
    confidences = [w["confidence"] for w in words if w["confidence"] >= 0]
    return {"raw_text": raw_text, "words": words,
            "mean_confidence": round(sum(confidences) / len(confidences), 1)
            if confidences else 0.0,
            "low_confidence_words": sum(1 for c in confidences if c < 60),
            "engine": "tesseract", "engine_version": engine_version(),
            "language": language}
