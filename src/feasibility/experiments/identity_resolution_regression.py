#!/usr/bin/env python3
"""SCANER-PH-02.04A targeted regression over existing PH-02.04 results.

Reuses captured OCR outputs/results only; does not rerun OCR or the full
benchmark. Verifies safe candidate/resolved separation and abstention.
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from identity_spike import (FIELD_SCHEMA, RES_DIR, resolve_nid_fields,
                            resolve_passport_fields)

ROOT = Path(__file__).resolve().parents[1]


def main():
    data = json.loads((RES_DIR / "results.json").read_text(encoding="utf-8"))
    gt = {f["id"]: f for f in json.loads(
        (ROOT / "fixtures/ground-truth/identity_ground_truth.json")
        .read_text(encoding="utf-8"))["fixtures"]}
    out_results, assertions = [], []

    def check(name, condition, detail=""):
        assertions.append({"assertion": name, "passed": bool(condition),
                           "detail": detail})

    totals = {"fields": 0, "candidate_any_exact": 0, "resolved_exact": 0,
              "incorrect_resolved": 0, "should_abstain": 0,
              "correct_abstention": 0, "safe_resolution_correct": 0}
    for r in data["results"]:
        if r["kind"] == "passport":
            resolved_fields = resolve_passport_fields(
                r["fields"], r["mrz_parse"], r["consistency_checks"],
                mrz_region=(r["mrz_ocr"] or {}).get("region"))
        else:
            resolved_fields = resolve_nid_fields(r["fields"])
        expected = gt[r["id"]]["expected_fields"]
        field_rows = {}
        for fid, exp in expected.items():
            entry = resolved_fields[fid]
            resolved = entry["resolved"]
            cand_values = []
            for c in entry["candidates"]:
                if c["normalized_value"] is not None:
                    cand_values.append(c["normalized_value"])
                cand_values += c["alternatives"]
            candidate_exact = (exp in cand_values) if exp is not None else \
                (resolved["normalized_value"] is None)
            should_abstain = resolved["review_status"] != "accepted"
            # Independent expectation of abstention from captured evidence:
            if r["kind"] == "passport":
                check_status = next((c["status"] for c in r["consistency_checks"]
                                     if c["field"] == fid), None)
                should_abstain = (not r["mrz_parse"].get("checksum_all_valid")
                                  or check_status in ("conflict", "unverifiable"))
            else:
                should_abstain = r["fields"][fid]["review_status"] != "accepted"
            abstained = resolved["normalized_value"] is None
            incorrect = (not abstained and exp is not None
                         and resolved["normalized_value"] != exp)
            safe_correct = (abstained if should_abstain
                            else resolved["normalized_value"] == exp)
            field_rows[fid] = {
                "expected": exp, "candidates": entry["candidates"],
                "resolved": resolved, "candidate_any_exact": candidate_exact,
                "should_abstain": should_abstain, "abstained": abstained,
                "incorrect_resolved": incorrect,
                "safe_resolution_correct": safe_correct}
            totals["fields"] += 1
            totals["candidate_any_exact"] += candidate_exact
            totals["resolved_exact"] += bool(
                exp is not None and resolved["normalized_value"] == exp)
            totals["incorrect_resolved"] += incorrect
            totals["should_abstain"] += should_abstain
            totals["correct_abstention"] += bool(should_abstain and abstained)
            totals["safe_resolution_correct"] += safe_correct
        out_results.append({"id": r["id"], "kind": r["kind"],
                            "fields": field_rows,
                            "old_end_to_end": r["field_results"]})

    by_id = {r["id"]: r for r in out_results}

    def res(fid, field):
        return by_id[fid]["fields"][field]["resolved"]

    # Targeted assertions for affected cases
    d06 = res("06_passport_mrz_corrupt_char", "date_of_birth")
    check("06 corrupted MRZ DOB not resolved to 1900-01-15",
          d06["normalized_value"] is None and d06["review_status"] == "invalid",
          str(d06))
    check("06 DOB alternatives preserve visual and MRZ candidates",
          {a["value"] for a in d06["alternatives"]} >=
          {"1990-01-15", "1900-01-15", "2000-01-15"}, str(d06["alternatives"]))
    check("03 invalid checksum: no accepted passport field",
          all(v["resolved"]["normalized_value"] is None and
              v["resolved"]["review_status"] == "invalid"
              for v in by_id["03_passport_bad_checksum"]["fields"].values()))
    check("06 invalid checksum: no accepted passport field",
          all(v["resolved"]["normalized_value"] is None
              for v in by_id["06_passport_mrz_corrupt_char"]["fields"].values()))
    check("01 visual/MRZ doc-number conflict abstains, other fields resolve",
          res("01_passport_clean", "document_number")["normalized_value"] is None
          and res("01_passport_clean", "document_number")["review_status"] == "conflict"
          and res("01_passport_clean", "surname")["normalized_value"] == "CHOWDHURY")
    check("04 surname/DOB conflicts abstain",
          res("04_passport_conflict", "surname")["normalized_value"] is None
          and res("04_passport_conflict", "date_of_birth")["normalized_value"] is None
          and res("04_passport_conflict", "given_names")["normalized_value"] == "ARIF")
    check("05 missing visual expiry / century ambiguity abstains",
          res("05_passport_missing_visual_field", "date_of_expiry")
          ["normalized_value"] is None
          and res("05_passport_missing_visual_field", "date_of_expiry")
          ["review_status"] == "ambiguous")
    check("02 degraded passport machine-accepted but critical fields not autofill-eligible",
          all(v["resolved"]["review_status"] == "accepted"
              for v in by_id["02_passport_degraded"]["fields"].values())
          and not res("02_passport_degraded", "document_number")["autofill_eligible"]
          and not res("02_passport_degraded", "date_of_birth")["autofill_eligible"]
          and not res("02_passport_degraded", "surname")["human_verified"])
    check("10/11/12 NID missing/conflict/ambiguous abstain",
          res("10_nid_english_missing_field", "father")["review_status"] == "missing"
          and res("11_nid_english_conflict", "date_of_birth")["review_status"] == "conflict"
          and res("12_nid_ambiguous_date", "date_of_birth")["review_status"] == "ambiguous"
          and all(res(f, k)["normalized_value"] is None for f, k in [
              ("10_nid_english_missing_field", "father"),
              ("11_nid_english_conflict", "date_of_birth"),
              ("12_nid_ambiguous_date", "date_of_birth")]))
    check("08 NID critical fields not autofill-eligible without human verification",
          not res("08_nid_bangla_clean", "nid_number")["autofill_eligible"]
          and not res("08_nid_bangla_clean", "name")["autofill_eligible"]
          and res("08_nid_bangla_clean", "address")["autofill_eligible"])
    check("No incorrect resolved values anywhere",
          totals["incorrect_resolved"] == 0, str(totals))
    check("All should-abstain fields abstained",
          totals["correct_abstention"] == totals["should_abstain"], str(totals))
    partial = [c for r in out_results for v in r["fields"].values()
               for c in v["candidates"] if c["source"] == "visual_ocr"
               and c["region_first_token_only"]]
    check("Misleading partial regions nullified and labelled",
          bool(partial) and all(c["region"] is None and
                                c["region_status"] ==
                                "unverified_partial_first_token_only"
                                for c in partial), f"{len(partial)} partial regions")

    summary = {**totals,
               "candidate_extraction_accuracy":
                   round(totals["candidate_any_exact"] / totals["fields"], 4),
               "safe_resolution_accuracy":
                   round(totals["safe_resolution_correct"] / totals["fields"], 4),
               "correct_abstention_rate":
                   round(totals["correct_abstention"] /
                         max(totals["should_abstain"], 1), 4),
               "assertions_passed": sum(a["passed"] for a in assertions),
               "assertions_total": len(assertions)}
    payload = {"batch": "SCANER-PH-02.04A",
               "method": "Existing PH-02.04 results/captured OCR only; "
                         "no OCR rerun, no full benchmark repeat.",
               "summary": summary, "assertions": assertions,
               "results": out_results}
    (RES_DIR / "resolution_correction.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (RES_DIR / "field_schema.json").write_text(
        json.dumps(FIELD_SCHEMA, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(RES_DIR / "resolution_correction.csv", "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fixture", "field", "expected", "resolved",
                    "review_status", "autofill_eligible", "human_verified",
                    "should_abstain", "candidate_any_exact"])
        for r in out_results:
            for fid, v in r["fields"].items():
                w.writerow([r["id"], fid, v["expected"],
                            v["resolved"]["normalized_value"],
                            v["resolved"]["review_status"],
                            v["resolved"]["autofill_eligible"],
                            v["resolved"]["human_verified"],
                            v["should_abstain"], v["candidate_any_exact"]])
    lines = ["# SCANER-PH-02.04A — Targeted Resolution Correction", "",
             f"- Candidate extraction accuracy (any candidate exact): "
             f"{summary['candidate_any_exact']}/{summary['fields']} "
             f"({summary['candidate_extraction_accuracy']})",
             f"- Safe resolution correct: {summary['safe_resolution_correct']}/"
             f"{summary['fields']} ({summary['safe_resolution_accuracy']})",
             f"- Correct abstention: {summary['correct_abstention']}/"
             f"{summary['should_abstain']} ({summary['correct_abstention_rate']})",
             f"- Incorrect resolved values: {summary['incorrect_resolved']}",
             f"- Assertions: {summary['assertions_passed']}/{summary['assertions_total']}",
             "", "| Fixture | Field | Expected | Resolved | Status | Autofill |",
             "|---|---|---|---|---|---|"]
    for r in out_results:
        for fid, v in r["fields"].items():
            lines.append(f"| {r['id']} | {fid} | {v['expected']} | "
                         f"{v['resolved']['normalized_value']} | "
                         f"{v['resolved']['review_status']} | "
                         f"{v['resolved']['autofill_eligible']} |")
    (RES_DIR / "resolution_correction.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    for a in assertions:
        print("PASS" if a["passed"] else "FAIL", a["assertion"])
    if summary["assertions_passed"] != summary["assertions_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
