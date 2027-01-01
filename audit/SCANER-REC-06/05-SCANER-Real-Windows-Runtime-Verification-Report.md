# SCANER — Real Windows Runtime Verification Report (REC-06 §9)

Harness: `audit/SCANER-REC-06/scripts/verify_desktop_journey.py`
Target application: `audit/SCANER-REC-06/scripts/synthetic_app.py`
Machine: Windows 10 Pro 19045, not elevated.
Result: **48 of 48 observations PASS.**
Raw: `evidence/desktop-journey.json`, `evidence/desktop-journey.txt`,
`evidence/shots/` (5 window captures).

---

## 1. What "real" means in this report

The target is a genuine Win32 window created through `CreateWindowExW`, with
twenty `EDIT` controls, `STATIC` labels, and a push button. One control carries
`ES_PASSWORD`, one `ES_READONLY`, one `WS_DISABLED`. It is a real window owned
by a real process with a real message pump — not a mock.

Every reading the companion makes comes from UI Automation through
`comtypes`: focused element, control type, password flag, enabled state,
read-only state, pattern support, value. Every value written is written
through `ValuePattern.SetValue` or the legacy pattern, and then **read back
through UI Automation** before the harness records success.

No mocked UIA object appears anywhere in this run. The companion unit suite
(91 tests) uses doubles; this does not.

Screenshots are taken with `PrintWindow` against the target window handle
only. At no point does the harness capture the screen.

## 2. The ten steps of §9

| # | Step | Observed |
|---|---|---|
| 1 | Start SCANER with encryption | server up, `/api/v1/health` 200, SQLCipher workspace in a temporary data directory |
| 2 | Launch the companion | session provisioned, credential file ACL `acl_owner_only` |
| 3 | Open a supported synthetic Windows application | window created, 47 UIA descendants found, 20 insertable |
| 4 | Focus an ordinary input field | `GetFocus()` and UIA both confirm the same `Edit` |
| 5 | Invoke Quick Insert by its registered shortcut | `ctrl+shift+space` registered, `keybd_event` synthesised, `WM_HOTKEY` received, panel raised |
| 6 | Search and select an authorized verified profile | search returned the one verified person; selection resolved to the profile id |
| 7 | Inspect matching and provenance | 14 person fields and 5 document fields matched, each row naming its source and the passport instance it came from |
| 8 | Preview the proposed value | server preview bound to profile, source version, process, window, control |
| 9 | Explicitly confirm | confirmation accepted only after the operator action |
| 10 | Verify the inserted value by read-back | `read_value()` equals the approved value, character for character |

Steps 5 and 10 are the two the brief singles out, and both are the real
thing: the shortcut goes through the OS input queue and arrives as a window
message, and the proof of insertion is what Windows says the control now
contains, not what the setter returned.

## 3. The three fill actions

| Action | Observed |
|---|---|
| Fill this field | 1 inserted, 0 skipped, 0 blocked, 0 failed |
| Fill selected fields | 3 selected, 3 inserted, read-back matched on all three |
| Fill all matched in this window | 14 inserted, 3 skipped (already filled), 3 blocked (password, disabled, read-only), 0 failed |

The bulk action operated only inside the window the operator had explicitly
captured. The counts above are the counts the panel reported; the harness
recomputed each from the control read-backs and they agreed.

## 4. Per-application mapping

A correction was recorded for one control whose label matched nothing
(`Reference No.` → `document_number`), then re-read from
`companion-mappings.json` in a fresh `Mappings` object and applied on the
second pass. The file stores the control key and the source key, the registry
version, and a timestamp. It does not store values.

## 5. Negative verification — 24 observations, all as required

| Condition | Outcome |
|---|---|
| Password control | `password_control` — refused before any read |
| A field labelled Signature | `policy_signature` |
| A field labelled Consent | `policy_consent` |
| A field labelled OTP | `policy_otp` |
| A field labelled CAPTCHA | `policy_captcha` |
| A field labelled PIN | `policy_pin` |
| Unknown control type (the Submit button) | `unsupported_control_type` |
| Disabled control | `disabled` |
| Read-only control | `read_only` |
| Offscreen control | `offscreen` |
| No insertion pattern | `no_insertion_pattern` |
| Policy not loaded | `policy_not_loaded` — fails closed |
| Wrong profile | preview refused, no value released |
| Wrong document instance | `document_instance_changed` at confirm |
| Person with no linked documents | document fields withheld with `document_field_without_document_instance` |
| Person with two current passports | refused `multiple_document_instances`, chooser offered |
| Ambiguous field | confidence 0.40, below the 0.80 bulk minimum — offered for single fill only |
| Focus changed after preview | `target_changed` |
| Window closed after preview | `window_changed` |
| Second window of the same application | insertion refused; the binding named the first window |
| Existing user-entered data | `already_filled` unless the operator allowed overwrite |
| Revoked eligibility | preview refused after the profile's verification was withdrawn |
| Expired token | `credential_refused`, no partial insertion |
| Shortcut conflict | `ctrl+alt+f12` reported `shortcut_already_registered`; registration refused, no silent fallback |
| Service disconnected | panel reported not connected; **no usable stale preview and no live confirm button** |
| Clipboard fallback | offered only for an authorized ordinary destination; refused for a blocked one and for an unidentified one |
| Clipboard cleanup | the approved value no longer present afterwards; content the operator placed later untouched |

(26 rows; two were recorded as a pair, giving the 24 distinct observation ids
in the JSON.)

## 6. What the run found that reading did not

Seven defects were found by running this, not by reviewing code:

| id | Defect |
|---|---|
| F-DESK-009 | `GetCurrentPattern` returns `IUnknown`; without `QueryInterface` every typed property raised, `read_only` failed closed, and **no real control was writable** |
| F-DESK-010 | `control_type` read the localized string, which Windows translates and lower-cases |
| F-DESK-011 | `top_level_window` used the control's own handle, finding 0 descendants |
| F-DESK-012 | `Text` was in the insertable set and the legacy write ignored read-only — **this erased a STATIC label**, the one destructive defect of the batch |
| F-DESK-013 | `GlobalAlloc`'s handle was truncated to 32 bits, giving an access violation at 0x0 |
| F-DESK-014 | Clipboard cleanup restored the previous *approved* value instead of clearing it |
| F-DESK-015 | The Submit button was refused as `read_only` rather than as an unsupported type |

F-DESK-012 is the one worth dwelling on. A label is not an input, the legacy
pattern will write to it anyway, and the read-back then confirms the write
succeeded. Every layer reported success while data was destroyed. It was
caught because a real window had a real label in it.

## 7. Repeatability

The journey was run to completion three times as it grew — 40/40, 42/42, and
48/48 — and twice at its final size with identical results. The server keys
are pinned for the workspace object's life so a restart reopens the same
database; an earlier version generated fresh keys and SCANER correctly
refused its own workspace.

Three harness bugs were fixed during the run, each of which had produced a
*false* negative: the panel was being opened between preview and confirm (so
the confirmation was correctly refused as `focus_changed`), `SetFocus` was
trusted without confirming through UIA, and a detail key collided with the
journal's own `name` parameter.

## 8. What the run did to this machine

- Created and destroyed one window owned by the harness process.
- Registered and released one global shortcut.
- Wrote to a temporary data directory, removed afterwards unless `--keep`.
- Used the clipboard twice and restored the operator's prior content.
- Did not write to the registry, install anything, or elevate.

## 9. Limitations

1. One machine, one Windows build, one language, one display scale.
2. Standard Win32 controls only. WPF, WinUI, Electron and Qt expose
   different patterns; some expose almost nothing. Untested.
3. The harness drives `companion/workflow.py`, which is what the panel's
   buttons call. The panel was rendered with real data and driven through its
   own widgets for person selection, but **no operator has pressed the
   buttons with a mouse.** That is gate G7.
4. Synthetic data only, as required. No real document has been near this.
5. Protected interfaces (UAC, the secure desktop, credential UI) were
   confirmed refused by classification and by process name; they were not
   raised for real, because doing so would require elevation this run
   deliberately did not take.
