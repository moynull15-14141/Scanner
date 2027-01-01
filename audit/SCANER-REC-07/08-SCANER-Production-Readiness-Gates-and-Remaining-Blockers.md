# SCANER — Production Readiness Gates and Remaining Blockers

As of `recovery/REC-07`. Supersedes the REC-06 edition; every gate that was
open there is still open unless this document says otherwise.

**Verdict: NO-GO for release. CONDITIONAL GO for supervised pilot.**

---

## 1. Where the numbers stand

| Measure | REC-06 | REC-07 |
|---|---|---|
| Overall implementation | 83.6% | **84.4%** |
| Core MVP implementation | 96.6% | **96.6%** |
| Runtime-only verification | 61.1% | **61.1%** |
| Runtime-or-test verification | 90.6% | **90.6%** |
| Core MVP runtime-or-test | 100% | **100%** |
| Unresolved findings | 25 | **23** |
| P0 unresolved | 0 | **0** |

Core MVP did not move because nothing in this batch's scope is classified
in-scope: C05 and C06 are both Deferred (post-pilot). A batch can do a great
deal of work and leave that figure untouched, and this one did.

---

## 2. Release gates

### G1 — Hardware acquisition has never happened · **OPEN · blocks release**

No page has come off a physical scanner. The code path exists, reaches COM,
and is correct as far as anything here can show, but the first real
acquisition in the world will be the first real acquisition ever attempted.

*Closes when:* a scanner is attached, `stisvc` is running, and the twelve
scanner steps of deliverable 09 pass with a make and model recorded.
*Findings:* F-SCAN-001, F-SCAN-002, F-SCAN-004.

### G2 — No phone has ever paired · **OPEN · blocks release**

The capture service has only been reached over loopback by a Python client.
No handset, no browser execution of the capture page, no camera reading a QR
code.

*Closes when:* the twelve mobile steps of deliverable 09 pass from a real
phone over an approved network.
*Findings:* F-MOB-004, F-MOB-006, F-MOB-007.

### G3 — LAN capture cannot actually be reached · **OPEN · needs a decision**

This machine is on a network Windows classifies **Public**, the session is
not elevated, and §6.2 forbids automatic firewall modification. There is no
inbound rule for the capture port, so no device on the LAN could reach it
even if one were available.

*Closes when:* the owner authorises an inbound rule scoped to the capture
port on a private profile, or designates an isolated test network.
*This is an authorization decision, not an engineering task.*

### G4 — The device workspace has never been used · **OPEN · blocks release**

The frontend typechecks and builds and every endpoint behind it is verified.
Nobody has clicked the controls.

*Closes when:* an operator acquires a document from the workspace and
accepts a mobile transfer through it. Ten minutes of somebody's time.
*Finding:* F-UX-003.

### G5 — TWAIN is unsupported · **OPEN · disclosed limitation**

Honest refusal, permitted by §5.6. The operating system is not the blocker:
the TWAIN DSM is present. A Python binding would be a new dependency needing
approval, and there is no source to talk to.

*Closes when:* either a binding is approved and a source exists, or the
product decides TWAIN is out of scope and the matrix records that.

### G6 — Browser gates, carried forward · **OPEN · blocks release**

Unchanged from REC-06 and untouched here, as §11 requires. F-BRW-017
(shipped-package verification after a genuine permission grant, witnessed),
F-BRW-018 (the intermittent Chrome self-resolved grant — twenty successful
observations would be supporting evidence, not proof), F-BRW-019 (browser
provenance display). REC-08.

### G7 — Desktop companion gates, carried forward · **OPEN · blocks release**

Human-operated Quick Insert verification; second-machine verification;
non-Win32 application verification. REC-08 onwards.

### G8 — DEC-14 authorization, IP and privacy review · **OPEN · external**

Standing external gates since REC-03. Not an engineering matter.

### G9 — Penetration testing · **OPEN · external**

No adversarial testing has been performed against any surface, including the
new capture service. Every negative case in deliverable 04 is a well-formed
request doing something it is not allowed to do; nobody has fuzzed it,
attempted a downgrade, or replayed a handshake.

### G10 — MFA · **OPEN · carried forward**

Unchanged since REC-03.

---

## 3. Gates this batch closed

| Gate | Was | Now |
|---|---|---|
| Scanner device selection was impossible | Release blocker | Closed in code, verified; hardware proof pending (G1) |
| The real WIA path could not store a page at all | Not previously known | Closed — F-SCAN-007 |
| Colour scans would have been one-bit dithers | Not previously known | Closed — F-SCAN-008 |
| Real acquisition would have failed with an unnamed HRESULT | Not previously known | Closed — F-SCAN-009 |
| Discovery could return a 500 | Release blocker | **Closed and verified in the exact condition asked for** |
| Mobile upload had no size bound | Release blocker | **Closed and verified** |
| A revoked pairing could be approved back into life | Not previously known | Closed — F-MOB-008 |
| Enabling mobile capture exposed the whole backend | Architectural concern | Closed structurally |
| The Devices tab reported fabricated diagnostics | Trust concern | Closed |

---

## 4. Risks a pilot operator should be told about

1. **The first physical scan is untested ground.** If a scanner behaves
   unexpectedly the symptom will most likely be a named 422 or a named
   `scanner.*` error rather than a crash, because every path was written to
   refuse rather than guess — but that is a design intention, not an
   observation.
2. **A BMP-only scanner will acquire and then fail at storage**, with
   `document.unsupported_type`. The acquisition is wasted, the paper has
   already moved. Known, documented in deliverable 02, not fixed: adding BMP
   to the accepted signatures is a documents-module decision.
3. **Mobile capture is off by default and stops on its own.** It cannot be
   left on by accident. If it is on and unreachable, that is G3, not a fault.
4. **Accepting a transfer verifies nothing.** The interface says so where
   the operator can see it, and three tests and two journeys assert it, but
   an operator who assumes otherwise would be wrong in a way that matters.
5. **A cancelled acquisition briefly reports no result.** F-SCAN-010. The
   pages are in the vault either way.

---

## 5. What must be true before release

1. G1 and G2 closed with recorded hardware — a scanner with a make and
   model, and a phone with a make, model and browser.
2. G4 closed by an operator, not a script.
3. G6 and G7 closed in REC-08 or later.
4. G8 and G9 closed externally.
5. Every finding still partially resolved either resolved or accepted as a
   documented limitation by the Main Architect.
6. No P0 unresolved. (Currently satisfied and worth keeping.)

---

## 6. What must not happen

* No release on the strength of synthetic-adapter evidence. The synthetic
  scanner writes `SYNTHETIC SCAN -- NOT A REAL DOCUMENT` on every page
  precisely so that this cannot be done by accident.
* No enabling of mobile capture on a public network in a pilot.
* No firewall, router or tunnel change without the owner's separate
  authorization.
* No real customer documents on any channel until G1, G2, G8 and G9 close.
* No upgrading of C05 or C06 to runtime-verified until something physical
  has been verified.
