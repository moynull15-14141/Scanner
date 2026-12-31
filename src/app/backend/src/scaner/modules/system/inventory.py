"""C40 — dependency, license and processing-engine inventory.

Why this exists
---------------
C40 ("extensibility and model policy") stood at 0.50 with "add license and
dependency inventory" outstanding. For a local-first product that handles
identity documents, the inventory is not paperwork: it is the answer to
"what code is processing a passport on this machine, and under what licence
am I allowed to ship it". Nobody can answer that from a lock file alone,
because the engines that matter here -- Tesseract, a Bengali font -- are not
Python packages.

What this measures, and what it does not
----------------------------------------
Everything below is read from the running environment at request time:
installed distribution metadata, the resolved OCR engine and its version, the
resolved font file. Nothing is declared in a static list that could drift
from reality.

The licence field is whatever the distribution's own metadata says. That is
what the packager published, not a legal determination: a licence
classifier can be absent, ambiguous or wrong, so ``license_source`` records
where the string came from and unresolved licences are listed explicitly
rather than defaulted to something permissive. DEC-14 IP review remains an
external gate; this inventory is an input to it, not a substitute.
"""
from __future__ import annotations

import os
import platform
import sys

#: Licences that permit redistribution in a closed-source product without
#: reciprocal source obligations. Used only to group the output for review --
#: it is not advice, and anything unrecognised lands in "needs_review".
PERMISSIVE = {
    "mit", "mit license", "bsd", "bsd license", "bsd-2-clause", "bsd-3-clause",
    "apache", "apache 2.0", "apache-2.0", "apache software license",
    "isc", "python software foundation license", "psf", "psf-2.0",
    "zlib", "unlicense", "mit-0", "0bsd",
}

#: Licences with reciprocal or network-use obligations. Shipping these in a
#: proprietary product is a decision for the owner and DEC-14 review, not a
#: default, so they are surfaced separately rather than buried in a count.
RECIPROCAL_MARKERS = ("gpl", "agpl", "lgpl", "mpl", "eupl", "cddl", "osl",
                      "sspl", "cc-by-sa")


def _normalise(value: str) -> str:
    return (value or "").strip().strip(".").lower()


def _classify(license_text: str) -> str:
    text = _normalise(license_text)
    if not text or text in ("unknown", "none", "unspecified"):
        return "needs_review"
    if any(marker in text for marker in RECIPROCAL_MARKERS):
        return "reciprocal"
    if text in PERMISSIVE:
        return "permissive"
    # A classifier string such as "License :: OSI Approved :: MIT License".
    for known in PERMISSIVE:
        if known and known in text:
            return "permissive"
    return "needs_review"


def _license_of(dist) -> tuple[str, str]:
    """Return (licence text, where it came from).

    Package metadata carries the licence in up to three places and they
    disagree often enough that recording which one answered matters more than
    producing a tidy string.
    """
    try:
        meta = dist.metadata
    except Exception:                                      # noqa: BLE001
        return "", "unavailable"

    expression = meta.get("License-Expression")
    if expression and expression.strip():
        return expression.strip(), "License-Expression"

    classifiers = [c for c in (meta.get_all("Classifier") or [])
                   if c.startswith("License ::")]
    if classifiers:
        # "License :: OSI Approved :: MIT License" -> "MIT License"
        return (classifiers[0].split("::")[-1].strip(), "Classifier")

    declared = meta.get("License")
    if declared and declared.strip():
        first = declared.strip().splitlines()[0].strip()
        # Some packages put their whole licence text in this field.
        if len(first) <= 120:
            return first, "License"
        return "see package metadata (full text inlined)", "License (text)"

    return "", "absent"


def python_dependencies() -> dict:
    """Every installed distribution in the running interpreter."""
    from importlib import metadata as importlib_metadata

    packages: list[dict] = []
    seen: set[str] = set()
    for dist in importlib_metadata.distributions():
        try:
            name = dist.metadata["Name"]
        except Exception:                                  # noqa: BLE001
            name = None
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        license_text, source = _license_of(dist)
        packages.append({
            "name": name,
            "version": getattr(dist, "version", None),
            "license": license_text or None,
            "license_source": source,
            "classification": _classify(license_text),
        })
    packages.sort(key=lambda item: item["name"].lower())

    counts: dict[str, int] = {}
    for package in packages:
        counts[package["classification"]] = \
            counts.get(package["classification"], 0) + 1

    return {
        "interpreter": sys.version.split()[0],
        "count": len(packages),
        "by_classification": counts,
        "needs_review": [p["name"] for p in packages
                         if p["classification"] == "needs_review"],
        "reciprocal": [{"name": p["name"], "license": p["license"]}
                       for p in packages
                       if p["classification"] == "reciprocal"],
        "packages": packages,
    }


def processing_engines() -> dict:
    """The engines that actually touch a document, measured not declared.

    These are the entries a lock file cannot give. An OCR engine and a font
    are what turn a scan into text; if either is missing or is a different
    build than last time, extraction results change and the inventory should
    say so before anyone wonders why.
    """
    engines: list[dict] = []

    # --- OCR ---------------------------------------------------------
    ocr: dict = {"kind": "ocr", "name": "tesseract"}
    try:
        from scaner.modules.ocr import engine as ocr_engine

        binary, _ = ocr_engine._env()
        version = ocr_engine.engine_version()
        # "unavailable" is what engine_version returns when the binary cannot
        # be run at all, and "unknown" when it ran but said nothing. Neither
        # is a resolved engine, and neither should be reported as one.
        usable = version not in ("unavailable", "unknown", "", None)
        ocr.update({
            "resolved": usable,
            # Only the file name: the full path can disclose the owner's
            # directory layout, and the name is what identifies the build.
            "executable": os.path.basename(str(binary)) if binary else None,
            "version": str(version) if usable else None,
            "version_probe": str(version),
            "license": "Apache-2.0",
            "license_source": "upstream project (Tesseract OCR)",
            "classification": "permissive",
            "state": "runtime_verified" if usable else "not_resolved",
        })
    except Exception as exc:                               # noqa: BLE001
        ocr.update({"resolved": False, "state": "not_resolved",
                    "detail": type(exc).__name__})
    engines.append(ocr)

    # --- Complex-script font -----------------------------------------
    font: dict = {"kind": "font", "name": "bengali-capable TrueType font",
                  "used_for": "searchable-PDF text layer (C14)"}
    try:
        from scaner.modules.pdf.router import _bengali_font_candidates

        candidates = _bengali_font_candidates()
        present = [c for c in candidates if c.exists()]
        font.update({
            "candidates": len(candidates),
            "resolved": bool(present),
            "file": present[0].name if present else None,
            "override_env": "SCANER_BENGALI_FONT",
            "license": None,
            "license_source": "system font, not redistributed by SCANER",
            "classification": "needs_review",
            "state": "runtime_verified" if present else "not_resolved",
            "note": ("Resolved from the operating system. SCANER does not "
                     "redistribute it; a packaged build that bundles a font "
                     "must record that font's own licence here."),
        })
    except Exception as exc:                               # noqa: BLE001
        font.update({"resolved": False, "state": "not_resolved",
                     "detail": type(exc).__name__})
    engines.append(font)

    # --- Database cipher ----------------------------------------------
    cipher: dict = {"kind": "database", "name": "sqlcipher3"}
    try:
        import sqlcipher3  # noqa: F401

        cipher.update({"resolved": True, "state": "runtime_verified",
                       "license": "BSD-3-Clause (SQLCipher community edition)",
                       "license_source": "upstream project",
                       "classification": "permissive"})
    except Exception:                                      # noqa: BLE001
        cipher.update({"resolved": False, "state": "not_resolved",
                       "detail": "sqlcipher3 is not importable in this "
                                 "interpreter; encrypted storage is "
                                 "unavailable here."})
    engines.append(cipher)

    return {"count": len(engines),
            "resolved": sum(1 for e in engines if e.get("resolved")),
            "engines": engines}


def extension_points() -> dict:
    """What a future engine or schema can be plugged into.

    C40 is "extensibility and model policy", so the inventory also records
    where extension is actually possible today. Each entry is checked, not
    asserted: an extension point named here but absent from the code is the
    kind of claim this audit exists to prevent.
    """
    points: list[dict] = []

    def record(name: str, module: str, attribute: str, description: str):
        available = False
        detail = ""
        try:
            import importlib

            target = importlib.import_module(module)
            available = hasattr(target, attribute)
            if not available:
                detail = f"{attribute} not present in {module}"
        except Exception as exc:                           # noqa: BLE001
            detail = f"{type(exc).__name__} importing {module}"
        points.append({"name": name, "module": module,
                       "attribute": attribute,
                       "description": description,
                       "available": available,
                       "detail": detail})

    record("OCR engine interface", "scaner.modules.ocr.engine", "run_ocr",
           "A replacement OCR engine implements this call; results record "
           "the engine name and version used.")
    record("Extraction schema registry", "scaner.modules.extraction.engine",
           "BUILTIN_SCHEMAS",
           "Document schemas are registered here; adding one does not touch "
           "the extraction pipeline.")
    record("Key provider interface", "scaner.core.crypto",
           "OSKeystoreProvider",
           "Key material resolution is behind a provider interface, so a "
           "hardware or enterprise store can be added without changing "
           "callers.")
    record("Job handler table", "scaner.modules.jobs.worker", "HANDLERS",
           "A new background operation registers a handler here.")

    return {"count": len(points),
            "available": sum(1 for p in points if p["available"]),
            "points": points}


def build_inventory() -> dict:
    """The whole inventory, measured at call time."""
    import datetime as _dt

    from scaner import __version__

    dependencies = python_dependencies()
    engines = processing_engines()
    points = extension_points()

    return {
        "application_version": __version__,
        "measured_at": _dt.datetime.now(_dt.UTC).isoformat(),
        "platform": {"system": platform.system(),
                     "release": platform.release(),
                     "python": sys.version.split()[0]},
        "python_dependencies": dependencies,
        "processing_engines": engines,
        "extension_points": points,
        "review": {
            "needs_review_count": len(dependencies["needs_review"])
            + sum(1 for e in engines["engines"]
                  if e.get("classification") == "needs_review"),
            "reciprocal_count": len(dependencies["reciprocal"]),
            "note": ("Licence strings are read from each distribution's own "
                     "metadata and are not a legal determination. "
                     "Classification groups the output for review only. "
                     "DEC-14 IP and licence review remains an external "
                     "release gate."),
        },
    }
