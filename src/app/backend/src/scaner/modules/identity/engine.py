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


def parse_td3(mrz: dict) -> dict:
    line1, line2 = mrz["line1"], mrz["line2"]
    names = line1[5:44].split("<<", 1)
    surname = names[0].replace("<", " ").strip()
    given = names[1].replace("<", " ").strip() if len(names) > 1 else ""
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


def _yymmdd_candidates(yymmdd: str) -> list[str]:
    if not re.fullmatch(r"\d{6}", yymmdd or ""):
        return []
    yy, mm, dd = yymmdd[:2], yymmdd[2:4], yymmdd[4:6]
    return [f"19{yy}-{mm}-{dd}", f"20{yy}-{mm}-{dd}"]


def resolve_identity(candidates: list[dict], mrz: dict | None,
                     document_type: str) -> dict:
    """Safe resolution: abstain on checksum failure/conflict/ambiguity."""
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
            comparable = [v.upper() for v in visual_values]
            if not visual_values or mrz_value.upper() in comparable:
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
