"""Document-agnostic classification + structured candidate extraction.

Candidates are evidence only: never resolved/verified here, missing or
conflicting values are never guessed (PH-02.04A rule).
"""
import re
import unicodedata
from datetime import datetime

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

def field(fid, en, bn, aliases, ftype="text", required=False, validators=None):
    return {"id": fid, "label_en": en, "label_bn": bn, "aliases": aliases,
            "type": ftype, "required": required,
            # Declared per type, because it is now true per type: free text
            # keeps the digits the document uses, so the stored value still
            # matches the page it came from.
            "normalization": ["unicode_nfc"]
            + (["bengali_digits"]
               if ftype in ("identifier", "number", "date") else [])
            + (["preserve_leading_zeros"] if ftype == "identifier" else []),
            "validators": validators or []}


BUILTIN_SCHEMAS = {
    "passport_like": {"id": "passport_like", "version": 1,
                      "name_en": "Passport-like document",
                      "name_bn": "পাসপোর্ট-জাতীয় নথি", "fields": [
        field("surname", "Surname", "পদবি", ["surname", "family name"], required=True),
        field("given_names", "Given names", "প্রদত্ত নাম",
              ["given names", "given name", "first name"], required=True),
        field("nationality", "Nationality", "জাতীয়তা", ["nationality"]),
        field("date_of_birth", "Date of birth", "জন্ম তারিখ",
              ["date of birth", "birth date", "dob", "জন্ম তারিখ"], "date", True),
        field("document_number", "Document number", "নথি নম্বর",
              ["passport no", "passport number", "document no", "document number"],
              "identifier", True),
        field("expiry_date", "Expiry date", "মেয়াদ শেষের তারিখ",
              ["date of expiry", "expiry date", "expires", "মেয়াদ"], "date"),
        field("sex", "Sex", "লিঙ্গ", ["sex", "gender", "লিঙ্গ"]),
        field("place_of_birth", "Place of birth", "জন্মস্থান",
              ["place of birth", "জন্মস্থান"]),
    ]},
    "nid_like": {"id": "nid_like", "version": 1,
                 "name_en": "National ID-like document",
                 "name_bn": "জাতীয় পরিচয়পত্র-জাতীয় নথি", "fields": [
        field("full_name", "Full name", "পূর্ণ নাম",
              ["name", "full name", "নাম", "পূর্ণ নাম"], required=True),
        field("document_number", "ID number", "পরিচয় নম্বর",
              ["nid no", "nid number", "id no", "id number", "national id",
               "পরিচয় নম্বর", "এনআইডি"], "identifier", True),
        field("date_of_birth", "Date of birth", "জন্ম তারিখ",
              ["date of birth", "birth date", "dob", "জন্ম তারিখ"], "date"),
        field("father_name", "Father's name", "পিতার নাম",
              ["father", "father's name", "পিতা", "পিতার নাম"]),
        field("mother_name", "Mother's name", "মাতার নাম",
              ["mother", "mother's name", "মাতা", "মাতার নাম"]),
        field("address", "Address", "ঠিকানা", ["address", "ঠিকানা"]),
    ]},
    "generic": {"id": "generic", "version": 1, "name_en": "Generic document",
                "name_bn": "সাধারণ নথি", "fields": [
        field("title", "Title", "শিরোনাম", ["title", "subject", "শিরোনাম"]),
        field("full_name", "Name", "নাম", ["name", "full name", "নাম"]),
        field("reference", "Reference", "রেফারেন্স",
              ["reference", "ref", "ref no", "রেফারেন্স"], "identifier"),
        field("date", "Date", "তারিখ", ["date", "তারিখ"], "date"),
        field("amount", "Amount", "পরিমাণ", ["amount", "total", "পরিমাণ"], "number"),
        field("address", "Address", "ঠিকানা", ["address", "ঠিকানা"]),
        field("status", "Status", "অবস্থা", ["status", "অবস্থা"]),
    ]},
}

CLASSIFICATION_SIGNALS = {
    "passport_like": ["passport", "nationality", "surname", "given names",
                      "date of expiry", "place of birth", "পাসপোর্ট"],
    "nid_like": ["national id", "nid", "identity card", "জাতীয় পরিচয়",
                 "পরিচয়পত্র", "father", "mother", "পিতা", "মাতা"],
    "generic": ["application form", "reference:", "amount:", "status:",
                "আবেদন ফরম", "রেফারেন্স:", "পরিমাণ:", "অবস্থা:", "invoice",
                "receipt"],
}


def _merge_registry_aliases() -> None:
    """Fold the canonical registry's aliases into the built-in schemas.

    F-DOC-001. These schemas carried their own alias lists, which overlapped
    the browser matcher's and the desktop adapter's without matching them --
    "passport no" in one, "passport number" in another, Bangla in a third.
    The registry is now the source; each schema keeps its own field set,
    requiredness and validators, and gains every alias the registry knows for
    the keys it declares.

    Merged rather than replaced, on purpose: a schema may know a label that is
    specific to that document type and has no business in a browser matcher's
    table (``expires`` on a passport, ``পরিচয় নম্বর`` on an NID). Those stay.
    Order is preserved so reporting does not churn, and duplicates are
    dropped.
    """
    from scaner.core import field_registry
    for schema in BUILTIN_SCHEMAS.values():
        for entry in schema["fields"]:
            known = field_registry.aliases(entry["id"])
            if not known:
                continue
            merged = list(entry["aliases"])
            for alias in known:
                if alias not in merged:
                    merged.append(alias)
            entry["aliases"] = merged
            entry["registry_level"] = field_registry.level(entry["id"])


_merge_registry_aliases()


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").strip()


def normalize_digits(text: str) -> str:
    return normalize_text(text).translate(BN_DIGITS)


# Bengali month names incl. Unicode spelling variants (য়/য, ় forms)
BN_MONTHS = {
    "জানুয়ারি": "January", "জানুয়ারি": "January", "জানুয়ারী": "January",
    "ফেব্রুয়ারি": "February", "ফেব্রুয়ারি": "February", "ফেব্রুয়ারী": "February",
    "মার্চ": "March", "এপ্রিল": "April", "মে": "May", "জুন": "June",
    "জুলাই": "July", "আগস্ট": "August", "সেপ্টেম্বর": "September",
    "অক্টোবর": "October", "নভেম্বর": "November", "ডিসেম্বর": "December",
}


def normalize_bengali_months(text: str) -> str:
    result = unicodedata.normalize("NFC", text)
    for bn, en in BN_MONTHS.items():
        result = result.replace(unicodedata.normalize("NFC", bn), en)
    return result


def classify(raw_text: str) -> dict:
    lowered = normalize_text(raw_text).lower()
    scores = {}
    for doc_type, signals in CLASSIFICATION_SIGNALS.items():
        hits = [s for s in signals if s in lowered]
        scores[doc_type] = {"score": len(hits), "signals": hits}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1]["score"])
    best, best_info = ranked[0]
    second = ranked[1][1]["score"]
    if best_info["score"] < 2:
        return {"document_type": "unknown", "confidence": 0.0,
                "scores": scores, "reason": "insufficient_signals"}
    if best_info["score"] == second:
        return {"document_type": "unknown",
                "confidence": round(best_info["score"] / 10, 2),
                "scores": scores, "reason": "ambiguous_signals"}
    return {"document_type": best,
            "confidence": round(min(0.95, 0.4 + 0.15 * best_info["score"]), 2),
            "scores": scores, "reason": "rule_signals"}


def reading_order(words: list[dict]) -> dict:
    """Layout-aware order from block/line/word coordinates."""
    lines: dict[tuple, list[dict]] = {}
    for w in words:
        lines.setdefault((w.get("block", 0), w.get("paragraph", 0),
                          w.get("line", 0)), []).append(w)
    ordered = []
    for key in sorted(lines):
        line_words = sorted(lines[key], key=lambda w: w["x"])
        ordered.append({"key": key, "words": line_words,
                        "text": " ".join(w["text"] for w in line_words),
                        "x": min(w["x"] for w in line_words),
                        "y": min(w["y"] for w in line_words)})
    ordered.sort(key=lambda line: (round(line["y"] / 20), line["x"]))
    warnings = []
    # column ambiguity: lines at similar y starting in two x clusters
    left = [line for line in ordered if line["x"] < 400]
    right = [line for line in ordered if line["x"] >= 600]
    if len(left) >= 2 and len(right) >= 2:
        warnings.append("ambiguous_columns")
    # table-like: many lines with >=4 wide gaps between words
    table_lines = 0
    for line in ordered:
        gaps = sum(1 for a, b in zip(line["words"], line["words"][1:])
                   if b["x"] - (a["x"] + a["width"]) > 80)
        if gaps >= 3:
            table_lines += 1
    if table_lines >= 3:
        warnings.append("unsupported_table_layout")
    return {"lines": ordered, "warnings": warnings}


DATE_FORMATS = ["%d %B %Y", "%d %b %Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y",
                "%d.%m.%Y", "%B %d, %Y"]


def normalize_value(raw: str, ftype: str) -> dict:
    # Digits are translated to ASCII for the typed fields, where a canonical
    # form is the point. They are NOT translated for free text: an address
    # reading "বাড়ি ১২" must not be stored as "বাড়ি 12", because the value is
    # later filled into a form and would then disagree with the document it
    # came from. Rewriting a document's content while reporting it verified
    # is the same class of error as resolving an ambiguous date.
    if ftype in ("identifier", "number", "date"):
        value = normalize_bengali_months(normalize_digits(raw))
    else:
        value = normalize_bengali_months(normalize_text(raw))
    if ftype == "identifier":
        cleaned = re.sub(r"[\s]", "", value)
        return {"normalized": cleaned, "status": "valid" if cleaned else "missing",
                "alternatives": []}
    if ftype == "number":
        cleaned = value.replace(",", "")
        match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
        return {"normalized": match.group(0) if match else None,
                "status": "valid" if match else "invalid", "alternatives": []}
    if ftype == "date":
        stripped = value.strip()

        # A purely numeric date can be day-first or month-first, and when
        # both readings are real calendar dates there is nothing in the
        # document that decides between them. DATE_FORMATS lists only
        # "%d/%m/%Y", so "03/04/1990" was parsed as 3 April and returned
        # "valid" -- a guess presented as a verified fact. For a date of
        # birth on an identity document feeding an application form, that is
        # the wrong way to be wrong.
        numeric = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})",
                               stripped)
        if numeric:
            first, second, year = (int(numeric.group(1)),
                                   int(numeric.group(2)),
                                   int(numeric.group(3)))
            readings = []
            for day, month in ((first, second), (second, first)):
                try:
                    readings.append(
                        datetime(year, month, day).date().isoformat())
                except ValueError:
                    continue
            distinct = sorted(set(readings))
            if len(distinct) > 1:
                return {"normalized": None, "status": "ambiguous",
                        "alternatives": distinct,
                        "reason": "day_month_order_ambiguous"}
            if len(distinct) == 1:
                return {"normalized": distinct[0], "status": "valid",
                        "alternatives": []}
            return {"normalized": None, "status": "invalid",
                    "alternatives": []}

        for fmt in DATE_FORMATS:
            try:
                parsed = datetime.strptime(stripped, fmt)
                return {"normalized": parsed.date().isoformat(),
                        "status": "valid", "alternatives": []}
            except ValueError:
                continue
        ambiguous = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{2})", stripped)
        if ambiguous:
            return {"normalized": None, "status": "ambiguous",
                    "alternatives": [stripped],
                    "reason": "two_digit_year_century_ambiguous"}
        return {"normalized": None, "status": "invalid", "alternatives": []}
    return {"normalized": value, "status": "valid" if value else "missing",
            "alternatives": []}


_UNSAFE_FRAGMENTS = ("(?", "(.*)+", "(.+)+", "(.*)*", "(.+)*", "\1",
                     "(?P=")


def safe_fullmatch(pattern: str, value: str) -> bool:
    """Bounded custom validators: length caps + catastrophic-pattern refusal.
    Never run uncontrolled regex over unbounded input."""
    if len(pattern) > 200 or len(value) > 500:
        return False
    if any(fragment in pattern for fragment in _UNSAFE_FRAGMENTS):
        return False
    # nested quantifiers such as (a+)+ or ([0-9]*)*
    if re.search(r"\([^()]*[+*][^()]*\)[+*]", pattern):
        return False
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


def _label_key(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0980-\u09ff ]", "", normalize_text(text).lower()).strip()


def extract_candidates(words: list[dict], schema: dict) -> dict:
    layout = reading_order(words)
    alias_map = {}
    for f in schema["fields"]:
        for alias in [f["label_en"], f["label_bn"], *f["aliases"]]:
            alias_map[_label_key(alias)] = f
    candidates = []
    for line in layout["lines"]:
        text = line["text"]
        # label may be "Label: value", "Label / লেবেল: value"
        if ":" not in text:
            continue
        label_part, value_part = text.split(":", 1)
        value = value_part.strip()
        if not value:
            continue
        matched = None
        for piece in re.split(r"[/|]", label_part):
            matched = alias_map.get(_label_key(piece))
            if matched:
                break
        if matched is None:
            continue
        value_words = [w for w in line["words"]
                       if w["text"] in value.split() or value.startswith(w["text"])]
        region_words = value_words or line["words"]
        region = {"x": min(w["x"] for w in region_words),
                  "y": min(w["y"] for w in region_words),
                  "width": max(w["x"] + w["width"] for w in region_words)
                  - min(w["x"] for w in region_words),
                  "height": max(w["y"] + w["height"] for w in region_words)
                  - min(w["y"] for w in region_words)}
        confidences = [w["confidence"] for w in region_words
                       if w.get("confidence", -1) >= 0]
        norm = normalize_value(value, matched["type"])
        validation = norm["status"]
        for validator in matched.get("validators", []):
            pattern = validator.get("pattern")
            if pattern and not safe_fullmatch(pattern,
                                              norm["normalized"] or ""):
                validation = "invalid"
        candidates.append({
            "field_id": matched["id"], "label_en": matched["label_en"],
            "label_bn": matched["label_bn"], "type": matched["type"],
            "required": matched["required"], "raw_value": value,
            "normalized_value": norm["normalized"],
            "alternatives": norm.get("alternatives", []),
            "validation_status": validation,
            "confidence": round(sum(confidences) / len(confidences), 1)
            if confidences else 0.0,
            "source_region": region,
            "source_tokens": [w["text"] for w in region_words],
            "status": "candidate"})
    # conflicting duplicates: keep all, flag conflict, never pick one
    by_field: dict[str, list[dict]] = {}
    for c in candidates:
        by_field.setdefault(c["field_id"], []).append(c)
    for field_id, group in by_field.items():
        values = {c["normalized_value"] for c in group}
        if len(group) > 1 and len(values) > 1:
            for c in group:
                c["validation_status"] = "conflicting"
                c["alternatives"] = sorted(v for v in values if v)
    missing = [f["id"] for f in schema["fields"] if f["required"]
               and f["id"] not in by_field]
    return {"candidates": candidates, "missing_required": missing,
            "layout_warnings": layout["warnings"],
            "reading_order": [line["text"] for line in layout["lines"]]}
