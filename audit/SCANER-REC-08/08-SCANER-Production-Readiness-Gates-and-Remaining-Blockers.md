# SCANER — Production Readiness Gates and Remaining Blockers

**Deliverable 08 · SCANER-REC-08 · branch `recovery/REC-08`**

What still stands between SCANER and a pilot release, stated so that the
Product Owner can decide rather than be reassured.

**Verdict: NO-GO for production. GO for a supervised internal pilot on this
machine, with the limitations in §3 accepted in writing.**

---

## 1. The gates

| # | Gate | State | Owner |
|---|---|---|---|
| G1 | Core workflow functional end to end | **MET** — 83/83 UI journey, every section 19 step performed | — |
| G2 | Security model intact | **MET** — no boundary weakened; 517 backend tests, nothing deleted or disabled | — |
| G3 | No unresolved P0 findings | **MET** — 0 of 38 P0 findings unresolved | — |
| G4 | **MFA policy decision** | **NOT MET** | Product Owner |
| G5 | **Operator-witnessed browser verification** | **NOT MET** (F-BRW-017) | Product Owner |
| G6 | **Root cause of the self-resolving permission grant** | **NOT MET** (F-BRW-018) | Unassigned |
| G7 | **Physical scanner verification** | **NOT MET** (F-SCAN-001/002/004) | Product Owner + hardware |
| G8 | **Physical phone verification** | **NOT MET** (F-MOB-004/006/007) | Product Owner + device |
| G9 | **Packaging and installer** | **NOT MET** (F-PKG-005/006/013) | REC-09 |
| G10 | **Backup and restore** | **NOT MET** — C39 at 0.50 | REC-09 |
| G11 | **OCR quality on real documents** | **NOT MET** (F-OCR-002/008) | REC-10 |
| G12 | Second-machine compatibility | **PENDING** — one machine available | Product Owner |
| G13 | DEC-14 authorization, IP and privacy review | **NOT MET** — external gates, unchanged since REC-03 | Product Owner / counsel |
| G14 | Native-speaker Bangla review | **NOT MET** | Product Owner |
| G15 | Screen-reader and keyboard-only pass | **NOT MET** | Product Owner |

Eleven of fifteen gates are not met. None of the eleven is a defect in the
code this batch wrote; they are, in order, a policy decision, two things
that need a person watching, two that need hardware, two assigned to later
batches, one external review, and three owner checks.

---

## 2. The blockers, in detail

### G4 — the MFA release gate (C35, F-MFA-001 resolved, gate open)

Section 17 asked for an audit of the MFA capability and its release gate,
and said not to mark it closed without policy and runtime evidence.

**What is true now.** TOTP is complete, correct and, since this batch,
reachable: an operator enrols through the Sign-in security workspace, is
challenged after their password, gets ten single-use recovery codes, and an
administrator can reset the factor through an audited endpoint. Replay is
refused, attempts are throttled, the secret is encrypted at rest, and a
restore deliberately does not clear `user_mfa` — clearing it would turn a
restore into an MFA bypass. All of it is runtime-verified through the
interface.

**What is not true.** *Nothing in SCANER can require a second factor.*
There is no workspace setting, no role rule and no policy: an account that
never enrols signs in on a password alone, for ever. The PRD requires MFA
under C35. Implemented-and-optional is not the same as required.

`test_rec08_mfa_surface.py` asserts this as a fact rather than leaving it
as an impression, so that making MFA mandatory has to change that test
deliberately.

**The decision is the owner's**, and it is one of:

1. **Require it.** Add a workspace policy (*"every administrator must
   enrol"* or *"every user must enrol"*) with a grace period and an
   enforcement point. Roughly a day's work plus verification.
2. **Defer it in writing.** A recorded decision that the pilot runs with
   optional MFA, with a date to revisit. This is legitimate for a
   single-operator local-first pilot and illegitimate if the workspace is
   ever shared.
3. **Leave it as it is and say nothing.** Not acceptable; it is the state
   the brief forbids.

### G5 / G6 — the browser gates

Deliverable 04 §1.3 and deliverable 05 §6. In short:

* The **exact shipped package** was driven 60/60 in both browsers, with the
  inline surface 15/15 and the provenance chooser 19/19 in each. Every run
  was driven by the debugging protocol, so **no person has watched it**
  (G5).
* The self-resolving permission grant reproduces in **both** browsers, the
  visible-prompt hypothesis is refuted, removing the allowlist flag does
  not stop it, and the **root cause is unknown** (G6).

Because of G6, one further statement belongs here: under remote debugging,
earlier batches' passing assertions that the permission grant waits for the
operator are **not trustworthy evidence**. C25 is held at its accepted
provisional 0.50 at tier T, exactly as section 14 instructs.

### G7 / G8 — hardware

Seven REC-07 findings are partially resolved and stay unresolved. The code
defects behind them are corrected and verified by every means this
environment offers; what they ask for is a physical scanner with a recorded
make and model, a second scanner, a real phone on an isolated network, and
a person scanning a code with a camera. None exists here.

This batch added two things in that area and claims nothing more:

* The capture page's **own JavaScript** was executed in a desktop browser
  against the product's real HTTPS listener (13/13). That is frontend
  evidence, not phone verification.
* A scanner offering only BMP is now refused **before** the paper moves
  rather than failing at storage afterwards (F-SCAN-011). The vault's
  accepted formats were deliberately **not** broadened.

### G9 / G10 / G11 — later batches

`F-PKG-005`, `F-PKG-006`, `F-PKG-013` (REC-09), `F-PDF-008` (REC-09),
`F-OCR-002`, `F-OCR-008` (REC-10). Six findings, none touched by this
batch, none regressed. C39 (offline sync and deployment, including working
backup and restore) remains at 0.50.

### G13 — the external gates

Unchanged since REC-03: DEC-14 authorization, the intellectual-property
review and the privacy review are outside engineering and outside every
recovery batch.

---

## 3. Limitations a pilot must accept in writing

If the Product Owner authorises a supervised internal pilot, these are the
sentences being signed:

1. **Multi-factor authentication is optional.** Anyone with the password
   gets in.
2. **The browser extension has never been watched by a person**, and a
   permission grant sometimes resolves itself for reasons nobody knows.
3. **No physical scanner and no phone have ever been used.** Those paths
   are verified against synthetic devices only.
4. **Quick Insert is verified on two UI frameworks**, native Win32 and
   Chromium, on **one machine**. Nothing is claimed about any other
   application.
5. **Backup and restore do not work** to the standard C39 requires. There
   is no tested recovery path.
6. **There is no installer.** The application runs from the repository.
7. **OCR quality on real documents is unmeasured.** The owner's own test —
   a photographed NID at 37.1% mean confidence — is what OCR looks like on
   an uncropped, rotated, low-contrast photograph, and the interface now
   says so rather than presenting the result as a reading.
8. **The Bangla has not been read by a Bengali speaker.**
9. **No screen reader has been run.**
10. **One person at a time.** Concurrency was measured to 16 simultaneous
    requests after the pool fix; nothing above that, and no multi-user
    load, has been tested.

---

## 4. What improved, measured

| | REC-07 accepted | REC-08 |
|---|---|---|
| Overall implementation | 152.0 / 180 = **84.4%** | 152.0 / 180 = **84.4%** |
| Core MVP implementation | 140 / 145 = **96.6%** | 140 / 145 = **96.6%** |
| Runtime-verified coverage | 110 / 180 = **61.1%** | **131 / 180 = 72.8%** |
| Core runtime-verified | 110 / 145 = 75.9% | **125 / 145 = 86.2%** |
| Runtime or test | 163 / 180 = 90.6% | 163 / 180 = 90.6% |
| Findings | 133 | **149** |
| Fully resolved | 110 | **133** |
| Unresolved | 23 | **16** |
| P0 unresolved | 0 | **0** |
| Backend tests | 463 | **517** |

**The implementation score did not move, and that is the honest number.**
The scale has one step between Partial and Complete and none inside
Complete. This batch fixed eleven defects inside capabilities already
scored 1.00 — settings that enforced nothing, a PDF viewer that had never
rendered in a production build, an OCR highlight that drew an invisible
box, a second factor with no interface, a connection pool of five, four
Quick Insert defects that only appeared when the panel was driven through
its own buttons. None of that can appear in a score that was already 1.00.
It appears in the register, which is why section 21 asks for the two to be
reported separately.

What *did* move is the thing this batch was for: the proportion of SCANER
that has been **watched working** rather than inferred from a test, from
61.1% to 72.8% of total capability weight, and from 75.9% to 86.2% of the
core.
