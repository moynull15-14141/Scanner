# SCANER — Production Readiness Gates and Remaining Blockers

**After REC-06.** Verdict: **NO-GO for release.**
**CONDITIONAL GO for a supervised pilot** of the Windows Quick Insert
workflow and the browser autofill workflow, on the terms in §4.

---

## 1. Where the product stands

| | REC-05 (corrected) | REC-06 |
|---|---|---|
| Implementation, overall | 145.5/180 = 80.8% | **150.5/180 = 83.6%** |
| Implementation, core MVP | 135.0/145 = 93.1% | **140.0/145 = 96.6%** |
| Verification, runtime only | 105/180 = 58.3% | **110/180 = 61.1%** |
| Verification, runtime or test | 158/180 = 87.8% | **163/180 = 90.6%** |
| Core MVP, runtime or test | 140/145 = 96.6% | **145/145 = 100%** |
| Findings, unresolved | 33 | **25** |
| **P0 unresolved** | **4** | **0** |

The figures for REC-05 are the Architect's corrected ones, not the
agent-reported ones. Both are preserved in the matrix generator.

For the first time since REC-01 there are **no unresolved P0 findings**.
That is a real milestone and it is not the same as being ready to ship.

## 2. The gates

### G1 — DEC-14 authorization *(external, open)*

Unchanged and outside engineering's reach. No release, no real customer
processing, no portal interaction until it is granted.

### G2 — IP and privacy review *(external, open)*

Unchanged. The product now reads and writes into third-party Windows
applications and browser pages on the operator's behalf; that is a larger
privacy surface than REC-04's, and the review should see the companion's
refusal list and disclosures as part of it.

### G3 — The shipped extension, witnessed *(open, REC-08)*

**F-BRW-017.** No operator has been observed completing a fill with the
exact shipped package after a genuine permission grant. Every browser run to
date, REC-06's included, used the verification build. The difference between
the two is measured byte for byte and is small — but "small and measured" is
not "observed working".

*Closes when:* an operator-witnessed end-to-end run of the unmodified
shipped package, after a real grant, is recorded.

### G4 — The Chrome permission observation *(open, REC-08)*

**F-BRW-018.** In 1 of 10 recorded observations, Chrome returned success
from `permissions.request` with no operator decision. REC-06 added four more
observations, all pending; the record is 9 of 10 pending, 1 of 10
self-resolved. No root cause. §3 says repeated successful runs must not be
treated as proof of correction, and they are not being.

*Closes when:* twenty consecutive Chrome observations with no self-resolved
grant, or a determined root cause with a fix.

*Mitigation meanwhile:* a grant confers the ability to read the page, not to
fill it. Nothing is read or filled without detect, preview and explicit
confirm, and the server re-decides eligibility at preview and again at
confirm.

### G5 — Provenance in the browser panel *(open, REC-08)*

**F-BRW-019, new.** The Windows companion shows the operator which document
a value came from, and offers a chooser when a person holds more than one.
The browser panel does not, though the server now returns the provenance.
The safety property holds on both surfaces — the server refuses to mix
instances and refuses to choose between two current ones — but on the
browser the operator is not shown the choice.

*Closes when:* the panel displays per-value provenance and offers the
chooser.

### G6 — The companion on more than one machine *(open)*

Everything in deliverable 05 was observed on one machine, one Windows build,
one language, one display scale, against standard Win32 controls. That is
the friendly case for UI Automation. WPF, WinUI, Electron and Qt
applications expose different patterns, and some expose almost nothing.

*Closes when:* the journey is run on a second machine and against at least
one non-Win32 application framework, with the results recorded whether or
not they are good.

### G7 — A person pressing the buttons *(open)*

The runtime journey drives `companion/workflow.py`, which is the code the
panel's three fill buttons call. The panel was rendered with real data and
driven through its own widgets for person selection. Nobody has pressed
Fill This Field with a mouse.

*Closes when:* an operator-witnessed run of the panel itself is recorded.

### G8 — Scanner and mobile *(open, REC-07)*

Out of scope for REC-06 by the brief. 11 unresolved findings carry REC-07.

### G9 — Interface refinement *(open, REC-08)*

8 unresolved findings carry REC-08, including F-UX-003, which remains
**partially resolved** and is now counted as unresolved rather than closed.

### G10 — Later batches *(open)*

4 findings REC-09, 2 findings REC-10.

## 3. What is no longer blocking

| Was | Now |
|---|---|
| F-DESK-001 – 004, four P0s on the desktop surface | closed, with runtime evidence for each |
| F-DOC-001, three alias tables | one registry; generated copies checked |
| A document value released without a document (F-PRV-001) | refused at the shared service boundary, on every surface |
| Desktop credential reuse without verified ACLs | owner-only ACLs verified including inherited ACEs; provisioning refuses rather than warns |

## 4. Terms for a supervised pilot

If the owner chooses to pilot before G1 and G2 are granted, these are the
conditions engineering can support on the evidence in hand:

1. **Synthetic or the operator's own data only.** No third-party customer
   records. This is the standing constraint, not a new one.
2. **An operator present for every session.** Nothing in either surface is
   unattended, and the confirmation step assumes someone is reading it.
3. **Standard Win32 and browser targets.** Until G6, an application whose
   controls SCANER does not understand should be treated as out of scope
   rather than as a bug to work around.
4. **The shortcut enabled deliberately**, and disabled when not in use. It
   is off by default for this reason.
5. **Disconnect the companion when finished.** Revocation is a server-side
   action; deleting the file is not a disconnection.
6. **Report every surprise.** The seven defects this batch found were all
   found by using the thing, not by reading it.

## 5. Recommendation

REC-06 delivered what it was asked for: the four desktop P0s are gone, the
companion is genuinely functional against real Windows controls, the three
duplicated alias tables are one, and the provenance gap the addendum
described is closed at the one boundary every surface passes through.

The honest summary is that the product is now substantially implemented and
partially witnessed. The gap between 90.6% runtime-or-test and 61.1%
runtime-only is the gap between "we have good reason to believe this works"
and "we have watched it work" — and the things still in the second column
are mostly things that need a person, a second machine, or an authorization,
rather than more code.

**Recommended next:** REC-07 as the brief assigns it. G3, G4, G5, G6 and G7
should be scheduled deliberately rather than left to accumulate; four of the
five need an operator's time more than they need engineering's.
