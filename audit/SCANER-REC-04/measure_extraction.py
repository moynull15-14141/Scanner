"""REC-04 section 5: measure OCR and extraction against fixture ground truth.

§5 requires extraction accuracy to be measured against the synthetic fixtures'
ground truth and the limitations reported. This runs the real engines --
Tesseract, the real classifier, the real candidate extractor, the real MRZ
parser and the real identity resolver -- over all 24 fixtures and compares
what came out against what the fixture says is true.

It measures three different things, and keeping them apart is the point:

1. **OCR character accuracy** against ``ground_truth_text``. This is what the
   engine read.
2. **Field extraction accuracy** against ``expected_fields``, counted three
   ways: resolved and correct, resolved and *wrong*, and left unresolved. A
   wrong resolved value is the serious case -- it is the system claiming to
   know something it has got wrong -- so it is never pooled with "not
   extracted".
3. **Abstention correctness** against ``expected_flags``. Six of the twelve
   identity fixtures are deliberately broken (bad checksum, visual/MRZ
   conflict, missing field, corrupt MRZ character, ambiguous date). For
   those, resolving a value confidently is the failure and abstaining is the
   correct answer.

A high score on (2) obtained by guessing at (3) would be worse than a low
one, which is why this reports them separately and never adds them together.

No network, no writes outside the scratch directory it owns, synthetic
fixtures only.
"""
from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
BACKEND = REPO / "src" / "app" / "backend" / "src"
FIXTURES = REPO / "src" / "feasibility" / "fixtures"
GROUND_TRUTH = FIXTURES / "ground-truth"

sys.path.insert(0, str(BACKEND))

#: The fixtures and the schemas name the same fields differently. Mapping
#: them wrongly reports a product defect that is really the measurement's.
FIELD_ALIASES = {
    "date_of_expiry": "expiry_date",
    "name": "full_name",
    "father": "father_name",
    "mother": "mother_name",
    "nid_number": "document_number",
}

#: Which ground-truth flag each resolver reason answers. A fixture that is
#: meant to be refused must be refused for the right reason, not by accident.
FLAG_REASONS = {
    # Keys are the names the fixtures actually use. Guessing these wrong is
    # how a measurement reports a product defect that is really its own.
    "checksum_invalid": {"mrz_checksum_failed"},
    "mrz_validation_failed": {"mrz_checksum_failed"},
    "visual_mrz_conflict": {"visual_mrz_conflict"},
    "field_conflict": {"visual_mrz_conflict", "conflicting_candidates"},
    "visual_field_missing": {"missing", "invalid_or_ambiguous_candidate",
                             "visual_mrz_conflict"},
    "field_missing": {"missing", "invalid_or_ambiguous_candidate"},
    "date_ambiguous": {"century_ambiguous_or_conflicting_date",
                       "day_month_order_ambiguous",
                       "invalid_or_ambiguous_candidate"},
}


def character_accuracy(expected: str, actual: str) -> float:
    """Similarity of the two texts, whitespace-normalised.

    Not a formal CER: it is a ratio over normalised text, reported as such.
    A real CER needs an alignment library that is not installed here, and
    inventing one would make the number look more authoritative than it is.
    """
    def norm(text: str) -> str:
        return " ".join((text or "").split()).upper()

    return round(difflib.SequenceMatcher(
        None, norm(expected), norm(actual)).ratio(), 4)


def run_ocr_fixtures(language_filter=None) -> dict:
    from scaner.modules.ocr import engine as ocr_engine

    data = json.loads((GROUND_TRUTH / "ocr_ground_truth.json")
                      .read_text(encoding="utf-8"))["fixtures"]
    rows = []
    for fixture in data:
        if language_filter and fixture["language"] not in language_filter:
            continue
        path = REPO / "src" / "feasibility" / fixture["file"]
        if not path.exists():
            rows.append({"id": fixture["id"], "status": "fixture_missing"})
            continue
        language = {"english": "eng", "bangla": "ben",
                    "mixed": "ben+eng"}.get(fixture["language"], "ben+eng")
        try:
            result = ocr_engine.run_ocr(path.read_bytes(), language)
        except Exception as exc:                           # noqa: BLE001
            rows.append({"id": fixture["id"], "status": "ocr_failed",
                         "detail": type(exc).__name__})
            continue
        text = result.get("raw_text", "")
        words = result.get("words", [])
        confidences = [w.get("confidence", 0) for w in words
                       if w.get("confidence") is not None]
        rows.append({
            "id": fixture["id"],
            "language": fixture["language"],
            "variant": fixture["variant"],
            "status": "ocr_ran",
            "similarity": character_accuracy(fixture["ground_truth_text"],
                                             text),
            "words": len(words),
            "mean_confidence": (round(sum(confidences) / len(confidences), 1)
                                if confidences else None),
            "chars_read": len(text.strip()),
            "chars_expected": len(fixture["ground_truth_text"].strip()),
        })
    return {"fixtures": rows}


def run_identity_fixtures() -> dict:
    from scaner.modules.extraction import engine as extraction_engine
    from scaner.modules.identity import engine as identity_engine
    from scaner.modules.ocr import engine as ocr_engine

    data = json.loads((GROUND_TRUTH / "identity_ground_truth.json")
                      .read_text(encoding="utf-8"))["fixtures"]
    rows = []
    for fixture in data:
        path = REPO / "src" / "feasibility" / fixture["file"]
        if not path.exists():
            rows.append({"id": fixture["id"], "status": "fixture_missing"})
            continue

        language = "ben+eng" if "bangla" in fixture["id"] else "eng"
        try:
            ocr = ocr_engine.run_ocr(path.read_bytes(), language)
        except Exception as exc:                           # noqa: BLE001
            rows.append({"id": fixture["id"], "status": "ocr_failed",
                         "detail": type(exc).__name__})
            continue

        text = ocr.get("raw_text", "")
        words = ocr.get("words", [])
        classification = extraction_engine.classify(text)
        document_type = classification["document_type"]
        schema = extraction_engine.BUILTIN_SCHEMAS.get(
            document_type, extraction_engine.BUILTIN_SCHEMAS["generic"])
        candidates = extraction_engine.extract_candidates(words, schema)
        candidate_list = (candidates.get("candidates")
                          if isinstance(candidates, dict) else candidates)
        mrz = identity_engine.detect_mrz(text)
        parsed = identity_engine.parse_td3(mrz) if mrz else None
        resolved = identity_engine.resolve_identity(
            candidate_list or [], parsed, document_type,
            schema_field_ids=[f["id"] for f in schema.get("fields", [])])

        # --- field-by-field comparison --------------------------------
        correct, wrong, unresolved = [], [], []
        for truth_key, truth_value in fixture["expected_fields"].items():
            key = FIELD_ALIASES.get(truth_key, truth_key)
            entry = resolved["fields"].get(key)
            value = entry.get("resolved_value") if entry else None
            if value is None:
                unresolved.append({
                    "field": truth_key,
                    "reasons": (entry or {}).get("reasons", ["not_present"]),
                })
            elif str(value).upper() == str(truth_value).upper():
                correct.append(truth_key)
            else:
                wrong.append({"field": truth_key, "expected": truth_value,
                              "resolved": value})

        # --- abstention on the deliberately broken fixtures -------------
        all_reasons = set()
        for entry in resolved["fields"].values():
            all_reasons.update(entry.get("reasons", []))
        flags_expected = fixture.get("expected_flags") or []
        flags_met, flags_missed = [], []
        for flag in flags_expected:
            wanted = FLAG_REASONS.get(flag, set())
            if wanted & all_reasons:
                flags_met.append(flag)
            else:
                flags_missed.append({"flag": flag,
                                     "reasons_seen": sorted(all_reasons)})

        rows.append({
            "id": fixture["id"],
            "kind": fixture["kind"],
            "variant": fixture["variant"],
            "status": "measured",
            "classified_as": document_type,
            "classification_confidence": classification.get("confidence"),
            "mrz_detected": bool(mrz),
            "checksum_valid": resolved.get("checksum_valid"),
            "authenticity": resolved.get("authenticity"),
            "ocr_similarity": character_accuracy(
                fixture["ground_truth_text"], text),
            "candidates": len(candidate_list or []),
            "fields_expected": len(fixture["expected_fields"]),
            "correct": correct,
            "wrong": wrong,
            "unresolved": unresolved,
            "expected_flags": flags_expected,
            "flags_met": flags_met,
            "flags_missed": flags_missed,
        })
    return {"fixtures": rows}


def summarise(identity: dict, ocr: dict) -> dict:
    measured = [r for r in identity["fixtures"] if r["status"] == "measured"]
    total_fields = sum(r["fields_expected"] for r in measured)
    total_correct = sum(len(r["correct"]) for r in measured)
    total_wrong = sum(len(r["wrong"]) for r in measured)
    total_unresolved = sum(len(r["unresolved"]) for r in measured)

    clean = [r for r in measured if r["variant"] == "clean"]
    clean_fields = sum(r["fields_expected"] for r in clean)
    clean_correct = sum(len(r["correct"]) for r in clean)

    flags_expected = sum(len(r["expected_flags"]) for r in measured)
    flags_met = sum(len(r["flags_met"]) for r in measured)

    ocr_rows = [r for r in ocr["fixtures"] if r["status"] == "ocr_ran"]
    by_language: dict[str, list] = {}
    for row in ocr_rows:
        by_language.setdefault(row["language"], []).append(row["similarity"])

    return {
        "identity": {
            "fixtures_measured": len(measured),
            "fields_expected": total_fields,
            "resolved_correct": total_correct,
            "resolved_wrong": total_wrong,
            "left_unresolved": total_unresolved,
            "correct_rate": (round(total_correct / total_fields, 4)
                             if total_fields else None),
            "wrong_rate": (round(total_wrong / total_fields, 4)
                           if total_fields else None),
            "clean_fixtures_correct_rate": (
                round(clean_correct / clean_fields, 4)
                if clean_fields else None),
        },
        "abstention": {
            "flags_expected": flags_expected,
            "flags_met": flags_met,
            "rate": (round(flags_met / flags_expected, 4)
                     if flags_expected else None),
        },
        "ocr": {
            "fixtures_measured": len(ocr_rows),
            "mean_similarity_by_language": {
                language: round(sum(values) / len(values), 4)
                for language, values in sorted(by_language.items())},
        },
    }


def main() -> int:
    # The fixtures carry Bangla. A cp1252 console cannot encode it, and a
    # crash at the point of printing a finding would hide the finding.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                                      # noqa: BLE001
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true",
                        help="emit the full per-fixture record as JSON")
    parser.add_argument("--i-understand-this-is-synthetic",
                        action="store_true", dest="confirmed")
    args = parser.parse_args()

    if not args.confirmed:
        print("Refusing: pass --i-understand-this-is-synthetic. This runs "
              "the OCR engine over the synthetic fixture set.")
        return 2

    import os
    os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

    print("Measuring OCR over the 12 OCR fixtures ...")
    ocr = run_ocr_fixtures()
    print("Measuring extraction over the 12 identity fixtures ...")
    identity = run_identity_fixtures()
    summary = summarise(identity, ocr)

    if args.json:
        print(json.dumps({"summary": summary, "ocr": ocr,
                          "identity": identity}, indent=2, ensure_ascii=False))
        return 0

    print()
    print("=" * 74)
    print("OCR character similarity against ground_truth_text")
    print("=" * 74)
    print(f"{'fixture':<34}{'lang':<9}{'variant':<11}{'sim':>7}{'words':>7}")
    for row in ocr["fixtures"]:
        if row["status"] != "ocr_ran":
            print(f"{row['id']:<34}{row['status']}")
            continue
        print(f"{row['id']:<34}{row['language']:<9}{row['variant']:<11}"
              f"{row['similarity']:>7.3f}{row['words']:>7}")
    print()
    for language, value in \
            summary["ocr"]["mean_similarity_by_language"].items():
        print(f"  mean similarity, {language:<9}: {value:.3f}")

    print()
    print("=" * 74)
    print("Identity field extraction against expected_fields")
    print("=" * 74)
    print(f"{'fixture':<32}{'type':<17}{'ok':>4}{'wrong':>7}{'unres':>7}"
          f"{'flags':>8}")
    for row in identity["fixtures"]:
        if row["status"] != "measured":
            print(f"{row['id']:<32}{row['status']}")
            continue
        flags = (f"{len(row['flags_met'])}/{len(row['expected_flags'])}"
                 if row["expected_flags"] else "-")
        print(f"{row['id']:<32}{row['classified_as']:<17}"
              f"{len(row['correct']):>4}{len(row['wrong']):>7}"
              f"{len(row['unresolved']):>7}{flags:>8}")

    identity_summary = summary["identity"]
    print()
    print(f"  fields expected      : {identity_summary['fields_expected']}")
    print(f"  resolved correct     : {identity_summary['resolved_correct']}"
          f"  ({identity_summary['correct_rate']})")
    print(f"  resolved WRONG       : {identity_summary['resolved_wrong']}"
          f"  ({identity_summary['wrong_rate']})")
    print(f"  left unresolved      : "
          f"{identity_summary['left_unresolved']}")
    print(f"  clean fixtures only  : "
          f"{identity_summary['clean_fixtures_correct_rate']}")
    print(f"  expected abstentions : "
          f"{summary['abstention']['flags_met']}/"
          f"{summary['abstention']['flags_expected']}"
          f"  ({summary['abstention']['rate']})")

    # Anything the system got confidently wrong is the headline, so it is
    # printed last where it cannot be missed.
    wrong = [(r["id"], w) for r in identity["fixtures"]
             if r["status"] == "measured" for w in r["wrong"]]
    print()
    if wrong:
        print("CONFIDENTLY WRONG VALUES (the serious category):")
        for fixture_id, item in wrong:
            print(f"  {fixture_id}: {item['field']} resolved as "
                  f"{item['resolved']!r}, ground truth {item['expected']!r}")
    else:
        print("No field was resolved to a value that contradicts ground "
              "truth. Unextracted fields were left unresolved, not guessed.")

    missed = [(r["id"], m) for r in identity["fixtures"]
              if r["status"] == "measured" for m in r["flags_missed"]]
    if missed:
        print()
        print("EXPECTED ABSTENTIONS NOT MADE:")
        for fixture_id, item in missed:
            print(f"  {fixture_id}: {item['flag']} -- reasons seen "
                  f"{item['reasons_seen']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
