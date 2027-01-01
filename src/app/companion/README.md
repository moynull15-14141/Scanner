# SCANER Windows Desktop Companion

Quick Insert puts a verified value from SCANER into the Windows field you
are standing in — one field, a few you pick, or every matched field in one
window you choose — and never without showing you the value first.

## What it will not do

These are refusals in code, not intentions in a document. Each has a test.

* It does not type into a password, PIN, OTP, CAPTCHA, signature, or
  consent/declaration control. The patterns come from SCANER's own field
  policy; the companion compiles the published copy and marks the control
  before offering anything. A policy it could not compile in full is treated
  as no policy, and nothing is insertable.
* It does not act on the secure desktop, on a UAC prompt, or in a protected
  process.
* It does not fill a control that is hidden, disabled, read-only, of a type
  it does not understand, or that offers no pattern it can write through.
  An unknown classification fails closed.
* It does not overwrite a value you typed unless you say so.
* It does not submit, accept, agree, or click anything.
* It does not watch your keyboard, your screen, or other applications. It
  reads one control when you press the shortcut, and the controls of one
  window when you explicitly ask it to fill that window.
* It never logs a value — not to a file, not to the console.

## The shortcut

Off until you ask for it, and removable:

```
python -m companion --check                       # what is and is not ready
python -m companion --enable-shortcut ctrl+shift+space
python -m companion --disable-shortcut
python -m companion                               # run it
python -m companion --once                        # open the panel now
```

`--check` probes each candidate combination and tells you which are already
claimed by something else, so a conflict is reported before it is a mystery.
Registration is released on exit; nothing survives the process.

## The sequence, and why it is in that order

1. **The target is captured before the panel opens.** The panel takes focus
   the moment it appears, so a panel that looked for the focused control on
   open would find its own search box.
2. **You choose the person**, and — when they hold more than one — which
   document instance the document-level values come from. One fill never
   draws on two documents.
3. **Matching is shown, not applied.** Each row carries the field it matched,
   how confident that match is, what it was based on, where the value comes
   from, and anything blocking it. An ambiguous match is shown as ambiguous;
   it is never resolved for you. You can correct a row, and the correction is
   remembered for that application — the mapping only, never a value.
4. **Preview.** The server decides what may be released; nothing is written.
5. **Confirm.** Only then does anything reach a control, and only the values
   the server released.
6. **Read-back.** A field counts as inserted when the control is read again
   and returns what was sent. Anything else is reported as failed.

Between 4 and 5, a changed window, a changed control identity, a control
that became a password, a revoked eligibility, an expired token or a
disconnected service all mean nothing is inserted. A preview cannot be spent
after the service goes away.

## Clipboard fallback

For an ordinary destination the companion cannot write to, it can put the one
approved value on the clipboard for you to paste. It refuses to do this for
anything the field policy blocked, or for a destination it can no longer
identify — the fallback is for unsupported controls, not for prohibited ones.
It asks Windows to keep the value out of clipboard history and cloud sync
(best effort: Windows decides), clears it after a short time unless you have
since copied something else, and tells you both of those things.

## Requirements

Windows 10 or later, Python 3.12, and `comtypes` (real UI Automation).
`python -m companion --check` reports whether UI Automation is available
before you rely on it.

## Where the rules live

One place. `src/shared/field-registry.json` is the authoritative list of
reusable fields, their level (person or document), their aliases in English
and Bangla, and the confidence tiers. The browser extension's copy is
generated from it, the backend and the companion read it directly, and
`src/shared/generate_field_artifacts.py --check` fails if a generated copy
has drifted. Matching semantics are shared too: `companion/adapter.py` is a
port of the browser's matcher, and `companion/tests/test_parity_with_browser.py`
runs both on the same labels and compares the answers. There is no separate
desktop eligibility engine — eligibility, provenance and release are the
server's.
