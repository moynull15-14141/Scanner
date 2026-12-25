#!/usr/bin/env python3
"""SCANER-PH-02.04 identity-document field extraction feasibility spike.

Generic, visibly marked, fictitious, non-replica synthetic passport-like and
NID-like layouts only. Exploratory ICAO TD3 MRZ parser with check-digit
validation, visual-field extraction, MRZ/visual consistency checks, and
Bangla/English NID field extraction. A valid MRZ checksum is never treated
as proof of document authenticity.
"""
import csv
import json
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ocr_spike import (ROOT, degrade, draw_line, has_bengali, levenshtein,
                       normalize, parse_tsv, sha256, TESS_BIN, TESS_ROOT, TESSDATA)

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FIX_DIR = ROOT / "fixtures" / "identity-synthetic"
GT_DIR = ROOT / "fixtures" / "ground-truth"
RES_DIR = ROOT / "results" / "identity"
OUT_DIR = RES_DIR / "outputs"
PREVIEW_DIR = RES_DIR / "previews"
for d in (FIX_DIR, GT_DIR, RES_DIR, OUT_DIR, PREVIEW_DIR):
    d.mkdir(parents=True, exist_ok=True)

W, H = 1240, 1754
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7,
          "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
          "জানুয়ারি": 1, "ফেব্রুয়ারি": 2, "মার্চ": 3, "এপ্রিল": 4, "মে": 5,
          "জুন": 6, "জুলাই": 7, "আগস্ট": 8, "সেপ্টেম্বর": 9, "অক্টোবর": 10,
          "নভেম্বর": 11, "ডিসেম্বর": 12}
NATIONALITY = {"BGD": "Bangladeshi"}


def to_latin_digits(s):
    return s.translate(BN_DIGITS)


# ---------------- MRZ (ICAO TD3) ----------------
def mrz_char_value(ch):
    if ch.isdigit():
        return int(ch)
    if "A" <= ch <= "Z":
        return ord(ch) - 55
    if ch == "<":
        return 0
    raise ValueError(f"invalid MRZ character: {ch!r}")


def check_digit(data):
    weights = (7, 3, 1)
    return str(sum(mrz_char_value(c) * weights[i % 3] for i, c in enumerate(data)) % 10)


def build_mrz(surname="CHOWDHURY", given="ARIF", doc_number="SYN000142",
              issuing="BGD", nationality="BGD", dob="900115", sex="M",
              expiry="320114", personal="0123456789"):
    name = f"{surname}<<{given}".ljust(39, "<")[:39]
    line1 = f"P<{issuing}{name}"
    personal14 = personal.ljust(14, "<")[:14]
    body = (doc_number + check_digit(doc_number) + nationality + dob +
            check_digit(dob) + sex + expiry + check_digit(expiry) +
            personal14 + check_digit(personal14))
    composite_src = body[0:10] + body[13:20] + body[21:43]
    line2 = body + check_digit(composite_src)
    assert len(line1) == 44 and len(line2) == 44, (line1, line2)
    return line1, line2


def parse_mrz(line1_raw, line2_raw):
    """Parse TD3 MRZ. Returns fields, validations, failures, review flags."""
    failures, validations, flags = [], [], []
    line1 = re.sub(r"\s+", "", (line1_raw or "")).upper()
    line2 = re.sub(r"\s+", "", (line2_raw or "")).upper()
    result = {"raw_line1": line1_raw, "raw_line2": line2_raw,
              "cleaned_line1": line1, "cleaned_line2": line2,
              "fields": {}, "validations": validations,
              "failures": failures, "review_flags": flags,
              "authenticity_note": "Checksum validity is not proof of document authenticity."}
    for name, line in (("line1", line1), ("line2", line2)):
        if len(line) != 44:
            failures.append(f"{name}_length_{len(line)}_expected_44")
        bad = sorted(set(re.sub(r"[A-Z0-9<]", "", line)))
        if bad:
            failures.append(f"{name}_invalid_characters:{''.join(bad)}")
    if failures:
        flags.append("mrz_malformed_needs_review")
        return result

    def validate(label, data, digit):
        try:
            expected = check_digit(data)
        except ValueError as e:
            validations.append({"check": label, "status": "invalid",
                                "detail": str(e)})
            failures.append(f"{label}_uncomputable")
            return False
        ok = expected == digit
        validations.append({"check": label, "status": "valid" if ok else "invalid",
                            "expected_digit": expected, "actual_digit": digit})
        if not ok:
            failures.append(f"{label}_check_digit_invalid")
        return ok

    name_field = line1[5:44]
    parts = name_field.split("<<")
    surname = parts[0].replace("<", " ").strip()
    given = (parts[1].replace("<", " ").strip() if len(parts) > 1 else "")
    dob_raw, expiry_raw = line2[13:19], line2[21:27]

    def mrz_date(raw, label):
        if not raw.isdigit():
            failures.append(f"{label}_not_numeric:{raw}")
            return None
        yy, mm, dd = int(raw[0:2]), int(raw[2:4]), int(raw[4:6])
        if not (1 <= mm <= 12 and 1 <= dd <= 31):
            failures.append(f"{label}_invalid_calendar_value:{raw}")
            return None
        flags.append(f"{label}_century_ambiguity:YY={yy:02d} could be 19{yy:02d} or 20{yy:02d}")
        return {"raw_yymmdd": raw, "month": mm, "day": dd,
                "candidate_years": [1900 + yy, 2000 + yy]}

    result["fields"] = {
        "document_type": line1[0:2].replace("<", ""),
        "issuing_country": line1[2:5],
        "surname": surname, "given_names": given,
        "document_number": line2[0:9].replace("<", ""),
        "nationality": line2[10:13],
        "date_of_birth": mrz_date(dob_raw, "date_of_birth"),
        "sex": line2[20],
        "date_of_expiry": mrz_date(expiry_raw, "date_of_expiry"),
        "personal_number": line2[28:42].replace("<", ""),
    }
    validate("document_number", line2[0:9], line2[9])
    validate("date_of_birth", dob_raw, line2[19])
    validate("date_of_expiry", expiry_raw, line2[27])
    validate("personal_number", line2[28:42], line2[42])
    validate("composite", line2[0:10] + line2[13:20] + line2[21:43], line2[43])
    if failures:
        flags.append("mrz_validation_failed_needs_review")
    result["checksum_all_valid"] = all(v["status"] == "valid" for v in validations)
    return result


def parser_unit_tests():
    l1, l2 = build_mrz()
    bad_doc = l2[:9] + ("0" if l2[9] != "0" else "1") + l2[10:]
    cases = [
        ("valid_mrz", l1, l2, True),
        ("corrupted_document_check_digit", l1, bad_doc, False),
        ("corrupted_composite_digit", l1,
         l2[:43] + ("0" if l2[43] != "0" else "1"), False),
        ("short_line", l1[:40], l2, False),
        ("invalid_character", l1, l2[:13] + "O" + l2[14:], False),
        ("invalid_dob_month", None, None, False),  # built below
        ("empty_input", "", "", False),
    ]
    l1b, l2b = build_mrz(dob="901315")
    cases[5] = ("invalid_dob_month", l1b, l2b, False)
    out = []
    for name, a, b, expect_valid in cases:
        r = parse_mrz(a, b)
        got_valid = not r["failures"]
        out.append({"case": name, "expected_valid": expect_valid,
                    "parser_valid": got_valid,
                    "correct": got_valid == expect_valid,
                    "failures": r["failures"],
                    "validations": r["validations"]})
    return out


# ---------------- field schema / representation ----------------
FIELD_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "SCANER structured field v2 (proposed, document-agnostic; "
             "PH-02.04A candidate/resolved separation)",
    "type": "object",
    "description": "Raw extraction candidates are separate from the final "
                   "resolved field. Conflicting, invalid, or century-ambiguous "
                   "identity values are never auto-resolved: resolved value is "
                   "null with alternatives preserved. Machine validation is "
                   "distinct from explicit human verification; critical identity "
                   "fields are not autofill-eligible until human-verified.",
    "required": ["field_id", "candidates", "resolved"],
    "properties": {
        "candidates": {"type": "array", "description": "Raw extraction candidates "
                       "(visual OCR, MRZ parser, manual), each with raw_text, "
                       "normalized_value, alternatives, source, region_status, "
                       "confidence, validation, review_status."},
        "resolved": {"type": "object",
                     "required": ["normalized_value", "review_status",
                                  "machine_validation", "human_verified",
                                  "autofill_eligible", "alternatives"],
                     "properties": {
                         "normalized_value": {"description": "Final value or null "
                                              "when abstaining."},
                         "review_status": {"enum": ["accepted", "needs_review",
                                                    "missing", "conflict",
                                                    "invalid", "ambiguous"]},
                         "machine_validation": {"type": "object"},
                         "human_verified": {"type": "boolean"},
                         "autofill_eligible": {"type": "boolean"},
                         "alternatives": {"type": "array"},
                         "resolution_basis": {"type": "string"}}},
    },
    "candidate_properties": {
        "field_id": {"type": "string", "examples": ["person.surname", "document.number",
                                                   "person.date_of_birth"]},
        "label": {"type": ["string", "null"]},
        "raw_text": {"type": ["string", "null"],
                     "description": "Exactly as read; never silently corrected."},
        "normalized_value": {"description": "Typed normalized value or null when "
                                            "missing/ambiguous/conflicting. Identifiers "
                                            "stay strings to preserve leading zeros."},
        "value_type": {"enum": ["string", "identifier", "date", "name", "code",
                                "address", "sex"]},
        "alternatives": {"type": "array",
                         "description": "Conflicting/ambiguous candidate values."},
        "source": {"type": "object",
                   "properties": {
                       "document_type": {"type": "string"},
                       "extraction_method": {"enum": ["mrz_parser", "ocr_label",
                                                      "manual", "derived"]},
                       "ocr_config": {"type": ["string", "null"]},
                       "region": {"type": ["object", "null"],
                                  "properties": {"x": {"type": "number"},
                                                 "y": {"type": "number"},
                                                 "width": {"type": "number"},
                                                 "height": {"type": "number"},
                                                 "page": {"type": "integer"}}}}},
        "confidence": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
        "validation": {"type": "array", "items": {"type": "object",
                       "properties": {"rule": {"type": "string"},
                                      "status": {"enum": ["valid", "invalid",
                                                          "warning", "unverifiable"]},
                                      "detail": {"type": "string"}}}},
        "review_status": {"enum": ["accepted", "needs_review", "missing",
                                   "conflict", "invalid", "ambiguous"]},
    },
}


def make_field(field_id, raw, normalized, value_type, method, doc_type,
               confidence=None, region=None, ocr_config=None,
               validation=None, review="accepted", label=None, alternatives=None):
    return {"field_id": field_id, "label": label, "raw_text": raw,
            "normalized_value": normalized, "value_type": value_type,
            "alternatives": alternatives or [],
            "source": {"document_type": doc_type, "extraction_method": method,
                       "ocr_config": ocr_config, "region": region},
            "confidence": confidence, "validation": validation or [],
            "review_status": review}


# ---------------- safe field resolution (PH-02.04A) ----------------
CRITICAL_FIELDS = {"name", "surname", "given_names", "date_of_birth",
                   "document_number", "nid_number"}


def _resolved(field_id, value, status, basis, alternatives, machine_status):
    critical = field_id in CRITICAL_FIELDS
    human_verified = False  # no human verification occurs in this spike
    return {"normalized_value": value, "review_status": status,
            "machine_validation": {"status": machine_status, "basis": basis},
            "human_verified": human_verified,
            "autofill_eligible": bool(status == "accepted" and
                                      (not critical or human_verified)),
            "alternatives": alternatives, "resolution_basis": basis}


def visual_candidate(field, region_trusted=False):
    """Candidate from a visual OCR field; partial first-token regions from
    PH-02.04 are not presented as full value regions."""
    region = field.get("source", {}).get("region")
    return {"source": "visual_ocr", "raw_text": field.get("raw_text"),
            "normalized_value": field.get("normalized_value"),
            "alternatives": field.get("alternatives") or [],
            "confidence": field.get("confidence"),
            "region": region if region_trusted else None,
            "region_status": ("full_value_union" if region_trusted and region
                              else "unverified_partial_first_token_only"
                              if region else "none"),
            "region_first_token_only": None if region_trusted else region,
            "validation": field.get("validation") or [],
            "review_status": field.get("review_status")}


def mrz_candidate(field_id, mrz_result, mrz_region=None):
    mf = (mrz_result or {}).get("fields") or {}
    if field_id not in mf:
        return None
    raw_val = mf[field_id]
    checksum_valid = bool(mrz_result.get("checksum_all_valid"))
    validation = [{"rule": "mrz_checksum", "status": "valid" if checksum_valid else "invalid",
                   "detail": "all TD3 check digits" if checksum_valid
                   else f"failures: {mrz_result.get('failures')}"}]
    if field_id in ("date_of_birth", "date_of_expiry"):
        if not raw_val:
            return {"source": "mrz_parser", "raw_text": None,
                    "normalized_value": None, "alternatives": [],
                    "confidence": None, "region": None,
                    "region_status": "mrz_zone_only", "mrz_zone_region": mrz_region,
                    "validation": validation, "review_status": "invalid"}
        alternatives = [f"{y}-{raw_val['month']:02d}-{raw_val['day']:02d}"
                        for y in raw_val["candidate_years"]]
        return {"source": "mrz_parser", "raw_text": raw_val["raw_yymmdd"],
                "normalized_value": None,  # century-ambiguous: never guessed
                "alternatives": alternatives, "confidence": None,
                "region": None, "region_status": "mrz_zone_only",
                "mrz_zone_region": mrz_region, "validation": validation,
                "review_status": "ambiguous"}
    return {"source": "mrz_parser", "raw_text": raw_val,
            "normalized_value": raw_val, "alternatives": [],
            "confidence": None, "region": None,
            "region_status": "mrz_zone_only", "mrz_zone_region": mrz_region,
            "validation": validation,
            "review_status": "accepted" if checksum_valid else "invalid"}


def resolve_passport_fields(fields, mrz_result, checks, mrz_region=None, region_trusted=False):
    """Return {field_id: {candidates, resolved}}. Abstains (null) on invalid
    checksum, visual/MRZ conflict, missing visual corroboration, or
    unresolved century ambiguity."""
    check_by_field = {c["field"]: c for c in checks}
    checksum_valid = bool(mrz_result and mrz_result.get("checksum_all_valid"))
    out = {}
    for field_id, field in fields.items():
        candidates = [visual_candidate(field, region_trusted)]
        mc = mrz_candidate(field_id, mrz_result, mrz_region)
        if mc:
            candidates.append(mc)
        alternatives = []
        for c in candidates:
            if c["normalized_value"] is not None:
                alternatives.append({"source": c["source"],
                                     "value": c["normalized_value"]})
            alternatives += [{"source": c["source"], "value": a}
                             for a in c["alternatives"]]
        status = check_by_field.get(field_id, {}).get("status")
        if not checksum_valid:
            resolved = _resolved(field_id, None, "invalid",
                                 "invalid MRZ checksum: no accepted final field",
                                 alternatives, "invalid")
        elif status == "conflict":
            resolved = _resolved(field_id, None, "conflict",
                                 "visual/MRZ conflict: not auto-resolved",
                                 alternatives, "conflict")
        elif status == "unverifiable":
            resolved = _resolved(
                field_id, None,
                "ambiguous" if field_id in ("date_of_birth", "date_of_expiry")
                else "needs_review",
                "missing visual corroboration / unresolved century ambiguity",
                alternatives, "unverifiable")
        elif status in ("match", "match_with_century_note"):
            # Explicit visual value corroborated by checksum-valid MRZ.
            # For dates the full visual date resolves the century; the MRZ
            # candidate alone remains century-ambiguous.
            resolved = _resolved(field_id, field.get("normalized_value"), "accepted",
                                 "visual and checksum-valid MRZ agree",
                                 alternatives, "valid")
        else:
            resolved = _resolved(field_id, None, "needs_review",
                                 f"no corroborating consistency check ({status})",
                                 alternatives, "unverifiable")
        out[field_id] = {"candidates": candidates, "resolved": resolved}
    return out


def resolve_nid_fields(fields, region_trusted=False):
    out = {}
    for field_id, field in fields.items():
        candidates = [visual_candidate(field, region_trusted)]
        alternatives = ([{"source": "visual_ocr", "value": field["normalized_value"]}]
                        if field.get("normalized_value") is not None else []) + \
            [{"source": "visual_ocr", "value": a}
             for a in (field.get("alternatives") or [])]
        review = field.get("review_status")
        if review == "accepted" and field.get("normalized_value") is not None:
            resolved = _resolved(field_id, field["normalized_value"], "accepted",
                                 "single visual candidate, machine-validated only",
                                 alternatives, "valid")
        else:
            resolved = _resolved(field_id, None, review or "needs_review",
                                 f"candidate status {review}: abstaining",
                                 alternatives, "unverifiable")
        out[field_id] = {"candidates": candidates, "resolved": resolved}
    return out


# ---------------- rendering ----------------
def banner(dr, width=W):
    draw_line(dr, width // 2 - 330, 60, "SYNTHETIC TEST DOCUMENT", 44,
              bold=True, fill=(160, 30, 30))


def render_passport(visual_lines, mrz_lines):
    img = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([28, 28, W - 29, H - 29], outline=(40, 40, 40), width=4)
    banner(dr)
    draw_line(dr, 110, 190, "GENERIC PASSPORT-LIKE LAYOUT (NON-REPLICA)", 36, bold=True)
    y = 320
    for line in visual_lines:
        draw_line(dr, 110, y, line, 44)
        y += 92
    dr.line([(70, H - 430), (W - 70, H - 430)], fill=(120, 120, 120), width=3)
    mono = ImageFont.truetype(MONO, 38)
    for row, line in enumerate(mrz_lines):
        for i, ch in enumerate(line):
            dr.text((80 + i * 24, H - 370 + row * 72), ch, font=mono,
                    fill=(10, 10, 10))
    draw_line(dr, 330, H - 170, "Fictitious synthetic content", 30, fill=(90, 90, 90))
    return img


def render_nid(lines):
    img = Image.new("RGB", (W, 1050), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([28, 28, W - 29, 1021], outline=(40, 40, 40), width=4)
    banner(dr)
    draw_line(dr, 110, 170, "GENERIC NID-LIKE LAYOUT (NON-REPLICA)", 34, bold=True)
    y = 290
    for line in lines:
        draw_line(dr, 110, y, line, 42)
        y += 86
    draw_line(dr, 330, 940, "Fictitious synthetic content", 30, fill=(90, 90, 90))
    return img


PASSPORT_VISUAL = [
    "Surname: CHOWDHURY",
    "Given Names: ARIF",
    "Passport No: SYN000142",
    "Date of Birth: 15 JAN 1990",
    "Date of Expiry: 14 JAN 2032",
    "Nationality: Bangladeshi",
    "Sex: Male",
]
NID_EN = [
    "Name: Arif Chowdhury",
    "Father: Abdul Karim",
    "Mother: Fatema Begum",
    "Date of Birth: 15 Jan 1990",
    "NID No: 0123456789",
    "Address: House 12, Road 5, Dhaka",
]
NID_BN = [
    "নাম: আরিফ চৌধুরী",
    "পিতা: আব্দুল করিম",
    "মাতা: ফাতেমা বেগম",
    "জন্ম তারিখ: ১৫ জানুয়ারি ১৯৯০",
    "এনআইডি নম্বর: ০১২৩৪৫৬৭৮৯",
    "ঠিকানা: বাড়ি ১২, সড়ক ৫, ঢাকা",
]
EXPECTED_PASSPORT = {"surname": "CHOWDHURY", "given_names": "ARIF",
                     "document_number": "SYN000142", "date_of_birth": "1990-01-15",
                     "date_of_expiry": "2032-01-14", "nationality": "BGD", "sex": "M"}
EXPECTED_NID_EN = {"name": "Arif Chowdhury", "father": "Abdul Karim",
                   "mother": "Fatema Begum", "date_of_birth": "1990-01-15",
                   "nid_number": "0123456789",
                   "address": "House 12, Road 5, Dhaka"}
EXPECTED_NID_BN = {"name": "আরিফ চৌধুরী", "father": "আব্দুল করিম",
                   "mother": "ফাতেমা বেগম", "date_of_birth": "1990-01-15",
                   "nid_number": "0123456789",
                   "address": "বাড়ি ১২, সড়ক ৫, ঢাকা"}


def fixture_specs():
    l1, l2 = build_mrz()
    bad_check = l2[:9] + ("0" if l2[9] != "0" else "1") + l2[10:]
    corrupt_char = l2[:13] + "O" + l2[14:]
    conflict_visual = [v.replace("CHOWDHURY", "CHOWDHURI").replace("15 JAN", "16 JAN")
                       for v in PASSPORT_VISUAL]
    missing_visual = [v for v in PASSPORT_VISUAL if not v.startswith("Date of Expiry")]
    nid_missing = [v for v in NID_EN if not v.startswith("Father")]
    nid_conflict = NID_EN + ["Date of Birth: 16 Jan 1990"]
    nid_ambiguous = [v.replace("15 Jan 1990", "03/04/1990") for v in NID_EN]
    return [
        ("01_passport_clean", "passport", "clean", PASSPORT_VISUAL, (l1, l2),
         EXPECTED_PASSPORT, []),
        ("02_passport_degraded", "passport", "blur_noise", PASSPORT_VISUAL, (l1, l2),
         EXPECTED_PASSPORT, []),
        ("03_passport_bad_checksum", "passport", "clean", PASSPORT_VISUAL, (l1, bad_check),
         EXPECTED_PASSPORT, ["checksum_invalid"]),
        ("04_passport_conflict", "passport", "clean", conflict_visual, (l1, l2),
         EXPECTED_PASSPORT, ["visual_mrz_conflict"]),
        ("05_passport_missing_visual_field", "passport", "clean", missing_visual, (l1, l2),
         EXPECTED_PASSPORT, ["visual_field_missing"]),
        ("06_passport_mrz_corrupt_char", "passport", "clean", PASSPORT_VISUAL,
         (l1, corrupt_char), EXPECTED_PASSPORT, ["mrz_validation_failed"]),
        ("07_nid_english_clean", "nid_en", "clean", NID_EN, None, EXPECTED_NID_EN, []),
        ("08_nid_bangla_clean", "nid_bn", "clean", NID_BN, None, EXPECTED_NID_BN, []),
        ("09_nid_bangla_degraded", "nid_bn", "jpeg_blur", NID_BN, None,
         EXPECTED_NID_BN, []),
        ("10_nid_english_missing_field", "nid_en", "clean", nid_missing, None,
         {**EXPECTED_NID_EN, "father": None}, ["field_missing"]),
        ("11_nid_english_conflict", "nid_en", "clean", nid_conflict, None,
         EXPECTED_NID_EN, ["field_conflict"]),
        ("12_nid_ambiguous_date", "nid_en", "clean", nid_ambiguous, None,
         {**EXPECTED_NID_EN, "date_of_birth": None}, ["date_ambiguous"]),
    ]


def generate():
    specs = []
    for fid, kind, variant, lines, mrz, expected, expected_flags in fixture_specs():
        img = render_passport(lines, mrz) if kind == "passport" else render_nid(lines)
        if variant != "clean":
            img = degrade(img, variant, seed=abs(hash(fid)) % 10000)
        path = FIX_DIR / f"{fid}.png"
        img.save(path, dpi=(300, 300))
        generic = ("GENERIC PASSPORT-LIKE LAYOUT (NON-REPLICA)" if kind == "passport"
                   else "GENERIC NID-LIKE LAYOUT (NON-REPLICA)")
        gt_lines = ["SYNTHETIC TEST DOCUMENT", generic] + lines + \
            (list(mrz) if mrz else []) + ["Fictitious synthetic content"]
        specs.append({"id": fid, "kind": kind, "variant": variant,
                      "file": f"fixtures/identity-synthetic/{fid}.png",
                      "ground_truth_text": "\n".join(gt_lines),
                      "ground_truth_mrz": list(mrz) if mrz else None,
                      "expected_fields": expected,
                      "expected_flags": expected_flags,
                      "sha256": sha256(path)})
    (GT_DIR / "identity_ground_truth.json").write_text(
        json.dumps({"fixtures": specs}, indent=2, ensure_ascii=False), encoding="utf-8")
    return specs


# ---------------- OCR ----------------
def run_tesseract_cfg(image_path, lang, psm="6", whitelist=None):
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(TESS_ROOT / "usr" / "lib" / "x86_64-linux-gnu")
    env["TESSDATA_PREFIX"] = str(TESSDATA)
    env["OMP_THREAD_LIMIT"] = "2"
    cmd = [str(TESS_BIN), str(image_path), "stdout", "-l", lang,
           "--psm", psm, "--dpi", "300"]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    cmd += ["tsv"]
    tmp_out = ROOT / "tmp" / f"identity_{os.getpid()}.tsv"
    t0 = time.perf_counter()
    with open(tmp_out, "wb") as fh:
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.PIPE, env=env)
        _, status, rusage = os.wait4(proc.pid, 0)
        proc.stderr.read()
    return {"tsv": tmp_out.read_text(encoding="utf-8", errors="replace"),
            "seconds": time.perf_counter() - t0,
            "peak_rss_mb": round(rusage.ru_maxrss / 1024, 1)}


def word_region(words, value):
    """Union bbox of the full value token sequence on one OCR line.

    PH-02.04A correction: the previous first-token-only box was a misleading
    partial region. If the full sequence is not found in order on one line,
    return no region rather than a wrong association.
    """
    if not value:
        return None, None
    tokens = [t.strip(",") for t in str(value).split() if t.strip(",")]
    if not tokens:
        return None, None
    for i in range(len(words) - len(tokens) + 1):
        seq = words[i:i + len(tokens)]
        if all(tokens[j] in seq[j]["text"].strip(",") or
               seq[j]["text"].strip(",") in tokens[j] for j in range(len(tokens))) \
                and max(w["top"] for w in seq) - min(w["top"] for w in seq) <= 30:
            x0 = min(w["left"] for w in seq)
            y0 = min(w["top"] for w in seq)
            x1 = max(w["left"] + w["width"] for w in seq)
            y1 = max(w["top"] + w["height"] for w in seq)
            return {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                    "page": 1}, round(statistics.mean(w["conf"] for w in seq), 1)
    return None, None


def parse_date_value(raw):
    """Return (iso_or_None, status, alternatives)."""
    s = to_latin_digits(raw.strip())
    m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a <= 12 and b <= 12 and a != b:
            return None, "ambiguous", [f"{y}-{b:02d}-{a:02d} (DD/MM/YYYY)",
                                       f"{y}-{a:02d}-{b:02d} (MM/DD/YYYY)"]
        return f"{y}-{b:02d}-{a:02d}", "accepted", []
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3,9}|[\u0980-\u09ff]+)\s+(\d{4})$", s)
    if m:
        mon = MONTHS.get(m.group(2).upper()) or MONTHS.get(m.group(2))
        if mon:
            return f"{int(m.group(3))}-{mon:02d}-{int(m.group(1)):02d}", "accepted", []
    return None, "invalid", []


LABELS = {
    "surname": ["Surname"], "given_names": ["Given Names"],
    "document_number": ["Passport No", "Passport Number"],
    "date_of_expiry": ["Date of Expiry", "Expiry"],
    "nationality": ["Nationality"], "sex": ["Sex"],
    "name": ["Name", "নাম"], "father": ["Father", "পিতা"],
    "mother": ["Mother", "মাতা"],
    "date_of_birth": ["Date of Birth", "জন্ম তারিখ"],
    "nid_number": ["NID No", "এনআইডি নম্বর"],
    "address": ["Address", "ঠিকানা"],
}


def extract_label_fields(text, words, wanted, doc_type, ocr_config):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    fields, flags = {}, []
    for key in wanted:
        values = []
        for line in lines:
            for label in LABELS[key]:
                m = re.match(rf"{re.escape(label)}\s*[:：]\s*(.+)$", line)
                if m:
                    values.append(m.group(1).strip())
                    break
        region, conf = (word_region(words, values[0]) if values else (None, None))
        if not values:
            fields[key] = make_field(key, None, None, "string", "ocr_label", doc_type,
                                     ocr_config=ocr_config, review="missing",
                                     validation=[{"rule": "presence", "status": "invalid",
                                                  "detail": "label/value not found in OCR text"}])
            flags.append(f"{key}_missing")
            continue
        if len(set(values)) > 1:
            fields[key] = make_field(key, " | ".join(values), None, "string", "ocr_label",
                                     doc_type, confidence=conf, region=region,
                                     ocr_config=ocr_config, review="conflict",
                                     alternatives=values,
                                     validation=[{"rule": "uniqueness", "status": "invalid",
                                                  "detail": "multiple conflicting values"}])
            flags.append(f"{key}_conflict")
            continue
        raw = values[0]
        normalized, vtype, review, validation, alternatives = raw, "string", "accepted", [], []
        if key in ("date_of_birth", "date_of_expiry"):
            normalized, status, alternatives = parse_date_value(raw)
            vtype, review = "date", status
            if status != "accepted":
                flags.append(f"{key}_{status}")
                validation.append({"rule": "date_parse", "status": "warning",
                                   "detail": f"date status: {status}"})
        elif key == "nid_number":
            normalized = re.sub(r"[\s-]", "", to_latin_digits(raw))
            vtype = "identifier"
            validation.append({"rule": "leading_zeros_preserved", "status": "valid",
                               "detail": "identifier kept as string"})
        elif key == "document_number":
            normalized = re.sub(r"\s+", "", raw).upper()
            vtype = "identifier"
        elif key in ("surname", "given_names"):
            normalized = raw.upper()
            vtype = "name"
        elif key == "sex":
            normalized = {"MALE": "M", "FEMALE": "F", "M": "M", "F": "F"}.get(raw.upper(), raw)
            vtype = "sex"
        elif key == "nationality":
            normalized = {v: k for k, v in NATIONALITY.items()}.get(raw, raw)
            vtype = "code"
        fields[key] = make_field(key, raw, normalized, vtype, "ocr_label", doc_type,
                                 confidence=conf, region=region, ocr_config=ocr_config,
                                 validation=validation, review=review,
                                 alternatives=alternatives)
    return fields, flags


def extract_mrz_from_image(img_path, full_words):
    """Locate MRZ-like words, crop that zone, re-OCR with MRZ whitelist."""
    img = cv2.imread(str(img_path))
    h, w = img.shape[:2]
    mrz_words = [x for x in full_words if "<<" in x["text"] or len(x["text"]) >= 25]
    if mrz_words:
        x0 = max(min(x["left"] for x in mrz_words) - 30, 0)
        y0 = max(min(x["top"] for x in mrz_words) - 40, 0)
        x1 = min(max(x["left"] + x["width"] for x in mrz_words) + 30, w)
        y1 = min(max(x["top"] + x["height"] for x in mrz_words) + 90, h)
        method = "ocr_word_located_zone"
    else:
        x0, y0, x1, y1 = 0, int(h * 0.72), w, int(h * 0.92)
        method = "fallback_bottom_zone"
    # Cluster MRZ-like words by vertical position into two line zones and
    # OCR each line strip separately (PSM 7 = single text line).
    clusters = []
    for word in sorted(mrz_words, key=lambda x: x["top"]):
        if clusters and abs(word["top"] - clusters[-1][0]["top"]) <= 30:
            clusters[-1].append(word)
        else:
            clusters.append([word])
    clusters = sorted(clusters, key=lambda c: -sum(x["width"] for x in c))[:2]
    clusters.sort(key=lambda c: min(x["top"] for x in c))
    line_zones = []
    for cluster in clusters:
        zy0 = max(min(x["top"] for x in cluster) - 18, 0)
        zy1 = min(max(x["top"] + x["height"] for x in cluster) + 18, h)
        line_zones.append(img[zy0:zy1, 40:w - 40])
    if len(line_zones) < 2:  # fallback: bottom zone split in half
        crop = img[y0:y1, x0:x1]
        mid = crop.shape[0] // 2
        line_zones = [crop[:mid + 10], crop[mid - 10:]]
    strips, confs, total_s, texts = [], [], 0.0, []
    for strip in line_zones:
        big = cv2.resize(strip, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        big = cv2.copyMakeBorder(big, 24, 24, 24, 24, cv2.BORDER_CONSTANT,
                                 value=(255, 255, 255))
        crop_path = ROOT / "tmp" / f"mrz_crop_{os.getpid()}.png"
        cv2.imwrite(str(crop_path), big)
        run = run_tesseract_cfg(crop_path, "eng", psm="7",
                                whitelist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<")
        text, words = parse_tsv(run["tsv"])
        texts.append(text)
        confs += [x["conf"] for x in words]
        total_s += run["seconds"]
        strips.append(re.sub(r"\s+", "", text).upper())
    return {"line1": strips[0] if strips else "",
            "line2": strips[1] if len(strips) > 1 else "",
            "method": method + "+per_line_psm7_whitelist",
            "region": {"x": int(x0), "y": int(y0), "width": int(x1 - x0),
                       "height": int(y1 - y0), "page": 1},
            "mean_confidence": round(statistics.mean(confs), 1) if confs else None,
            "seconds": round(total_s, 3), "ocr_text": "\n".join(texts)}


def consistency_checks(mrz_fields, visual_fields):
    checks = []

    def cmp(label, mrz_val, visual_key):
        vf = visual_fields.get(visual_key)
        if vf is None or vf["normalized_value"] is None:
            checks.append({"field": label, "status": "unverifiable",
                           "detail": "visual field missing/unparsed",
                           "mrz_value": mrz_val, "visual_value": None})
        elif str(mrz_val).upper() == str(vf["normalized_value"]).upper():
            checks.append({"field": label, "status": "match",
                           "mrz_value": mrz_val, "visual_value": vf["normalized_value"]})
        else:
            checks.append({"field": label, "status": "conflict",
                           "mrz_value": mrz_val, "visual_value": vf["normalized_value"]})

    if not mrz_fields:
        return [{"field": "mrz", "status": "unverifiable",
                 "detail": "MRZ did not parse"}]
    cmp("surname", mrz_fields.get("surname"), "surname")
    cmp("given_names", mrz_fields.get("given_names"), "given_names")
    cmp("document_number", mrz_fields.get("document_number"), "document_number")
    cmp("nationality", mrz_fields.get("nationality"), "nationality")
    cmp("sex", mrz_fields.get("sex"), "sex")
    for key in ("date_of_birth", "date_of_expiry"):
        d = mrz_fields.get(key)
        vf = visual_fields.get(key)
        if not d or vf is None or not vf["normalized_value"]:
            checks.append({"field": key, "status": "unverifiable",
                           "detail": "missing MRZ or visual date"})
            continue
        vy, vm, vd = (int(x) for x in vf["normalized_value"].split("-"))
        if vm == d["month"] and vd == d["day"] and vy in d["candidate_years"]:
            checks.append({"field": key, "status": "match_with_century_note",
                           "detail": f"visual year {vy} resolves MRZ century ambiguity",
                           "mrz_value": d, "visual_value": vf["normalized_value"]})
        else:
            checks.append({"field": key, "status": "conflict",
                           "mrz_value": d, "visual_value": vf["normalized_value"]})
    return checks


def process(spec):
    t0 = time.perf_counter()
    ocr_config = "ben+eng" if spec["kind"] == "nid_bn" else "eng"
    run = run_tesseract_cfg(ROOT / spec["file"], ocr_config)
    text, words = parse_tsv(run["tsv"])
    gt, hyp = normalize(spec["ground_truth_text"]), normalize(text)
    cer = levenshtein(gt, hyp) / max(len(gt), 1)
    wer = levenshtein(gt.split(), hyp.split()) / max(len(gt.split()), 1)
    confs = [w["conf"] for w in words]
    flags, mrz_result, checks, mrz_ocr = [], None, [], None
    if spec["kind"] == "passport":
        wanted = ["surname", "given_names", "document_number", "date_of_birth",
                  "date_of_expiry", "nationality", "sex"]
        fields, fflags = extract_label_fields(text, words, wanted, "passport_like",
                                              ocr_config)
        flags += fflags
        mrz_ocr = extract_mrz_from_image(ROOT / spec["file"], words)
        # Format-aware OCR normalization: Tesseract routinely drops part of
        # the trailing '<' filler run in TD3 line 1. The name field filler
        # carries no information, so pad it back to 44 and flag it; raw OCR
        # lines are preserved in mrz_ocr. Line 2 is never padded.
        mrz_ocr["normalization"] = []
        line1 = mrz_ocr["line1"]
        if line1.startswith("P<") and 20 <= len(line1) < 44 and line1.endswith("<"):
            mrz_ocr["normalization"].append(
                f"line1_trailing_filler_padded_{len(line1)}_to_44")
            flags.append("mrz_line1_filler_padded")
            line1 = line1.ljust(44, "<")
        mrz_ocr["normalized_line1"] = line1
        mrz_ocr["normalized_line2"] = mrz_ocr["line2"]
        mrz_result = parse_mrz(line1, mrz_ocr["line2"])
        checks = consistency_checks(mrz_result["fields"], fields)
        if mrz_result["failures"]:
            flags.append("mrz_validation_failed")
            if any("check_digit" in f for f in mrz_result["failures"]):
                flags.append("checksum_invalid")
        if any(c["status"] == "conflict" for c in checks):
            flags.append("visual_mrz_conflict")
        if any(c["status"] == "unverifiable" for c in checks):
            flags.append("visual_field_missing")
        # PH-02.04A: candidates stay separate from resolved fields; safe
        # resolution abstains on conflict/invalid/century ambiguity.
        visual_e2e = {k: fields[k]["normalized_value"] for k in wanted}
        resolved_fields = resolve_passport_fields(
            fields, mrz_result, checks, mrz_region=mrz_ocr.get("region"),
            region_trusted=True)
        e2e = {k: resolved_fields[k]["resolved"]["normalized_value"] for k in wanted}
    else:
        wanted = ["name", "father", "mother", "date_of_birth", "nid_number", "address"]
        fields, fflags = extract_label_fields(text, words, wanted, "nid_like", ocr_config)
        flags += fflags
        resolved_fields = resolve_nid_fields(fields, region_trusted=True)
        e2e = {k: resolved_fields[k]["resolved"]["normalized_value"] for k in wanted}
        visual_e2e = {k: fields[k]["normalized_value"] for k in wanted}
    expected = spec["expected_fields"]
    field_results, visual_field_results = {}, {}
    for k, exp in expected.items():
        got = e2e.get(k)
        ok = (got == exp) if exp is not None else (got is None)
        field_results[k] = {"expected": exp, "extracted": got, "exact": ok}
        vgot = visual_e2e.get(k)
        vok = (vgot == exp) if exp is not None else (vgot is None)
        visual_field_results[k] = {"expected": exp, "extracted": vgot, "exact": vok}
    elapsed = time.perf_counter() - t0
    out_txt = OUT_DIR / f"{spec['id']}__ocr.txt"
    out_txt.write_text(text + "\n", encoding="utf-8")
    return {"id": spec["id"], "kind": spec["kind"], "variant": spec["variant"],
            "ocr_config": ocr_config, "ocr_cer": round(cer, 4), "ocr_wer": round(wer, 4),
            "ocr_mean_confidence": round(statistics.mean(confs), 1) if confs else None,
            "ocr_text": text, "word_count": len(words),
            "fields": fields, "resolved_fields": resolved_fields, "field_results": field_results,
            "visual_field_results": visual_field_results,
            "visual_fields_exact": sum(v["exact"] for v in visual_field_results.values()),
            "fields_exact": sum(v["exact"] for v in field_results.values()),
            "fields_total": len(field_results),
            "mrz_ocr": mrz_ocr, "mrz_parse": mrz_result,
            "consistency_checks": checks,
            "flags": sorted(set(flags)), "expected_flags": spec["expected_flags"],
            "processing_seconds": round(elapsed, 3),
            "peak_rss_mb": run["peak_rss_mb"],
            "sha256_before": spec["sha256"],
            "sha256_after": sha256(ROOT / spec["file"]),
            "source_unchanged": sha256(ROOT / spec["file"]) == spec["sha256"]}


def contact_sheet(specs, results):
    by_id = {r["id"]: r for r in results}
    rows = ["01_passport_clean", "08_nid_bangla_clean", "04_passport_conflict"]
    thumb_w, panel_w, label_h = 340, 560, 40
    cells = []
    for fid in rows:
        spec = next(s for s in specs if s["id"] == fid)
        res = by_id[fid]
        im = Image.open(ROOT / spec["file"]).convert("RGB")
        th = im.resize((thumb_w, int(im.height * thumb_w / im.width)))
        panel = Image.new("RGB", (panel_w, th.height), (250, 250, 248))
        dr = ImageDraw.Draw(panel)
        draw_line(dr, 14, 8, f"{fid} fields {res['fields_exact']}/{res['fields_total']} "
                  f"CER={res['ocr_cer']}", 21, bold=True, fill=(0, 0, 0))
        y = 52
        for k, v in res["field_results"].items():
            draw_line(dr, 14, y, f"{k}: {v['extracted']}", 23, fill=(20, 20, 20))
            y += 36
        draw_line(dr, 14, y + 8, f"flags: {', '.join(res['flags']) or 'none'}", 21,
                  fill=(160, 30, 30))
        if res["mrz_parse"]:
            draw_line(dr, 14, y + 48, "MRZ checksum valid: "
                      f"{res['mrz_parse'].get('checksum_all_valid')}", 21, fill=(20, 20, 20))
        row = Image.new("RGB", (thumb_w + panel_w + 12, th.height + label_h), (255, 255, 255))
        draw_line(ImageDraw.Draw(row), 8, 6, f"{fid} input (left) / extracted fields (right)",
                  21, bold=True, fill=(0, 0, 0))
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
    unit = parser_unit_tests()
    specs = generate()
    results = [process(s) for s in specs]  # sequential
    for r in results:
        print(r["id"], "CER", r["ocr_cer"], "fields",
              f"{r['fields_exact']}/{r['fields_total']}", f"{r['processing_seconds']}s",
              "flags", r["flags"])
    passport = [r for r in results if r["kind"] == "passport"]
    summary = {
        "fixtures": len(results),
        "parser_unit_tests": {"total": len(unit),
                              "correct": sum(u["correct"] for u in unit)},
        "mean_ocr_cer": round(statistics.mean(r["ocr_cer"] for r in results), 4),
        "mean_ocr_wer": round(statistics.mean(r["ocr_wer"] for r in results), 4),
        "end_to_end_fields_exact": sum(r["fields_exact"] for r in results),
        "end_to_end_fields_total": sum(r["fields_total"] for r in results),
        "visual_only_fields_exact": sum(r["visual_fields_exact"] for r in results),
        "mrz_checksum_all_valid_fixtures": sum(
            1 for r in passport if r["mrz_parse"] and r["mrz_parse"].get("checksum_all_valid")),
        "passport_fixtures": len(passport),
        "mean_processing_seconds": round(
            statistics.mean(r["processing_seconds"] for r in results), 3),
        "all_sources_unchanged": all(r["source_unchanged"] for r in results),
    }
    sheet = contact_sheet(specs, results)
    summary["contact_sheet"] = f"results/identity/previews/{sheet.name}"
    (RES_DIR / "field_schema.json").write_text(
        json.dumps(FIELD_SCHEMA, indent=2, ensure_ascii=False), encoding="utf-8")
    payload = {"batch": "SCANER-PH-02.04", "summary": summary,
               "parser_unit_tests": unit, "results": results,
               "field_schema_file": "results/identity/field_schema.json"}
    (RES_DIR / "results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(RES_DIR / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "kind", "variant", "ocr_config", "ocr_cer", "ocr_wer",
                    "fields_exact", "fields_total", "seconds", "flags",
                    "expected_flags", "mrz_checksum_all_valid"])
        for r in results:
            w.writerow([r["id"], r["kind"], r["variant"], r["ocr_config"], r["ocr_cer"],
                        r["ocr_wer"], r["fields_exact"], r["fields_total"],
                        r["processing_seconds"], ";".join(r["flags"]),
                        ";".join(r["expected_flags"]),
                        r["mrz_parse"].get("checksum_all_valid") if r["mrz_parse"] else ""])
    lines = ["# SCANER-PH-02.04 — Measured Identity Extraction Results", "",
             f"- Parser unit tests correct: {summary['parser_unit_tests']['correct']}/"
             f"{summary['parser_unit_tests']['total']}",
             f"- End-to-end fields exact: {summary['end_to_end_fields_exact']}/"
             f"{summary['end_to_end_fields_total']}",
             f"- Mean OCR CER/WER: {summary['mean_ocr_cer']} / {summary['mean_ocr_wer']}",
             f"- All source files unchanged: {summary['all_sources_unchanged']}", "",
             "| Fixture | Kind | CER | Fields | s | Flags |",
             "|---|---|---:|---|---:|---|"]
    for r in results:
        lines.append(f"| {r['id']} | {r['kind']} | {r['ocr_cer']} | "
                     f"{r['fields_exact']}/{r['fields_total']} | "
                     f"{r['processing_seconds']} | {', '.join(r['flags']) or '-'} |")
    (RES_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("parser unit tests:", [(u["case"], u["correct"], u["failures"]) for u in unit])


if __name__ == "__main__":
    main()
