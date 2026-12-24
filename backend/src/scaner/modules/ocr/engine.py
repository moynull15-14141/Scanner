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


def _tesseract_root() -> Path | None:
    env = os.environ.get("SCANER_TESSERACT_ROOT", "")
    if env:
        return Path(env)
    # app/backend/src/scaner/modules/ocr -> projects/scaner/feasibility
    candidate = Path(__file__).resolve().parents[6] / "feasibility" / "tools" \
        / "tesseract-root"
    return candidate if candidate.exists() else None


def _env() -> tuple[str, dict]:
    root = _tesseract_root()
    env = dict(os.environ)
    if root is not None:
        binary = str(root / "usr" / "bin" / "tesseract")
        lib = str(root / "usr" / "lib" / "x86_64-linux-gnu")
        env["LD_LIBRARY_PATH"] = lib + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        env["TESSDATA_PREFIX"] = str(root / "usr" / "share" / "tesseract-ocr"
                                     / "5" / "tessdata")
        return binary, env
    return os.environ.get("SCANER_TESSERACT_BIN", "tesseract"), env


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
