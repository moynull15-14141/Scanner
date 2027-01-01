# SCANER — Field Mapping and Autofill Capability Matrix

What the matcher can map, how confident it is and why, which controls it will act on, and where it deliberately refuses to decide.

---

## 1. The signals, in order

| Signal | Confidence | Why it ranks there |
|---|---|---|
| `autocomplete` attribute | 0.99 | The site declared the field's meaning. Nothing the matcher infers beats a declaration. |
| Exact label match | 0.95 | The visible label, accessible name or `aria-label` equals a known alias. |
| Whole-token label match | 0.85 | The alias appears as a whole token, with spaces, underscores and hyphens as separators. |
| Operator's own choice | 0.97 | Explicitly chosen in the panel, or remembered from an earlier choice on the same site. |
| Ambiguous | 0.40 | Two or more keys matched equally well. Recorded as ambiguous and **not** acted on. |

Two modifiers:

- A match on a `name` or `id` attribute rather than a visible label loses 0.05. The label is what the operator reads; the attribute is what the developer typed.
- A **generic alias** — `name`, `number`, `date`, `id`, `no`, `নাম`, `নম্বর`, `তারিখ` — is multiplied by 0.6 however exactly it matched. A bare "Name" is real evidence and weak evidence at the same time, and 0.95 for it is how a matcher ends up filling a spouse's field with an applicant's name.

**There is deliberately no substring rule.** One was written, and it matched a person's legal name onto `username` and `nickname` at 0.70 because both contain "name". It was removed rather than thresholded. Nothing a substring rule catches is lost, because whole-token matching already treats the separators developers actually use.

**Disqualifiers** remove a key outright regardless of how well it matched. `full_name` is disqualified by `company`, `organisation`, `employer`, `business`, `bank`, `user`, `nick`, `file`, `brand`, `institution`, `school`, `university`, `hospital`, `agent`, `hotel`, `প্রতিষ্ঠান`; `address` by `email`, `ip`, `web`, `url`; `document_number` by `phone`, `mobile`, `account`, `invoice`, `reference no`; `phone` by `fax`. "Company name" is not a person's name, and no confidence score should be asked to express that.

## 2. The fields

Every key below carries English and Bangla aliases. Bangla is a first-class alias set, not a translation layer bolted on: the synthetic Bangla section of the test site carries no `autocomplete` attributes at all, so it is matched on labels alone.

| SCANER field | English aliases (abridged) | Bangla aliases |
|---|---|---|
| `full_name` | full name, name, applicant name, name in full, name as per passport | পুরো নাম, নাম, আবেদনকারীর নাম |
| `given_names` | given name(s), first name, forename | নামের প্রথম অংশ, প্রদত্ত নাম |
| `middle_name` | middle name | মধ্য নাম |
| `surname` | surname, last name, family name | পদবি, নামের শেষ অংশ |
| `date_of_birth` | date of birth, dob, birth date | জন্ম তারিখ, জন্মতারিখ |
| `place_of_birth` | place of birth, birth place | জন্মস্থান |
| `document_number` | passport number/no, document number/no, nid number, national id, id number | পাসপোর্ট নম্বর, জাতীয় পরিচয়পত্র নম্বর, এনআইডি নম্বর |
| `issue_date` | date of issue, issue date, issued on | ইস্যু তারিখ, প্রদানের তারিখ |
| `expiry_date` | date of expiry, expiry date, expiration date, valid until | মেয়াদ উত্তীর্ণের তারিখ, মেয়াদ শেষ |
| `nationality` | nationality, citizenship | জাতীয়তা, নাগরিকত্ব |
| `sex` | sex, gender | লিঙ্গ |
| `father_name` | father name, father's name | পিতার নাম |
| `mother_name` | mother name, mother's name | মাতার নাম |
| `address` | address, present address, permanent address | ঠিকানা, বর্তমান ঠিকানা, স্থায়ী ঠিকানা |
| `postal_code` | postal code, post code, zip | পোস্ট কোড |
| `email` | email, e-mail, email address | ইমেইল |
| `phone` | phone, mobile, telephone, contact number | ফোন, মোবাইল |

Document-specific and custom verified fields reach the panel through the same discovery endpoint and are offered in the chooser for the person who holds them; they are matched by label only, since no alias table can anticipate them.

## 3. Controls

| Control | Supported | Note |
|---|---|---|
| `text`, `email`, `tel`, `number`, `url`, `search` | Yes | Value set through the prototype setter, then `input` and `change` dispatched, so a framework's own state updates. |
| `date` | Yes | ISO value. |
| `textarea` | Yes | |
| `select` | Yes | Matched on option **value** or normalised option **text**, so "Bangladesh" finds `BGD`. |
| `radio`, `checkbox` | Yes, non-sensitive only | Never for consent, declarations or any legally binding acceptance. |
| Hidden, `disabled`, `readonly`, `display:none`, zero-size, `visibility:hidden`, `opacity:0` | No | Detected and reported as unsupported, not silently skipped. |
| `file`, `image`, `submit`, `reset`, `button`, `range`, `color` | No | Unsupported by type. Guessing at a control the tool does not understand is how an autofill tool corrupts a form. |
| `password` | No | Not "unsupported" — **blocked** by the shared field policy's credentials category, which classifies on the target, the label and the field type together. |
| Rich-text editors, canvas controls | No | Not detected as fillable controls; nothing is attempted. |
| Cross-origin frames | No | Reported, not attempted. |

## 4. What is blocked outright

The policy is not the extension's own. The server publishes it at `GET /api/v1/integration/policy` with a version, and `fields.js` compiles those patterns in the page; if any pattern fails to compile the detection reports `policyLoaded: false` rather than proceeding with a partial policy.

| Category | Blocked |
|---|---|
| Credentials | passwords, security credentials |
| One-time secrets | PIN, OTP, CAPTCHA |
| Signatures | signature fields |
| Binding acceptance | consent, declarations, legally binding acceptance |
| Unreachable | hidden, disabled, inaccessible, unsupported |

A remembered per-site mapping cannot unblock any of these, which the runtime evidence asserts directly rather than leaving to the reader's trust.

## 5. Where the matcher refuses to decide

This is the part the brief cares most about: "never invent values, silently resolve ambiguous matches or confuse different people or document instances."

- **A tie is reported as a tie.** Confidence 0.40, marked ambiguous, excluded from every bulk action, and offered to the operator as a choice.
- **A generic label is not a match.** The synthetic ambiguous page carries controls labelled "Number", "Date" and "ID" with nothing else to go on. None of them is filled without the operator saying which field it is.
- **Two people on one form stay two people.** The same page has Applicant and Spouse sections sharing `name` and `dob`. Fields are filled for the selected person only, and the panel shows which person and which document instance each value came from.
- **Lookalikes match nothing.** `username`, `nickname`, `company_name` and `notesignature` are on the page specifically so that the absence of a match can be observed rather than assumed.
- **Bulk actions are gated harder than single ones.** Fill Selected and Fill All require a source key, not blocked, not ambiguous, supported, confidence ≥ 0.80, and the key actually eligible for this person. A bulk action can never sweep in a field the single-field action would refuse.
- **An existing value is not overwritten** without explicit approval. The test page carries `prefilled_name` = "DO NOT OVERWRITE"; the journey asserts it is still there afterwards.

## 6. Correction, and remembering it

Every fillable row's SCANER-field column is a chooser, not a label. It lists the keys this person holds plus any candidate the matcher found; keys the person does not hold, or that are not eligible, are present but disabled, so the operator can see *why* one cannot be used rather than wondering where it went.

A correction sets the basis to "chosen by you" at 0.97 and is remembered for that origin. The store holds mappings only — control key to source key — with a record version, the policy version it was saved under and a timestamp, capped at 200 origins. No values, no person, no credential. A remembered mapping is applied only to a control that is not blocked, is supported, and is not already matched at 0.90 or better, and forgetting a site's mappings also invalidates any preview for it.

## 7. Evidence

| Check | Result |
|---|---|
| `extension/tests/match.test.mjs` | 27 passed, 0 failed |
| Semantic matches on the standard synthetic form | 7 of 7 correct, both browsers |
| Prohibited classes blocked in the panel | 6 of 6, both browsers |
| Ambiguous labels offered as a choice | PASS, both browsers |
| Lookalike controls matched | none, and no value reached one |
| Values read back from the live DOM after confirm | 7 of 7, both browsers |

Four of the matcher's defects were found by its own tests before any browser saw it: the substring rule above, a bare generic alias scoring 0.95, "Company name" still matching `full_name`, and one test that was wrong rather than the code. The last was replaced with four sharper ones.

**Known duplication (F-DOC-001, REC-06):** `fields.js` carries its own alias table while the shipped `aliases.json` remains unused by any code, and the backend has a third. The matcher needs the table synchronously inside the page, and consolidation is REC-06's work, so it was left in place rather than half-resolved — but it is now three copies, not two, and that is recorded in the register rather than left for REC-06 to discover.
