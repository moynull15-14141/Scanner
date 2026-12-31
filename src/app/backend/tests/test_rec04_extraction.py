"""REC-04 section 5: extraction behaviour that must not regress.

Measuring extraction against the fixtures' ground truth (see
``audit/SCANER-REC-04/measure_extraction.py``) found four defects. Three of
them made the system state something it had got wrong, which is the failure
mode §5 names explicitly: "never invent missing identity values or promote
uncertain values to verified status".

* A purely numeric date with a four-digit year was resolved day-first with no
  ambiguity flag, so ``03/04/1990`` became "3 April 1990, valid".
* Bengali digits were rewritten to ASCII in free text, so an address reading
  ``বাড়ি ১২`` was stored as ``বাড়ি 12`` and no longer matched the document.
* The MRZ name field was not terminated at its filler run, so OCR noise after
  the name became part of it and every clean passport looked like a
  visual/MRZ conflict.
* Visual and MRZ fields were compared as strings, so "Male" against "M" and
  "Bangladeshi" against "BGD" were conflicts -- meaning the reconciliation
  §5 asks for never happened on any document.

The fourth was a reporting gap: a schema field with no candidate was omitted
from the result rather than reported missing.
"""
import os

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402

from scaner.modules.extraction import engine as extraction  # noqa: E402
from scaner.modules.identity import engine as identity  # noqa: E402


# ---------------------------------------------------------------------------
# Dates: an ambiguous date is not a verified date
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,readings", [
    ("03/04/1990", ["1990-03-04", "1990-04-03"]),
    ("01/02/2001", ["2001-01-02", "2001-02-01"]),
    ("11.12.1985", ["1985-11-12", "1985-12-11"]),
    ("5-6-1999", ["1999-05-06", "1999-06-05"]),
])
def test_a_numeric_date_readable_two_ways_is_not_resolved(raw, readings):
    """Both readings are real dates and nothing in the document decides."""
    result = extraction.normalize_value(raw, "date")
    assert result["normalized"] is None, (
        f"{raw!r} was resolved to {result['normalized']!r}; a guess was "
        f"presented as a verified value")
    assert result["status"] == "ambiguous"
    assert result["reason"] == "day_month_order_ambiguous"
    assert sorted(result["alternatives"]) == readings, result


@pytest.mark.parametrize("raw,expected", [
    ("25/12/1990", "1990-12-25"),   # 25 cannot be a month
    ("31/01/2000", "2000-01-31"),
    ("15 JAN 1990", "1990-01-15"),
    ("1990-01-15", "1990-01-15"),
    ("January 15, 1990", "1990-01-15"),
])
def test_an_unambiguous_date_is_still_resolved(raw, expected):
    """The guard must catch the ambiguous case and nothing else."""
    result = extraction.normalize_value(raw, "date")
    assert result["normalized"] == expected, result
    assert result["status"] == "valid"


def test_a_date_that_is_not_a_date_is_invalid_not_ambiguous():
    result = extraction.normalize_value("45/99/1990", "date")
    assert result["normalized"] is None
    assert result["status"] == "invalid"


def test_a_two_digit_year_is_still_reported_as_century_ambiguous():
    result = extraction.normalize_value("15/01/90", "date")
    assert result["normalized"] is None
    assert result["status"] == "ambiguous"
    assert result["reason"] == "two_digit_year_century_ambiguous"


# ---------------------------------------------------------------------------
# Digits: the stored value must still match the document
# ---------------------------------------------------------------------------

def test_free_text_keeps_the_digits_the_document_uses():
    """An address is filled into a form; it must match its source page."""
    raw = "বাড়ি ১২, সড়ক ৫, ঢাকা"
    result = extraction.normalize_value(raw, "text")
    assert result["normalized"] == raw, (
        f"the address was rewritten to {result['normalized']!r}; the stored "
        f"value no longer matches the document it came from")
    assert "১২" in result["normalized"]


@pytest.mark.parametrize("ftype,raw,expected", [
    ("identifier", "০১২৩৪৫৬৭৮৯", "0123456789"),
    ("number", "১২৩", "123"),
])
def test_typed_fields_still_canonicalise_their_digits(ftype, raw, expected):
    """A canonical form is the point for these, so the translation stays."""
    result = extraction.normalize_value(raw, ftype)
    assert result["normalized"] == expected, result


def test_a_bengali_date_still_normalises():
    result = extraction.normalize_value("১৫ জানুয়ারি ১৯৯০", "date")
    assert result["normalized"] == "1990-01-15", result


def test_the_schema_declares_the_normalisation_it_actually_does():
    """A field that says it folds Bengali digits had better fold them."""
    schema = extraction.BUILTIN_SCHEMAS["nid_like"]
    by_id = {f["id"]: f for f in schema["fields"]}
    assert "bengali_digits" not in by_id["address"]["normalization"], \
        "a free-text field still claims to fold digits"
    assert "bengali_digits" in by_id["document_number"]["normalization"]
    assert "bengali_digits" in by_id["date_of_birth"]["normalization"]


# ---------------------------------------------------------------------------
# MRZ name parsing
# ---------------------------------------------------------------------------

def test_the_name_field_ends_at_its_filler_run():
    """OCR reads a passport's trailing '<<<<' as letters often enough that
    this is the common case, not an edge case."""
    line1 = "P<BGDCHOWDHURY<<ARIF<<<<CEECEEEECCC<<<<<<<<<"
    parsed = identity.parse_td3({"line1": line1.ljust(44, "<"),
                                 "line2": "X" * 44})
    assert parsed["surname"] == "CHOWDHURY"
    assert parsed["given_names"] == "ARIF", (
        f"the given name parsed as {parsed['given_names']!r}; OCR noise after "
        f"the filler run was kept as part of the name")


def test_several_given_names_are_kept():
    line1 = "P<BGDCHOWDHURY<<ARIF<RAHMAN<<<<<<<<<<<<<<<<<"
    parsed = identity.parse_td3({"line1": line1.ljust(44, "<"),
                                 "line2": "X" * 44})
    assert parsed["given_names"] == "ARIF RAHMAN"


def test_a_multi_word_surname_is_kept():
    line1 = "P<BGDVAN<DER<BERG<<ARIF<<<<<<<<<<<<<<<<<<<<<"
    parsed = identity.parse_td3({"line1": line1.ljust(44, "<"),
                                 "line2": "X" * 44})
    assert parsed["surname"] == "VAN DER BERG"
    assert parsed["given_names"] == "ARIF"


# ---------------------------------------------------------------------------
# Visual / MRZ reconciliation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field,visual,mrz", [
    ("sex", "Male", "M"),
    ("sex", "MALE", "M"),
    ("sex", "Female", "F"),
    ("sex", "পুরুষ", "M"),
    ("nationality", "Bangladeshi", "BGD"),
    ("nationality", "Bangladesh", "BGD"),
    ("nationality", "বাংলাদেশী", "BGD"),
    ("nationality", "Indian", "IND"),
])
def test_the_same_fact_written_two_ways_reconciles(field, visual, mrz):
    assert identity._visual_matches_mrz(field, visual, mrz) is True, (
        f"{visual!r} against MRZ {mrz!r} was treated as a conflict")


@pytest.mark.parametrize("field,visual,mrz", [
    ("sex", "Female", "M"),
    ("nationality", "Indian", "BGD"),
    ("nationality", "Pakistani", "BGD"),
    ("surname", "CHOWDHURY", "RAHMAN"),
    ("document_number", "SYNO00142", "SYN000142"),
])
def test_a_genuine_disagreement_is_still_a_conflict(field, visual, mrz):
    """Including the OCR O-for-zero confusion: abstaining is correct there,
    because nothing in the document says which reading is right."""
    assert identity._visual_matches_mrz(field, visual, mrz) is False


def test_an_unlisted_nationality_is_a_conflict_not_a_guess():
    """Fail closed: a wrong nationality on a visa application is not small."""
    assert identity._visual_matches_mrz(
        "nationality", "Ruritanian", "RUR") is False


def test_reconciliation_resolves_a_clean_passport_to_the_mrz_value():
    candidates = [
        {"field_id": "nationality", "normalized_value": "Bangladeshi",
         "validation_status": "valid"},
        {"field_id": "sex", "normalized_value": "Male",
         "validation_status": "valid"},
    ]
    mrz = {
        "surname": "CHOWDHURY", "given_names": "ARIF",
        "document_number": "SYN000142", "nationality": "BGD", "sex": "M",
        "date_of_birth_yymmdd": "900115", "expiry_yymmdd": "320114",
        "all_checks_valid": True,
    }
    result = identity.resolve_identity(candidates, mrz, "passport_like")
    assert result["fields"]["nationality"]["resolved_value"] == "BGD"
    assert result["fields"]["nationality"]["status"] == "resolved"
    assert result["fields"]["sex"]["resolved_value"] == "M"
    assert result["fields"]["sex"]["status"] == "resolved"


def test_a_failed_checksum_still_abstains_on_everything():
    """Reconciliation must not override the checksum gate."""
    candidates = [{"field_id": "sex", "normalized_value": "Male",
                   "validation_status": "valid"}]
    mrz = {
        "surname": "CHOWDHURY", "given_names": "ARIF",
        "document_number": "SYN000142", "nationality": "BGD", "sex": "M",
        "date_of_birth_yymmdd": "900115", "expiry_yymmdd": "320114",
        "all_checks_valid": False,
    }
    result = identity.resolve_identity(candidates, mrz, "passport_like")
    for field in result["fields"].values():
        assert field["resolved_value"] is None, field
        assert "mrz_checksum_failed" in field["reasons"]


# ---------------------------------------------------------------------------
# A field with nothing found is reported, not omitted
# ---------------------------------------------------------------------------

def test_a_schema_field_with_no_candidate_is_explicitly_missing():
    """An absent key is indistinguishable from "not part of this schema"."""
    result = identity.resolve_identity(
        [{"field_id": "full_name", "normalized_value": "Arif Chowdhury",
          "validation_status": "valid"}],
        None, "nid_like",
        schema_field_ids=[f["id"] for f in
                          extraction.BUILTIN_SCHEMAS["nid_like"]["fields"]])

    assert "father_name" in result["fields"], \
        "a field the schema defines was omitted from the answer"
    entry = result["fields"]["father_name"]
    assert entry["resolved_value"] is None
    assert entry["status"] == "review_required"
    assert "missing" in entry["reasons"]
    assert entry["human_verified"] is False


def test_nothing_is_marked_human_verified_by_extraction():
    """DEC-09: candidate, resolved and human-verified stay separate."""
    result = identity.resolve_identity(
        [{"field_id": "full_name", "normalized_value": "Arif Chowdhury",
          "validation_status": "valid"}], None, "nid_like")
    for field in result["fields"].values():
        assert field["human_verified"] is False


def test_authenticity_is_never_claimed_from_a_checksum():
    mrz = {
        "surname": "CHOWDHURY", "given_names": "ARIF",
        "document_number": "SYN000142", "nationality": "BGD", "sex": "M",
        "date_of_birth_yymmdd": "900115", "expiry_yymmdd": "320114",
        "all_checks_valid": True,
    }
    result = identity.resolve_identity([], mrz, "passport_like")
    assert result["authenticity"] == "not_verified"
    assert "authenticity" in result["note"]
