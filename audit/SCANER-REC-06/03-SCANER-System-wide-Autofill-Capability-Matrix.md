# SCANER System-wide Autofill — Capability Matrix

What the Windows companion can fill, what it refuses, and on what evidence.

Every row marked **runtime** was observed against a native Win32 control on
this machine, in `evidence/desktop-journey.json`. Rows marked **test** are
covered by the companion or backend suites and were not separately observed
at runtime; they are marked that way rather than rounded up.

---

## 1. The shared field registry

`src/shared/field-registry.json`, version **1.0.0**, 19 fields. One file; the
backend and the companion read it, the extension's module is generated from
it, and `generate_field_artifacts.py --check` fails if a copy has drifted.

### Person-level fields (14)

| Key | Type | EN aliases | BN aliases |
|---|---|---|---|
| `full_name` | text | 5 | 4 |
| `given_names` | text | 4 | 2 |
| `middle_name` | text | 1 | 1 |
| `surname` | text | 3 | 2 |
| `date_of_birth` | date | 4 | 2 |
| `place_of_birth` | text | 2 | 1 |
| `nationality` | text | 2 | 2 |
| `sex` | text | 2 | 1 |
| `father_name` | text | 3 | 2 |
| `mother_name` | text | 3 | 2 |
| `address` | text | 3 | 3 |
| `postal_code` | text | 3 | 1 |
| `email` | text | 3 | 1 |
| `phone` | text | 4 | 2 |

### Document-level fields (5)

These are released only from a **current, verified document instance** of a
permitted type. The permitted types are part of the registry, so a passport
field cannot be written against an NID.

| Key | Type | EN | BN | Permitted document types |
|---|---|---|---|---|
| `document_number` | identifier | 9 | 4 | passport_like, nid_like, birth_certificate, driving_licence, generic |
| `issue_date` | date | 3 | 2 | passport_like, driving_licence, birth_certificate, generic |
| `expiry_date` | date | 5 | 3 | passport_like, driving_licence, generic |
| `issuing_authority` | text | 3 | 1 | passport_like, driving_licence, birth_certificate, generic |
| `place_of_issue` | text | 2 | 1 | passport_like, driving_licence, generic |

`nid_like` is excluded from `issue_date` and `expiry_date` on purpose: a
Bangladeshi NID carries neither, so offering them would be offering a value
for a field the document does not have.

An unknown key — an approved custom field — resolves to **person** level.
Never to document level: a custom field has no document behind it, and
defaulting the other way would invent provenance.

## 2. Confidence

| Tier | Value | When |
|---|---|---|
| `autocomplete` | 0.99 | browser only: an HTML `autocomplete` token |
| `chosen_by_operator` | 0.97 | the operator said what this field is |
| `exact_label` | 0.95 | the label equals an alias |
| `token_label` | 0.85 | the label contains the alias as whole tokens |
| `ambiguous` | 0.40 | two fields match equally well — reported, never resolved |
| `generic_alias_weight` | ×0.6 | the alias is a generic word (`name`, `date`, `number`, `নাম`, …) |
| `non_label_signal_penalty` | −0.05 | the evidence was an AutomationId or class name, not a visible label |
| `bulk_action_minimum` | **0.80** | below this, a bulk action leaves the field alone |

The bulk minimum is the line between "SCANER may act on this without being
asked" and "the operator may act on it deliberately". A field labelled
`Name` scores 0.95 × 0.6 = **0.57**: shown, fillable by hand, never swept up.
Observed at runtime in both directions — left alone by Fill All, filled by
Fill This Field.

## 3. Windows controls

| Control | Offered? | Evidence |
|---|---|---|
| `Edit` (Win32 EDIT) with ValuePattern | yes | runtime — 13 insertions, read back through UIA and Win32 |
| `Document` | yes | test |
| `ComboBox` | yes | test |
| `Text` (labels, static) | **no** | runtime — F-DESK-012; a legacy write erased a caption |
| `Button` | no — `unsupported_control_type` | runtime — the Submit button |
| anything else | no — fails closed | test |
| read-only | no — `read_only` | runtime |
| disabled | no — `disabled` | runtime; Windows also refuses it focus |
| offscreen | no — `offscreen` | test |
| no writable pattern | no — `no_insertion_pattern` | test |

A control's type is read from the numeric UIA control type id, not the
localized name, so the answer is the same on a Windows installed in any
language (F-DESK-010).

## 4. What is always refused

| Category | How it is detected | Evidence |
|---|---|---|
| password | `IsPassword` on the element, **and** the server's policy | runtime — `password_control` |
| PIN | server policy | test |
| one-time code / OTP | server policy | runtime — `policy_one_time_code` |
| CAPTCHA | server policy | runtime — `policy_captcha` |
| signature | server policy | runtime — `policy_signature` |
| consent, declaration, legal acceptance | server policy | runtime — `policy_legal_acceptance` |
| secure desktop, UAC | `GetThreadDesktop`, fails closed | test; observed absent during the run |
| protected process | image name | test |
| elevated target | `OpenProcess` fails | not observed — see deliverable 01 §8 |
| **policy not loaded** | a policy that did not fully compile | test |

The last row is the one that is easy to get wrong. A partially compiled
policy is not a policy: it would mark some fields safe that the server would
refuse. `insertion.Policy.loaded` is true only when every published pattern
compiled, and nothing is insertable otherwise.

## 5. Actions

| Action | Selection rule | Evidence |
|---|---|---|
| Fill This Field | the focused control, whatever its confidence | runtime |
| Fill Selected Fields | the rows the operator ticked, each passing the bulk gate | runtime |
| Fill All Matched Fields | every row in the explicitly chosen window passing the bulk gate | runtime — 10 of 20 controls |
| Correct a field | the operator names the field; remembered per application | runtime |
| Forget the mapping | per application | runtime |
| Clipboard fallback | unsupported but ordinary destination only | runtime |

The bulk gate: a source key, insertable, eligible, not ambiguous, and
confidence ≥ 0.80.

Per-application mappings store **a field name and a registry version, never
a value** — asserted at runtime, not just in a test.

## 6. Parity with the browser

Both surfaces read one registry and apply the same matching semantics.

| Property | How it is enforced |
|---|---|
| same aliases | the browser's module is generated from the registry; `--check` fails on drift |
| same levels | `FIELD_LEVELS` generated from the same source |
| same normalisation | `companion/adapter.normalise` is a port of `fields.js`; both NFC |
| same token rule | whole-token only; no substring, on either side |
| same confidence | one `confidence` block in the registry |
| same disqualifiers | per signal, both sides |
| same refusals | one server policy, compiled by both |

`test_parity_with_browser.py` runs the live browser matcher under Node and
the desktop matcher over the same 39 labels and compares source key,
confidence and ambiguity. It earned its place before it was finished: it
caught `Passport No.` scoring 0.85 in the browser and 0.95 on the desktop.

14 further parity tests in `test_rec06_field_registry_parity.py` check the
artifacts, the alias sets, the document-type tables and the absence of any
literal alias table in the companion.

## 7. Provenance

Every proposed value carries where it came from, and the panel shows it:
`person record`, or the document's title and type.

| Rule | Where it is enforced | Evidence |
|---|---|---|
| a document-level value needs a current verified instance | `contract.propose`, one boundary for all surfaces | 20 tests; browser runtime |
| a passport field cannot sit on an NID | `set_field`, from the registry | test |
| one fill never draws on two instances | `mixed_document_instances` | test |
| two current instances, no choice made → nothing proposed | `multiple_document_instances` | test — the API keeps at most one current |
| the document changed after the preview → confirm refused | `document_instance_changed` | test |
| a superseded instance's value is not offered | lifecycle check | runtime |

## 8. Coverage summary

| | Runtime | Test only |
|---|---|---|
| Field detection and matching | ✓ | |
| All three fill actions | ✓ | |
| Every prohibited category | password, OTP, CAPTCHA, signature, declaration | PIN |
| Control-state refusals | disabled, read-only, unsupported type | offscreen, no pattern |
| Target-identity refusals | focus change, closed window, replaced control | — |
| Provenance | current-instance only, superseded not offered | mixed, multiple, changed-after-preview |
| Credential handling | ACL, revocation, replay, restart, non-loopback | refusal to provision unprotected |
| Clipboard | offer, refusal, copy, clean-up | operator-copied content preserved |
| Shortcut | registration, conflict, release | parse refusals |
