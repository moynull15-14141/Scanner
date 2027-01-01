# SCANER — Security and Negative-Test Evidence (REC-05)

Every constraint in section 5 of the brief, what was done about it, and what was observed. Observations marked **runtime** were made in a real browser and are recorded in `evidence/{msedge,chrome}/journey.json`; observations marked **test** come from the automated suites.

---

## 1. The constraints, one by one

| Constraint | What was done | Evidence |
|---|---|---|
| Least-privilege permissions, user-initiated access | `host_permissions` empty; one origin requested at a time through `chrome.permissions.request`; no `<all_urls>`, `*://*/*` or `file:` even in the optional list | **runtime**: the shipped package starts with no access and the browser refuses injection; **test**: the package validator fails on any of those patterns |
| Authenticated, scoped local requests | Three scopes — discover, preview, confirm — each required per action by the host's action table and re-checked server-side | **runtime**: every routed action exercised; **test**: 43 contract tests |
| Validate the native host and permitted extension identity | The host re-reads the manifest the browser matched and refuses a wildcard origin, a missing caller or an unknown caller | **test**; and **runtime** by the journey running only with the correct id |
| Bind authorization to workspace, profile, tab, origin, frame, preview | The preview context carries origin, href, tab id, frame id, form fingerprint and profile version; confirm re-checks tab, origin and live fingerprint before spending the nonce | **runtime**: the changed-form and navigation scenarios |
| Invalidate previews on navigation, DOM change, version change, revocation | Invalidated on tab close, tab update, SPA route change, fingerprint change, and on forgetting a site's mappings; plus the server-side `invalidate` route | **runtime**: three separate scenarios |
| Prevent replay and cross-tab leakage | The nonce is single-use server-side through a conditional update, held in worker memory only, never returned to the panel, never stored | **test**: the confirm path; **runtime**: nothing survives a navigation |
| Do not expose the whole profile to a webpage | Discovery returns eligibility **without values**; the page receives only the values the operator approved for the controls in the approved plan | **test** for the endpoint; **runtime** for the fill plan |
| Credentials out of page scripts and persistent browser storage | The token lives only in `session.json`, owner-readable; the extension never receives it | **runtime**: the connect route does not return the token to its own caller |
| No sensitive values in logs, history, diagnostics or extension storage | Host log scanned for the synthetic person's name, document number, date of birth and for `Bearer`/token strings | **runtime**: clean, both browsers |
| No external AI, telemetry or remote code | `connect-src 'none'`; the validator fails on any remote URL in any file | **test** |
| Never auto-submit, bypass restrictions, fill silently, or overwrite | Every path goes through preview and explicit confirm; occupied controls are skipped unless the operator approves the overwrite | **runtime**: submit events 0; pre-filled value intact |

## 2. The negative scenarios, and what they showed

Each ran in both Chrome 159 and Edge 159.

**A form changed between preview and confirmation.** The page is altered after the preview is taken. Confirm is refused with `form_changed_since_preview`. Nothing is written. The check is not the panel's: the worker re-reads the live fingerprint and the server re-decides.

**Navigation after preview.** The preview does not survive it. Tested twice — an ordinary navigation, and a single-page route change through `history.pushState`, which is the one a naive implementation misses because no load event fires.

**Ambiguous and repeated labels.** Applicant and Spouse sections sharing `name` and `dob`; controls labelled only "Number", "Date" and "ID". Offered as a choice, never guessed. No value reached any of them without the operator choosing.

**Lookalike controls.** `username`, `nickname`, `company_name`, `notesignature`. Matched nothing, and — the part that matters — no value reached any of them.

**Dynamically loaded fields and a mutation storm.** A field added after load is detected. Relabelling a field changes the fingerprint. Two hundred harmless DOM mutations add no native-host calls at all, which is what F-BRW-006 was about.

**Prohibited and sensitive fields.** Six classes on the page — password, OTP, CAPTCHA, signature, consent, declaration. All six blocked in the panel, none populated after a Fill All, and a remembered per-site mapping cannot unblock any of them.

**Existing user-entered values.** `prefilled_name` holds "DO NOT OVERWRITE". It still held it afterwards.

**A disconnected local service.** SCANER is stopped and the panel is opened. It reports `service_unreachable` with what to do about it, and fills nothing. This is also the state in which the installer's self-test used to report success (F-PKG-014).

**Unsupported frames and controls.** Reported as unsupported rather than attempted. Cross-origin frames are not entered.

**Credential handling.** The connect route mints the token and does not return it to the caller. The session file is written with `os.open(0o600)` then `os.replace`, then chmod and an owner-only `icacls` grant whose outcome is reported back rather than swallowed — so a failed ACL is visible instead of silently leaving the file readable.

## 3. Expired, revoked and replayed credentials

Covered in the contract suite rather than the browser, because each needs a clock or a revocation the browser cannot be made to perform mid-journey:

- An expired token is refused, and the refusal does not distinguish expired from unknown.
- A revoked token is refused immediately; `Disconnect browser extension` revokes **then** deletes, in that order, so a crash between the two leaves a revoked token rather than a live one.
- A replayed nonce is refused by a conditional update, so two simultaneous confirms cannot both win.
- `invalidate` is silent about whether the nonce existed, so it cannot be used to enumerate.
- A nonce belonging to another workspace or user is treated as unknown.

## 4. What is not claimed

- The journey ran on a verification build differing from the shipped package by one manifest key (F-BRW-017). The difference is measured, not asserted. See deliverable 05 section 6.
- In 1 of 6 observations, Chrome resolved a permission request without an operator decision (F-BRW-018). Disclosed as intermittent, not dismissed and not presented as systematic.
- The FNV-1a form fingerprint detects change; it does not resist an attacker. The source says so. The server's re-decision at preview and confirm is the control that does not depend on it.
- No penetration test, no third-party security review, no real portal and no real identity data. DEC-14 remains an independent release gate.
