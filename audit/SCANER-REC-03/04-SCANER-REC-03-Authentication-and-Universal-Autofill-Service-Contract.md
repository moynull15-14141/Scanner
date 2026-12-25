# 04 — SCANER REC-03 Authentication & Universal Autofill Service Contract

**Mission:** SCANER-REC-03 §6 (Authentication, Authorization & Universal Autofill
Service Boundary), §7 (Universal Autofill Safety Correction)
**Scope note from the brief, honoured here:** *"Do not claim complete browser or
desktop autofill runtime in this batch."* This document specifies and evidences the
**service boundary**. The browser extension and the Windows Desktop Companion remain
unbuilt and unverified; C25 and C41 keep a score of 0.00.

---

## 1. One boundary, four clients

`src/app/backend/src/scaner/modules/integration/` is the single service boundary. It
is reused — not duplicated — by:

| Client | Status |
|---|---|
| `browser_extension` | boundary ready; extension runtime out of scope (C25, REC-05) |
| `native_host` | boundary ready; host runtime out of scope (C25, REC-05) |
| `desktop_companion` | boundary ready; companion out of scope (C41, REC-06) |
| `quick_insert` | boundary ready; Quick Insert out of scope (C41, REC-06) |

PDF form filling (`modules/forms/`) uses the same policy and the same readiness
service. **There is no duplicate eligibility or verification engine**: every surface
calls the existing shared `_readiness` engine and the shared
`modules/forms/field_policy.py`.

---

## 2. Authentication

### Two mechanisms, cleanly separated

| | Session auth | Integration auth |
|---|---|---|
| Credential | `scaner_session` cookie | `Authorization: Bearer <token>` |
| CSRF | **required** (`x-csrf-token`) | not applicable — no ambient credential |
| Used by | the web UI | extension, native host, companion, Quick Insert |
| Entry point | `identity_access.current_session` | `integration.tokens.authenticate` |

**CSRF was not disabled globally.** `check_csrf` remains in force on every
session-authenticated mutating endpoint. The token path carries no cookie, so there is
no ambient authority to forge; it is exempt by construction, not by weakening.

### Fail-closed (F-SEC-001)

The previous `_check_bearer` returned early when the header was absent — it failed
**open**, and `tests/test_extension.py` passed only because it never sent a token.
`authenticate()` now refuses, with a distinct code, on every one of:

- missing or malformed `Authorization` header
- unknown token
- expired token
- revoked token
- wrong scope for the operation
- workspace mismatch
- the issuing user no longer a member of the workspace
- the member's role no longer carrying the permission
- the user account deactivated or locked

Membership, role and account status are re-checked **on every request**, so a
permission change or deactivation takes effect immediately rather than at the token's
expiry.

### Token storage and lifecycle (F-SEC-004)

Table `integration_tokens` (migration `b2c3d4e5f6a7`):

- `token_hash` — SHA-256; **the raw token is never stored** and is returned exactly
  once, at issue
- `scopes` — explicit, never implied by client type
- `expires_at` — `DEFAULT_TTL_SECONDS = 3600`, `MAX_TTL_SECONDS = 86400`
- `revoked_at` — revocation is immediate and durable across restart
- `purge_expired()` — called from the background worker sweep

Issuing a credential is itself privileged: `ISSUE_PERMISSION = "documents.write"`,
because a token that can read verified identity values is at least as sensitive as the
operations it enables.

### Scopes

`autofill:discover` · `autofill:preview` · `autofill:confirm`

Each of the four client types may hold all three, but a token holds only the scopes it
was issued, and each endpoint demands exactly one.

---

## 3. Endpoints

| Method | Path | Auth | Scope |
|---|---|---|---|
| POST | `/api/v1/integration/token` | session + CSRF | — (`documents.write`) |
| GET | `/api/v1/integration/tokens` | session | — |
| POST | `/api/v1/integration/token/revoke` | session + CSRF | — |
| GET | `/api/v1/integration/profiles` | bearer | `autofill:discover` |
| POST | `/api/v1/integration/autofill/preview` | bearer | `autofill:preview` |
| POST | `/api/v1/integration/autofill/confirm` | bearer | `autofill:confirm` |
| GET | `/api/v1/integration/policy` | bearer | `autofill:discover` |

`modules/forms/extension/*` endpoints delegate to the same token module, so the legacy
extension contract and the new boundary cannot drift apart.

---

## 4. Preview → confirm binding

`modules/integration/contract.py`

- `propose()` builds a proposal from **verified** profile fields only, applying the
  shared field policy and the shared readiness engine.
- `create_pending()` persists a short-lived binding in `pending_fills`:
  `PENDING_TTL_SECONDS = 120`, a single-use `nonce`, and a `binding` hash over the
  proposal payload.
- `consume_pending()` consumes it with an **atomic conditional UPDATE on
  `consumed_at`**, so two concurrent confirmations cannot both succeed and a replayed
  confirmation is refused.
- `confirm()` **revalidates source eligibility at confirmation time**: a field that
  became unverified, superseded, expired or inaccessible between preview and
  confirmation is dropped, even though it was in the preview.

`TARGET_KINDS` = `pdf_acroform`, `pdf_overlay`, `browser_dom`, … — the same contract
shape for every surface.

**No sensitive values or raw tokens** are written to audit records, persisted preview
payloads or logs. The pending row stores the binding hash and field keys, not values.

---

## 5. Field safety policy (§7)

`src/app/backend/src/scaner/modules/forms/field_policy.py` — one classifier, applied
at **template-authoring time** and again at **proposal time**, on every surface:
native PDF AcroForms, flat-form overlays, browser contracts and desktop contracts.

| Category | Never proposed, never filled |
|---|---|
| `credential` | passwords, PINs, security answers, CVV, 2FA secrets |
| `one_time_code` | OTP, TOTP, verification codes |
| `captcha` | CAPTCHA responses |
| `signature` | signature fields, and PDF field types `/Sig` |
| `legal_acceptance` | consent, declarations, agreements, legally binding acceptance |

Ordinary non-sensitive checkboxes and radio buttons **remain supported**
(`ALLOWED_INTERACTIVE_TYPES`).

### The consent question the Architect asked — answered with evidence

> *"The script currently verifies `consent_given` and maps it to a consent checkbox.
> Determine whether the backend actually proposes or fills this field, record the
> evidence and correct any policy violation."*

**It did fill it.** The REC-02-era guard was
`re.compile(r"password|otp|captcha|signature|pin", re.I)`. Re-matched empirically, it
does **not** match `consent`, `consent_given`, `declaration`, `i_agree` or
`accept_terms` — every one of them was **FILLED**. The REC-02 verification script
mapped `{"target": "consent", "source_key": "consent_given"}` and asserted only that
`notes` was blocked, so a **legally binding consent checkbox was proposed and filled,
and the run still reported PASS**.

Registered as **F-SEC-007 (P0)**. Corrected:

- `create_template` **refuses** a blocked mapping outright, with the category named;
- `_propose` and `extension_preview` emit a `block_record` instead of a value;
- `tests/test_forms.py` asserts the refusal, asserts every forbidden category is
  refused, asserts ordinary controls are still allowed, and **reads the output PDF
  back** to prove the consent field is unset;
- the live workflow run confirms it: `consent unset; proposed=1 blocked=1`
  (`evidence/core-workflow-run.txt`, step 7).

A classifier bug of my own was caught the same way: `\botp\b` does not match
`otp_code`, because Python treats `_` as a word character. Token boundaries `_L`/`_R`
were added and re-verified — `otp_code`, `user_pin`, `cvv_number`, `my_2fa`,
`totp_secret` blocked; `tokenizer`, `spin_class`, `newsletter_checkbox`,
`gender_radio` allowed.

### Readiness gating

The shared readiness service blocks unverified, conflicting, superseded, expired,
inaccessible, wrong-subject and wrong-document values. The live workflow shows it
working on real data: `eligible=3/4 (unverified correctly excluded)`.

**No automatic submission, no silent overwrite, no automatic verification.** Every
fill requires an explicit confirmation against a live, unconsumed binding.

---

## 6. What is proved, and how

| Claim | Evidence |
|---|---|
| Token-only requests work without a session cookie | `tests/test_extension.py::test_extension_flow` |
| No token → 401 | `tests/test_extension.py::test_extension_requires_a_token` |
| Revocation is immediate | `tests/test_extension.py::test_extension_token_revocation_is_immediate` |
| Missing / expired / revoked / replayed / wrong-scope rejected | `tests/test_rec03_security.py` (27 passed) |
| Workspace isolation and stale confirmations | `tests/test_rec03_security.py` |
| Sensitive fields blocked | `tests/test_forms.py`, `tests/test_rec03_security.py`, live PDF read-back |
| MFA gating of a session | `tests/test_rec03_security.py` |

**Not claimed:** any browser or desktop autofill runtime. No Chrome or Edge run, no
native-host run, no UI Automation run was performed in this batch.
