# SCANER — Browser and Quick Insert Completion Report

**Deliverable 04 · SCANER-REC-08 · branch `recovery/REC-08`**

Sections 14 and 15 of the brief. What the browser extension and the Windows
Quick Insert panel now do, what was found while making them do it, and what
is still outstanding.

---

## Part One — The browser extension (section 14)

### 1.1 What it had to stop being

Section 14: *"Treat the browser extension as a genuine product interface,
not an API test panel."* The accepted baseline's panel listed endpoints and
raw identifiers. Three things changed.

**Provenance (F-BRW-019).** The preview screen showed no source at all for
any proposed value, and an ambiguity between two eligible documents was
described only by a raw `link_id`. The integration contract gained
`describe_instances(db, *, profile)`, which returns per link:

```
link_id · document_title · document_type · role · is_current
        · status · state · expires_at
```

`propose` and `confirm` now carry `provenance_detail`, and the panel renders
a **From** column reading, for example, `Passport 2025 · passport_like ·
current`. A chooser offers the eligible instances by name.

The descriptors are deliberately **outside the binding hash**. Retitling a
document must not invalidate a preview the operator is in the middle of
confirming; changing *which instance* a value comes from must. That
distinction is proved by a test that retitles a document (preview survives)
with an instance-change control (preview dies).

Eight tests in `test_rec08_autofill_provenance.py`, with a negative control
in which **all eight fail** against the old contract.

**The inline surface (F-BRW-008).** The finding described a confirm button
accumulating in an inline panel — and that panel did not exist. REC-05's
commit `a787fce` had removed the surface that `6159296` added. Saying so is
part of the answer: the defect could not occur in the shipped extension.

Section 14 requires an inline Smart Autofill, so it was built fresh with
the defect designed out:

* the in-page element is a **value-free trigger** — no proposed value and
  no confirmation control ever enters the page;
* exactly **one node per frame** is created and re-used, so nothing can
  accumulate;
* a suggestion is retired on navigation, on relevant DOM change and on
  source-version change;
* the host element's `cssText` starts with `all: initial` so a page's own
  styles cannot reshape it, and the ordering of that declaration matters —
  it was wrong once and the panel inherited the page's fonts.

`verify_inline_autofill.py`: Edge **15/15** over three consecutive clean
runs, Chrome **15/15**.

**Dynamic forms.** Multi-step forms, SPA navigation, dynamically added
fields, relabelled fields, values changed between preview and confirmation,
form replacement and origin change are each exercised in the 60-step REC-05
journey, which was re-run against the changed extension: Edge 60/60,
Chrome 60/60.

### 1.2 What the verification found

**F-BRW-020 — the service worker dropped the provenance it was sent.** The
preview projection in `background.js` did not forward `provenance_detail`,
so the new From column read "source not reported" on every row. The server
described the source correctly; the worker discarded the description. No
backend test and no screenshot would have caught this: the column was
there, populated with an honest admission that it had nothing to show. Only
driving the real extension found it.

**Three harness defects**, all of one kind: settling on "the table has
rows" is satisfied by the previous round's content. The scripts read stale
tables and twice reported that the product had ignored the operator's
choice when it had not. The preview is now discarded and the result cleared
before each round, the panel's own state object is the authority on what
the server answered, and the rendered table is read only for what it
renders.

**One harness defect misreported as a browser limitation.**
`verify_inline_autofill.py` passed `--load-extension` to Chrome, which
REC-05 had already recorded as loading the extension in a state whose pages
do not render. The script had called that an environment limitation. It was
not; it was a bug in the script. Chrome now runs 15/15 beside Edge.

### 1.3 The shipped package, and the two findings that stay open

The package that was driven is the package that ships.
`package_extension.py validate` reports **PACKAGE VALID**, permissions
`activeTab, scripting, nativeMessaging, sidePanel, storage, tabs`, and
`host_permissions` **empty**. No manifest was modified and no permission
was granted behind the test.

| | Edge 159.0.4402.78 | Chrome 159.0.8154.113 |
|---|---|---|
| REC-05 journey, shipped package | 60 / 60 | 60 / 60 |
| Inline Smart Autofill | 15 / 15 | 15 / 15 |
| Provenance and chooser | 19 / 19 | 19 / 19 |

**F-BRW-017 is PARTIALLY RESOLVED.** Every one of those runs was driven by
the debugging protocol. Section 14 asks for *"at least one genuine
operator-witnessed end-to-end journey per supported browser"* before
claiming exact shipped-package runtime verification. That is the only
outstanding step, and it is item 1 of deliverable 09.

**F-BRW-018 is PARTIALLY RESOLVED, and is larger than it was.** The
investigation is in deliverable 05 §6. In short: the unexplained
self-resolving permission grant happens in **both** browsers, the
visible-prompt hypothesis is refuted by Edge, removing the allowlist flag
does not stop it, and the root cause is **not established**. Section 14
says that twenty successful observations are supporting evidence and do not
replace root-cause analysis, and that if the cause remains unknown the
finding and the fail-closed safeguards are retained. Both are retained, and
**C25 is not raised from its accepted provisional 0.50 at tier T**.

One consequence is recorded plainly because it affects earlier batches:
under remote debugging, a passing assertion that "the grant waits for the
operator" is not trustworthy evidence.

### 1.4 Registry, exactly as authorised

The Phase J authorization permitted two HKCU keys and attached eight
conditions. Each is accounted for:

| Condition | How it was met |
|---|---|
| Inspect and preserve any pre-existing registration | `evidence/browser/registry-before.json`: Chrome held four unrelated hosts, Edge held none, `com.scaner.host` absent from both |
| Register only the verified SCANER manifest | One manifest, written by the script from the validated package |
| Verify executable path and permitted extension identities | Both checked before registration |
| Disposable profiles, synthetic data only | Every run used a fresh profile directory, discarded after |
| No unrelated keys, policies or permissions | Only the two named keys were written |
| No elevation, no system-wide installation | HKCU only; the session is not elevated |
| Restore the original state, including on failure | Cleanup runs in a `finally` |
| Verify and document cleanup | `registry_restored: true`, `scaner_host_absent: true`, plus an independent PowerShell read afterwards |

No real visa portal was contacted. Every form driven was a synthetic page
served from the harness.

### 1.5 Security properties, unchanged and re-asserted

Nothing in this batch weakened the REC-05 model: scoped tokens bound to
workspace, profile, tab, origin, frame and preview; previews invalidated on
navigation, relevant DOM change, source-version change and session
revocation; no auto-submit; no password, PIN, OTP, CAPTCHA, signature or
consent field ever filled; no silent overwrite of an existing value; no
automatic verification. The browser matcher's 31 tests pass.

---

## Part Two — Windows Quick Insert (section 15)

### 2.1 The redesign, and what it did not touch

Section 15 is explicit: redesign the panel **without replacing the verified
UI Automation engine**. `quick_insert.py` was rewritten; `uia.py` was not
touched, and `insertion.py` changed by one bounded retry loop.

The panel now has three zones and one status line:

```
SCANER                          ← identity and connection
Fill from                       ← person search and selection,
                                   then the document instance
Fields in this window           ← field · confidence · source · status
What SCANER would type          ← field · value · source · note
<status>                        ← one line, always the latest thing said
```

The three actions section 15 requires are retained: **Fill This Field**,
**Fill Selected Fields**, **Fill All Matched in This Window**.

### 2.2 Four defects that only a widget-driven run could find

`verify_quick_insert_panel.py` drives the panel through its own widgets —
`Entry.insert`, `Button.invoke()`, `event_generate` — and never calls the
methods behind them. Section 15 asks for exactly this: *"test the actual
panel buttons through normal interaction rather than calling their
underlying Python methods directly."*

**The first run scored 11/15.** REC-06's accepted evidence had gone through
the method seam, and four real defects were behind it.

| Finding | What happened | Why it was invisible before |
|---|---|---|
| F-QI-001 | Confirm always returned `focus_changed` and inserted nothing | Clicking a panel button makes the panel the foreground window; the safety check was right and nothing restored the captured destination |
| F-QI-002 | The field table listed one row | `choose_person` called `detect_focused()`; REC-06's harness called `detect_form()` itself |
| F-QI-003 | A successful insertion was reported as failed | One immediate read-back; the Chromium provider returns `''` at 0 ms and the value at 50 ms |
| F-QI-004 | Detection enumerated the panel | `top_level_window` fell back to the live foreground for a control whose provider reports handle 0 |

A fifth, smaller one: the status line was overwritten after Confirm by the
re-render, so the result sentence was replaced by "0 ready to fill". The
order was corrected so the result is the last thing said.

The fix for F-QI-001 is the one worth describing, because it touches a
safety property. The destination focus is **not** silently taken or lost:
the panel restores the captured foreground window, **says so on screen**
("Returning to the destination window to insert…"), confirms, and then
raises itself without re-taking focus. Opt-in global shortcut registration
is unchanged, and a disconnected service still invalidates every pending
preview (asserted by `verify_companion_security.py`, 11/11).

After the fixes: **15/15**, three consecutive clean runs.

### 2.3 A non-Win32 framework

Section 15 asks for at least one available non-Win32 framework or existing
approved office application, with synthetic data.
`verify_quick_insert_nonwin32.py` uses **Chromium** (Edge with
`--force-renderer-accessibility`, a disposable profile and a synthetic
`file://` page carrying full name, passport number and password fields).

The inserted value is read back **twice** — through UI Automation's
ValuePattern and through the page's own DOM via the debugging protocol — so
a provider that reported success without the value landing would be caught.
**10/10**, repeated.

The password field is enumerated and listed as **blocked**, never filled.

No software was installed and no privilege was elevated for any of this.

### 2.4 Regression

| Suite | Result |
|---|---|
| Companion tests | 94 passed |
| REC-06 desktop journey, re-run | 48 / 48 |
| REC-06 companion security, re-run | 11 / 11 |

REC-06's journey needed one change to keep working: it had selected a
person by calling `choose_person()` directly, which is the seam F-QI-002
hid behind. It now selects through the listbox and waits for the table, as
an operator would.

### 2.5 What is not claimed

* **Not universal compatibility.** Two frameworks were tested: native Win32
  and Chromium. Nothing is claimed about WPF, Qt, Electron-with-accessibility-
  off, Java/Swing, or terminal applications.
* **Not second-machine compatibility.** One machine was available; this
  stays pending, as section 15 instructs.
* **No real office application was driven**, because that would have meant
  installing one or using the owner's own, and neither is authorised.
* **No real data.** Every value inserted was synthetic.

---

## Part Three — outstanding, in one list

| # | Item | Finding | Who |
|---|---|---|---|
| 1 | One operator-witnessed end-to-end journey in Edge | F-BRW-017 | Owner — deliverable 09 |
| 2 | One operator-witnessed end-to-end journey in Chrome | F-BRW-017 | Owner — deliverable 09 |
| 3 | Whether an **undebugged** browser prompts for the native-host permission | F-BRW-018 | Owner — deliverable 09 |
| 4 | Root cause of the self-resolving grant | F-BRW-018 | Unassigned; the finding stays open |
| 5 | Quick Insert on a second machine | — | Owner, when a second machine exists |
| 6 | Quick Insert against a real office application | — | Owner, with their own software |
