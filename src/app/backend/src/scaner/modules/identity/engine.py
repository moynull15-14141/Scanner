"""TD3 MRZ + safe identity resolution (PH-02.04/02.04A rules).

MRZ check digits prove format consistency only, never document authenticity.
Failed checksum, conflict, or ambiguous date => resolved value stays null
with alternatives preserved and review required. Human verification is a
separate explicit state.
"""
import re

CHAR_VALUES = {**{str(i): i for i in range(10)},
               **{chr(65 + i): 10 + i for i in range(26)}, "<": 0}


def check_digit(data: str) -> int:
    weights = (7, 3, 1)
    return sum(CHAR_VALUES.get(ch, 0) * weights[i % 3]
               for i, ch in enumerate(data)) % 10


def _clean_mrz_line(line: str) -> str:
    return re.sub(r"[^A-Z0-9<]", "", line.upper().replace(" ", ""))


def detect_mrz(raw_text: str) -> dict | None:
    lines = [_clean_mrz_line(line) for line in raw_text.splitlines()]
    candidates = [line for line in lines if len(line) >= 30
                  and re.fullmatch(r"[A-Z0-9<]+", line)]
    line1 = next((line for line in candidates if line.startswith("P<")
                  or line.startswith("P")), None)
    line2 = next((line for line in candidates
                  if line is not line1 and len(line) >= 40), None)
    if line1 is None or line2 is None:
        return None
    padded = False
    if len(line1) < 44:  # OCR drops trailing filler; flag it, never hide it
        line1 = line1.ljust(44, "<")
        padded = True
    return {"line1": line1[:44], "line2": line2[:44],
            "line1_filler_padded": padded}


def _parse_name_part(part: str) -> str:
    """One side of the MRZ name field, per ICAO 9303.

    Within a name, a single ``<`` separates words; a run of two or more ends
    the name and the rest of the field is filler. The previous version
    replaced every ``<`` with a space and stripped, which kept whatever came
    after the filler. That matters because OCR reads the filler run of a
    passport as letters surprisingly often -- this fixture's trailing
    ``<<<<...`` came back as ``CEECEEEECCC`` -- so the given name parsed as
    "ARIF            CEECEEEECCC" and then disagreed with the visual field,
    making every clean passport look like a visual/MRZ conflict.
    """
    terminated = re.split(r"<{2,}", part, maxsplit=1)[0]
    return " ".join(terminated.replace("<", " ").split())


def parse_td3(mrz: dict) -> dict:
    line1, line2 = mrz["line1"], mrz["line2"]
    names = line1[5:44].split("<<", 1)
    surname = _parse_name_part(names[0])
    given = _parse_name_part(names[1]) if len(names) > 1 else ""
    checks = {
        "document_number": check_digit(line2[0:9]) == int(line2[9])
        if line2[9].isdigit() else False,
        "date_of_birth": check_digit(line2[13:19]) == int(line2[19])
        if line2[19].isdigit() else False,
        "expiry_date": check_digit(line2[21:27]) == int(line2[27])
        if line2[27].isdigit() else False,
        "personal_number": check_digit(line2[28:42]) == int(line2[42])
        if line2[42].isdigit() else False,
        "composite": check_digit(line2[0:10] + line2[13:20] + line2[21:43])
        == int(line2[43]) if line2[43].isdigit() else False,
    }
    return {
        "document_type_code": line1[0:2].replace("<", ""),
        "issuing_country": line1[2:5],
        "surname": surname, "given_names": given,
        "document_number": line2[0:9].replace("<", ""),
        "nationality": line2[10:13],
        "date_of_birth_yymmdd": line2[13:19],
        "sex": line2[20],
        "expiry_yymmdd": line2[21:27],
        "personal_number": line2[28:42].replace("<", ""),
        "checks": checks,
        "all_checks_valid": all(checks.values()),
        "line1_filler_padded": mrz.get("line1_filler_padded", False),
        "format_consistency_only": True,
        "authenticity": "not_verified",
    }


#: Sex as the MRZ writes it, against how a visual field writes it.
_SEX_EQUIVALENTS = {
    "M": {"M", "MALE", "পুরুষ"},
    "F": {"F", "FEMALE", "মহিলা", "নারী"},
    "X": {"X", "UNSPECIFIED", "OTHER"},
}

#: ICAO three-letter codes against the demonyms and country names a visual
#: field uses. Deliberately short: it covers the issuing states this product
#: is built for, and anything not listed stays a conflict rather than being
#: guessed at. A wrong nationality on a visa application is not a small error.
_NATIONALITY_EQUIVALENTS = {
    "BGD": {"BGD", "BANGLADESH", "BANGLADESHI", "বাংলাদেশ", "বাংলাদেশী"},
    "IND": {"IND", "INDIA", "INDIAN", "ভারত", "ভারতীয়"},
    "PAK": {"PAK", "PAKISTAN", "PAKISTANI"},
    "NPL": {"NPL", "NEPAL", "NEPALESE", "NEPALI"},
    "LKA": {"LKA", "SRI LANKA", "SRI LANKAN"},
    "MMR": {"MMR", "MYANMAR", "BURMESE"},
    "GBR": {"GBR", "UNITED KINGDOM", "BRITISH", "UK"},
    "USA": {"USA", "UNITED STATES", "AMERICAN", "US"},
}


def _visual_matches_mrz(field_id: str, visual_value: str,
                        mrz_value: str) -> bool:
    """Is the visual field the same fact as the MRZ, written differently?

    A passport writes sex as "M" in the MRZ and "Male" on the page, and
    nationality as "BGD" and "Bangladeshi". Comparing the two as strings
    called every clean passport a visual/MRZ conflict, so nationality and
    sex were never resolvable on any document -- safe, but the
    reconciliation §5 asks for was not happening at all.

    Anything outside the tables is reported as a conflict, not reconciled.
    """
    visual = " ".join((visual_value or "").upper().split())
    mrz = " ".join((mrz_value or "").upper().split())
    if not visual or not mrz:
        return False
    if visual == mrz:
        return True
    table = {"sex": _SEX_EQUIVALENTS,
             "nationality": _NATIONALITY_EQUIVALENTS}.get(field_id)
    if table is None:
        return False
    accepted = table.get(mrz)
    return bool(accepted) and visual in accepted


def _yymmdd_candidates(yymmdd: str) -> list[str]:
    if not re.fullmatch(r"\d{6}", yymmdd or ""):
        return []
    yy, mm, dd = yymmdd[:2], yymmdd[2:4], yymmdd[4:6]
    return [f"19{yy}-{mm}-{dd}", f"20{yy}-{mm}-{dd}"]


def resolve_identity(candidates: list[dict], mrz: dict | None,
                     document_type: str,
                     schema_field_ids: list[str] | None = None) -> dict:
    """Safe resolution: abstain on checksum failure/conflict/ambiguity.

    ``schema_field_ids`` lists every field the document's schema defines. A
    field with no candidate at all used to be omitted from the result
    entirely, so a caller asking "is father verified?" got no key back --
    indistinguishable from "that field is not part of this schema". Passing
    the schema's fields makes an absent field explicitly missing.
    """
    by_field: dict[str, list[dict]] = {}
    for c in candidates:
        by_field.setdefault(c["field_id"], []).append(c)
    mrz_values = {}
    checksum_ok = True
    if mrz:
        checksum_ok = mrz["all_checks_valid"]
        mrz_values = {
            "surname": mrz["surname"], "given_names": mrz["given_names"],
            "document_number": mrz["document_number"],
            "nationality": mrz["nationality"], "sex": mrz["sex"],
        }
    fields = {}
    all_field_ids = set(by_field) | set(mrz_values)
    if mrz:
        all_field_ids |= {"date_of_birth", "expiry_date"}
    # Every field the schema defines gets an answer, even if the answer is
    # "nothing was found for this".
    all_field_ids |= set(schema_field_ids or [])
    for field_id in sorted(all_field_ids):
        visual = by_field.get(field_id, [])
        visual_values = sorted({c["normalized_value"] for c in visual
                                if c.get("normalized_value")})
        alternatives = list(visual_values)
        resolved, status, reasons = None, "review_required", []
        if document_type == "passport_like" and mrz and not checksum_ok:
            reasons.append("mrz_checksum_failed")
        elif field_id in ("date_of_birth", "expiry_date") and mrz:
            key = "date_of_birth_yymmdd" if field_id == "date_of_birth" \
                else "expiry_yymmdd"
            century_options = _yymmdd_candidates(mrz[key])
            matching = [v for v in visual_values if v in century_options]
            if len(matching) == 1 and len(visual_values) == 1:
                resolved, status = matching[0], "resolved"
            else:
                alternatives = sorted(set(visual_values) | set(century_options))
                reasons.append("century_ambiguous_or_conflicting_date")
        elif field_id in mrz_values and mrz_values[field_id]:
            mrz_value = mrz_values[field_id]
            if not visual_values or any(
                    _visual_matches_mrz(field_id, v, mrz_value)
                    for v in visual_values):
                # The MRZ value is kept as the resolved one: it is the
                # machine-readable, check-digit-protected form.
                resolved, status = mrz_value, "resolved"
            else:
                alternatives = sorted(set(visual_values) | {mrz_value})
                reasons.append("visual_mrz_conflict")
        elif len(visual_values) == 1 and all(
                c["validation_status"] == "valid" for c in visual):
            resolved, status = visual_values[0], "resolved"
        elif len(visual_values) > 1:
            reasons.append("conflicting_candidates")
        elif visual:
            reasons.append("invalid_or_ambiguous_candidate")
        else:
            reasons.append("missing")
        fields[field_id] = {
            "field_id": field_id, "resolved_value": resolved,
            "status": status, "reasons": reasons,
            "alternatives": alternatives if resolved is None else [],
            "human_verified": False,
            "candidates": visual,
            "mrz_value": mrz_values.get(field_id),
        }
    return {"fields": fields, "mrz": mrz,
            "checksum_valid": checksum_ok if mrz else None,
            "authenticity": "not_verified",
            "note": "MRZ check digits prove format consistency only, "
                    "not document authenticity."}
