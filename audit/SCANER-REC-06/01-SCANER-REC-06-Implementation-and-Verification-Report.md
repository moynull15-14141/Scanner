# SCANER-REC-06 — Implementation and Verification Report

**Mission:** Windows Desktop Companion & System-wide Smart Autofill
**Baseline:** `f772e77` (`recovery/REC-05`, accepted with limitations)
**Branch:** `recovery/REC-06`
**Repository:** https://github.com/moynull15-14141/Scanner.git
**Target capability:** C41 (P0, weight 5)

---

## 1. What this batch was asked for, and what it delivered

The brief named nine findings: F-DESK-001 through F-DESK-008 and F-DOC-001.
All nine are closed on recorded evidence. Addendum 01 named a tenth problem
that had no finding ID yet — a browser form that received passport values
while the panel said no documents were linked. That is F-PRV-001, and it
was real.

C41 moves from 0.00 to 1.00 at verification tier R. Section 9 forbids
awarding that for a prototype or an incomplete execution, so the claim is
made item by item against the list C41's own *Remaining work* column
carried, and the matrix generator refuses to build unless every item has a
passing runtime observation behind it.

| | REC-05, agent-reported | REC-05, Architect-corrected | REC-06 |
|---|---|---|---|
| Implementation, overall | 148.0/180 = 82.2% | **145.5/180 = 80.8%** | **150.5/180 = 83.6%** |
| Implementation, core MVP | 137.5/145 = 94.8% | **135.0/145 = 93.1%** | **140.0/145 = 96.6%** |
| Verification, runtime only | 110/180 = 61.1% | **105/180 = 58.3%** | **110/180 = 61.1%** |
| Verification, runtime or test | 158/180 = 87.8% | **158/180 = 87.8%** | **163/180 = 90.6%** |
| Core MVP, runtime or test | 140/145 = 96.6% | 140/145 = 96.6% | **145/145 = 100%** |

| Gap register | REC-05 corrected | REC-06 |
|---|---|---|
| Total findings | 111 | 125 |
| Fully resolved | 78 | 100 |
| Partially resolved | 1 (F-UX-003) | 1 (F-UX-003) |
| Open | 32 | 24 |
| **Unresolved** (partial + open) | **33** | **25** |
| P0 unresolved | 4 | **0** |

Backend suite 334 → **368 passing**. Companion suite **91**, new. Browser
matcher **31**, unchanged. Edge **60/60**, Chrome **60/60**. Windows runtime
journey **48/48**. Companion credential security **11/11**.

---

## 2. The governance corrections (§2)

### The counting was wrong, and had been since REC-03

Every register generator used one predicate:

```python
def resolved(row) -> bool:
    return row["status"].startswith(("RESOLVED", "PARTIALLY RESOLVED"))
```

A partially resolved finding counted as a closed one. The error was small —
one finding — but it ran in the direction that flatters the work, and it had
run for three batches. Registered as **F-GOV-001**.

`gen_register_v6.py` now counts three states and reports *unresolved* as
partially resolved plus open. Recounting the accepted v5 register under the
corrected rule gives 111 / 78 / 1 / 32 — the Architect's figures exactly —
and the script asserts that rather than printing it, so a future change that
breaks the arithmetic cannot produce a register.

F-UX-003 remains partially resolved and is carried as such, named explicitly
in the generator's `REMARKS`.

### C25 is held at 0.50 and tier T

The v5 matrix recorded C25 Complete at 1.00, tier R, on the strength of two
real browser journeys. The Architect's provisional acceptance holds it at
0.50 and T until the shipped extension workflow (F-BRW-017) and the
permission issue (F-BRW-018) are resolved. That correction is applied to the
REC-05 columns themselves, so every REC-06 comparison is against the
corrected baseline.

REC-06's browser re-run does **not** close either finding. It used the
verification build and the same operator-granted permission path REC-05
used. C25 therefore does not move in this batch either.

### The agent-reported figures are preserved

`gen_matrix_v6.py` reads the v5 scores and tiers into `AGENT_REPORTED`
before applying the correction, and prints both sets. A correction that
erases what was previously claimed cannot itself be audited.

---

## 3. The addendum: how a passport number reached a form with no passport

### What was wrong

`_readiness` in `modules/profiles/router.py` reached its document checks
only when `field.scope == "document"`. `scope` arrives in the request body.
A document-level key — `document_number`, `issue_date`, `expiry_date` —
written with `scope="person"` skipped the currency, expiry, lifecycle and
evidence-accessibility checks entirely and became reusable on verification
alone. Nothing validated `scope` either; any string was accepted.

So the strongest data-integrity rule in the product — a document value comes
from a document — could be bypassed by the caller, on every surface at once,
by saying the field was person-level.

### Why nobody noticed

REC-05's own browser verification harness wrote every field at person scope.
It manufactured the state rather than catching it, and the REC-05 report
inherited that confidence. Registered as **F-EVD-002**.

### What was done

The level of a field now comes from `src/shared/field-registry.json` through
`core/field_registry.py`, not from the caller. Unknown keys resolve to
person level — an approved custom field, never a document one.

- `_readiness` enters its document branch whenever the registry says the key
  is document-level, whatever the caller claimed. A row already in a
  database from before the fix fails closed with
  `document_field_without_document_instance` and is not proposed.
- `set_field` refuses a document-level key with no link (422
  `profile.document_field_requires_instance`), refuses a passport field on
  an NID (422 `profile.field_not_valid_for_document_type`), and validates
  scope (422 `profile.invalid_scope`).
- The three duplicated proposal loops — PDF, browser, desktop — were
  converged onto `contract.propose`, so the rule cannot reach one surface
  and miss another. `propose` blocks `multiple_document_instances` and
  `mixed_document_instances`, returns per-target provenance, folds it into
  the binding hash, and `confirm` reports `document_instance_changed` when
  the link differs at confirmation time.

### How it was proved

`tests/test_rec06_provenance.py`, 20 passing, covering every fixture the
addendum lists: a person with no documents, a person with two passports,
current, expired and superseded instances, another person's document,
unverified and conflicting values, an NID/passport field-type mismatch, and
a document changed after the preview. One case is parametrised over
`browser_dom`, `windows_uia`, `quick_insert` and `pdf_acroform`.

And then the live evidence: the browser re-run failed 59/60 in both Edge and
Chrome on exactly `document_number`, `issue_date` and `expiry_date`, because
the REC-05 fixture wrote them at person scope and the shared service now
refuses that. The fixture was corrected to link a current passport; both
browsers returned to 60/60. That failing run is the clearest thing in this
batch: the defect reproduced, and the fix caught it on a surface REC-06 was
not rebuilding.

---

## 4. The companion

The four P0s were all real on reading, and all of a kind — code that looked
like it worked:

| Finding | What it actually was |
|---|---|
| F-DESK-001 | `focused_control()` returned a **dict**; every caller treated it as a control |
| F-DESK-002 | the password guard read `is_password` off that dict with `getattr`, which on a dict is always `False` |
| F-DESK-003 | `set_value` was never called; the panel wrote to a Python attribute and called it a fill |
| F-DESK-004 | the adapter had its own `BLOCKED` regex and its own `ALIASES`, and never asked the server anything |

The sketch was replaced rather than patched. The modules, and what each is
responsible for:

- **`uia.py`** — real UI Automation through comtypes. Elements come back as
  `Control` objects with identity, supported patterns, state and read-back.
  `is_password` returns `True` when the property cannot be read: an unknown
  security classification is not an invitation to type into it.
- **`insertion.py`** — compiles the policy the server publishes and refuses
  in a fixed order, with no branch that passes by default. An insertion is
  reported only after the control is read back and found to hold the value.
- **`hotkey.py`** — one opt-in shortcut, conflict-checked before it is
  claimed, always released.
- **`workflow.py`** — the controller the panel sits on. Captures the target
  *before* the panel can take focus, shows matching rather than applying it,
  previews on the server, and binds each insertion to the identity recorded
  at preview time.
- **`clipboard.py`** — one approved value, for an unsupported but ordinary
  destination only, disclosed and cleaned up.
- **`quick_insert.py`**, **`__main__.py`** — the panel and the entry point.
- **`windows_uia.py`** — kept as a shim forwarding to `uia.py`, with its own
  defects recorded in its docstring. Nothing was deleted.

A detail worth naming, because it is the kind of check that looks thorough
and proves nothing: `confirm_and_insert` originally re-derived the control's
identity at insertion time, so `insert()` compared the control with itself
and passed every time. Each preview row now stores
`identity_at_preview`, and the binding is built from that.

---

## 5. One registry, two matchers that agree

F-DOC-001 was three alias tables. `src/shared/field-registry.json` is now
authoritative: 19 fields, each with level, type, English and Bangla aliases,
autocomplete tokens, disqualifiers, permitted document types, plus the
confidence tiers both matchers use. The backend and the companion read it
directly; `generate_field_artifacts.py` generates the extension's
`field-registry.generated.js` and both `aliases.json` files, and `--check`
fails if a copy has drifted. `fields.js` refuses to match at all without the
generated module.

The parity test found a real disagreement before it was finished: `Passport
No.` scored 0.85 in the browser and 0.95 on the desktop, because the desktop
`normalise` folded every punctuation mark and the browser's does not. The
desktop matcher is now a port of the browser's — comment included — and both
normalise in NFC. `test_parity_with_browser.py` runs the live browser
matcher under Node and the desktop matcher over the same 39 labels and
compares source key, confidence and ambiguity.

The 31 inherited browser matcher tests pass unchanged. The semantics did not
move; the desktop's were brought to meet them.

---

## 6. Defects this batch found by running things

Seven defects were invisible to the test suite and visible the moment real
Windows controls and a real clipboard were put in front of the code.

| ID | What happened | Severity |
|---|---|---|
| F-DESK-009 | `GetCurrentPattern` returns `IUnknown`; untyped, every property raised, `read_only` failed closed, **no real control was writable** | P0 |
| F-DESK-010 | `control_type` read the localized string — `"edit"` is not `"Edit"` — so **nothing matched the insertable set**, in any locale | P0 |
| F-DESK-011 | `top_level_window` used the control's own handle, so "fill this window" found **zero** descendants | P1 |
| F-DESK-012 | a Windows STATIC label is a UIA `Text` element with a legacy pattern, and a legacy write **erased the caption** | P0 |
| F-DESK-013 | `GlobalAlloc`'s handle truncated to 32 bits; the clipboard fallback **wrote to address zero** on first real use | P1 |
| F-DESK-014 | the clipboard clean-up **restored the previous approved value** | P1 |
| F-DESK-015 | a Submit button was refused for being "read-only" — true, and useless | P3 |

F-DESK-012 is the one that matters most. Read-back would have reported the
field as not inserted, correctly — but the label was already gone. That is
the difference between reporting a failure and not causing one.

Every one of these passed every unit test, because `SyntheticControl` has
real attributes, a real value and no handles to truncate. A test double
cannot exhibit a defect that exists in the gap between the double and the
thing.

---

## 7. Verification

### Windows runtime (§9)

48 of 48 observations, repeated across consecutive runs. The ten-step
journey: encrypted SCANER, companion connected, a synthetic Windows form
with native Win32 controls, an ordinary field focused, Quick Insert invoked
**through the registered shortcut** — `RegisterHotKey`, `keybd_event`
through the OS input queue, and the run waits for Windows to deliver
`WM_HOTKEY` — the verified person selected, matching and provenance
inspected, preview with every control observed still empty, confirmation,
and ten values read back through UI Automation and again through the Win32
window text.

All three fill modes, each observed separately. 24 negative observations.
Full detail in deliverable 05.

### The rest (§10)

| Check | Result |
|---|---|
| Backend suite | **368 passed** (334 at REC-05) |
| Companion suite | **91 passed** (new) |
| Browser matcher | **31 passed**, unchanged |
| Extension package | PACKAGE VALID, `host_permissions: []` |
| Generated artifacts | current (registry 1.0.0) |
| Frontend | typecheck clean, production build written |
| Extraction accuracy | 53/78 correct, **0 wrong**, 7/7 abstentions (REC-04: 51/78) |
| Edge 159 / Chrome 159 | **60/60 each** |
| Credential security, revocation, restart | **11/11** |

No test was deleted, skipped or weakened. One inherited test —
`test_ph1205b.py::test_companion_real_profile_path` — was rewritten: it
searched `__main__.py` for the string `fetch_profiles`, which was the only
way to ask "is the real path wired up?" when the companion was a sketch. It
now asks the question directly, of the workflow and the panel.

---

## 8. What was not verified

Stated plainly, because the brief asks for genuine evidence and explicit
limitations, not for a clean page.

1. **The panel's three fill buttons were not clicked by a person.** The
   runtime journey drives `companion/workflow.py`, which is the code those
   buttons call, and the panel was rendered during the run with a person
   selected and twenty rows listed, through its own widgets. What has not
   been observed is a human pressing the buttons.
2. **F-BRW-017 is not closed.** The browser re-run used the verification
   build. No operator-witnessed run of the exact shipped package after a
   genuine permission grant has happened.
3. **F-BRW-018 is not closed and has no root cause.** The re-run added four
   more observations of the permission step, all pending, bringing the
   record to 9 of 10 pending and 1 of 10 self-resolved. §3 says repeated
   successful runs alone must not be treated as proof of root-cause
   correction, and they are not being: the required verification still asks
   for twenty consecutive Chrome observations.
4. **The browser panel does not show document provenance.** The server
   returns it; the panel does not display it, and offers no chooser when a
   person holds more than one current document. F-BRW-019, REC-08.
5. **Two current document instances cannot be produced through the API**, so
   the `multiple_document_instances` refusal is covered by test rather than
   by runtime observation. `select-current` demotes the previous instance.
   Recorded in the journey as what it is.
6. **The companion was exercised on one machine**, one Windows build, one
   language, one display scale. UIA providers vary by application; the
   synthetic form uses standard Win32 controls, which is the friendly case.
7. **No elevated target was tested.** The refusal path exists
   (`target_process_not_accessible`) and is not runtime-observed, because
   testing it means running something elevated, which §7 and the standing
   constraints put out of scope.

---

## 9. Commits

| Commit | What it did |
|---|---|
| `79ce1d2` | the addendum investigation and the provenance fix |
| `09eae61` | the companion, and two matchers made one |
| `880e15f` | four defects a synthetic window found |
| `88425d7` | the §9 runtime journey |
| `0e2ef19` | the §10 regression and the browser re-run |
| `9c796bc` | REC-05's evidence restored, and `--evidence-dir` |
| `2750886` | the matrix and the register |

Working tree clean. Baseline `f772e77` unchanged; no history rewritten, no
branch deleted, no force-push.

---

## 10. Recommendation

**NO-GO for release. CONDITIONAL GO for supervised pilot of the Windows
Quick Insert workflow**, on the same terms REC-05 recommended for the
browser, and with the same external gates outstanding (DEC-14 authorization,
IP and privacy review).

What has changed since REC-05 is the thing that was missing: there are no
unresolved P0 findings, and the desktop surface that had four of them now
has runtime evidence for every action it offers. What has not changed is
that two browser findings remain open on honest grounds, the panel's buttons
have not been pressed by a person, and the companion has been seen working
on exactly one machine.

Deliverable 08 lists the gates.
