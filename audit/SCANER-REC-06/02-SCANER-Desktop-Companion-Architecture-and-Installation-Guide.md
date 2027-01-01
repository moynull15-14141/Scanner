# SCANER Windows Desktop Companion — Architecture and Installation Guide

**Audience:** whoever installs, operates, reviews or extends the companion.

---

## 1. What it is

Quick Insert puts a verified value from SCANER into the Windows field the
operator is standing in — one field, a few they pick, or every matched field
in one window they choose — and never without showing them the value first.

It is not a macro recorder, a form filler that watches the screen, or an
agent. It wakes on one keystroke, reads one control, and goes back to sleep.

## 2. The shape of it

```
                          ┌──────────────────────────────┐
  Windows  ─ WM_HOTKEY ─▶ │  __main__.py                 │
                          │  message loop, opt-in key    │
                          └──────────────┬───────────────┘
                                         │  capture the target FIRST
                          ┌──────────────▼───────────────┐
                          │  workflow.py                 │  ◀── the controller
                          │  target ▸ person ▸ document  │
                          │  ▸ rows ▸ preview ▸ confirm  │
                          └───┬──────────┬──────────┬────┘
                              │          │          │
             ┌────────────────▼──┐  ┌────▼─────┐  ┌─▼──────────────┐
             │ uia.py            │  │ adapter  │  │ service.py     │
             │ real UIA, comtypes│  │ matching │  │ HTTP, loopback │
             └─────────┬─────────┘  └────┬─────┘  └─────┬──────────┘
                       │                 │              │
             ┌─────────▼─────────┐  ┌────▼──────────────▼──────────┐
             │ insertion.py      │  │  src/shared/                 │
             │ refuse, then      │  │  field-registry.json         │
             │ insert, then      │  │  (backend + browser + here)  │
             │ READ BACK         │  └──────────────────────────────┘
             └───────────────────┘
                       │
             ┌─────────▼─────────┐        ┌──────────────────────┐
             │ clipboard.py      │        │ quick_insert.py      │
             │ fallback only     │        │ the panel (widgets)  │
             └───────────────────┘        └──────────────────────┘
```

`quick_insert.py` arranges widgets. Every rule lives in `workflow.py`,
`insertion.py`, or on the server. That division is deliberate: a panel that
decides things is a panel whose decisions nobody can test.

## 3. What each module is responsible for

| Module | Responsibility | Will not |
|---|---|---|
| `uia.py` | real UI Automation; `Control` objects with identity, patterns, state, read-back | report a state it could not read as safe |
| `insertion.py` | classify a control, then insert, then read back | report `filled` without a read-back that matches |
| `adapter.py` | match a control to a field, from the shared registry | decide eligibility |
| `service.py` | loopback HTTP to SCANER with the companion credential | accept a non-loopback base URL |
| `hotkey.py` | one opt-in shortcut, conflict-checked, reversible | register anything the operator did not ask for |
| `workflow.py` | the order of operations, and the bindings | write anything before a server confirmation |
| `clipboard.py` | one approved value, for an unsupported ordinary destination | copy for anything the policy blocked |
| `quick_insert.py` | widgets | decide anything |
| `shared.py` | where the registry and the data directory are | fall back to a built-in alias table |

## 4. The sequence, and why it is in that order

1. **The target is captured before the panel opens.** The panel takes focus
   the instant it appears. A panel that looked for the focused control on
   open would find its own search box — which is what the previous
   implementation did.
2. **The operator chooses the person**, and — when they hold more than one —
   which document instance document-level values come from. A single current
   instance is selected automatically; two are never silently merged.
3. **Matching is shown, not applied.** Each row carries the field matched,
   the confidence, what the match was based on, where the value comes from
   (person record, or a named document), and anything blocking it. An
   ambiguous match is shown as ambiguous. The operator can correct a row,
   and the correction is remembered for that application — the mapping only,
   never a value.
4. **Preview.** The server decides what may be released. Nothing is written.
5. **Confirm.** Only then does anything reach a control, and only the values
   the server released.
6. **Read-back.** A field counts as inserted when the control is read again
   and returns what was sent. Anything else is reported as failed.

Between 4 and 5: a changed window, a changed control identity, a control
that became a password, revoked eligibility, an expired token or a
disconnected service all mean nothing is inserted.

## 5. What it refuses

Refusals in code, each with a test and most with a runtime observation.

- Password, PIN, OTP, CAPTCHA, signature, and consent or declaration
  controls. The patterns come from SCANER's own field policy, published at
  `/api/v1/integration/policy`; the companion compiles the published copy
  for marking only. **A policy it could not compile in full is treated as no
  policy, and nothing is insertable.**
- The secure desktop, UAC prompts, and protected processes
  (`consent.exe`, `logonui.exe`, `lsass.exe`, `winlogon.exe`,
  `credentialuibroker.exe`, `securityhealthsystray.exe`).
- Controls that are hidden, disabled, read-only, of a type it does not
  understand, or that offer no pattern it can write through. An unknown
  classification fails closed.
- A process it cannot open — usually an elevated one. Reported, never worked
  around; the companion does not ask for elevation it does not need.
- Existing data, unless the operator explicitly approves an overwrite.
- Submitting, accepting, agreeing, or clicking anything.

It does not watch the keyboard, capture the screen, or inspect unrelated
applications. It reads one control when the shortcut is pressed, and the
controls of one window when explicitly asked to fill that window.

**No value is ever logged** — not to a file, not to the console. A test
asserts that `clipboard.py` contains no logging call at all.

## 6. Installing it

### Requirements

- Windows 10 or later.
- Python 3.12 with `comtypes`. The repository's backend virtual environment
  at `src/app/backend/.venv` already has it.
- A running SCANER on this machine.

### Check before relying on it

```
python -m companion --check
```

Reports the field registry version, whether SCANER is connected, whether the
shortcut is enabled, which candidate combinations are free or already
claimed, whether UI Automation is available, and whether the secure desktop
is up. Changes nothing.

### Connect it

In SCANER, choose **Connect desktop companion**. The server mints a scoped
token (`autofill:discover`, `autofill:preview`, `autofill:confirm`), writes
it to `companion-session.json` in the SCANER data directory with
`os.open(0o600)` and an owner-only ACL, and **does not return it to its own
caller**.

If the file's permissions cannot be proved owner-only — inherited ACEs
included — the file is deleted, the token is revoked, and the request fails
with `integration.session_not_protected`. It does not warn and continue.

### Turn the shortcut on — it is off until you ask

```
python -m companion --enable-shortcut ctrl+shift+space
python -m companion                       # run it
python -m companion --disable-shortcut    # remove it
python -m companion --once                # open the panel now, no shortcut
```

Registration is released when the process exits. If the combination is
already claimed, the companion says so and lists which of the alternatives
are free, rather than silently failing.

### Disconnect it

In SCANER, **Disconnect desktop companion**: the token is revoked and the
session file deleted. Revocation is the part that matters — a deleted file
with a live token behind it is not a disconnection. Verified: replaying the
old credential afterwards is refused, and is still refused after a restart.

## 7. Where the rules live

One place. `src/shared/field-registry.json` is the authoritative list of
reusable fields, their level (person or document), their aliases in English
and Bangla, their disqualifiers, the document types each document-level
field belongs to, and the confidence tiers.

- The backend and the companion read it directly.
- `src/shared/generate_field_artifacts.py` generates the extension's
  `field-registry.generated.js` and both `aliases.json` files.
- `--check` exits non-zero if a generated copy has drifted, and a backend
  test runs it.

Matching semantics are shared too: `companion/adapter.py` is a port of the
browser's matcher, and `companion/tests/test_parity_with_browser.py` runs
both on the same labels and compares the answers.

There is **no separate desktop eligibility engine**. Eligibility,
provenance and release are the server's.

## 8. Adding a field

1. Add it to `src/shared/field-registry.json` with its level, type, labels
   and aliases — and, if it is document-level, the document types it belongs
   to.
2. Run `python src/shared/generate_field_artifacts.py`.
3. Run the backend suite, the companion suite and the browser matcher tests.

Do not add an alias to `companion/aliases.json`, `extension/aliases.json` or
`field-registry.generated.js`. They are generated, and `--check` will say so.

## 9. Known limitations

- The companion has been exercised on one machine, one Windows build, one
  language, one display scale. UIA providers vary by application; the
  synthetic verification form uses standard Win32 controls, which is the
  friendly case.
- Clipboard history and cloud sync are asked to exclude the value, through
  the documented clipboard formats. Windows decides, and another clipboard
  manager may still keep a copy. The panel discloses this rather than
  implying a guarantee.
- The panel is functional, not refined. Comprehensive interface work is
  REC-08.
- An elevated target is refused with a named reason; that refusal has not
  been observed at runtime, because observing it means running something
  elevated.
