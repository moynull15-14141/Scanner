# SCANER — Security and Negative-Test Evidence (REC-06 §7, §8)

What this batch refuses to do, and the evidence that it refuses.

Sources: `evidence/desktop-journey.json` (48 observations, 24 of them
negative), `evidence/companion-security.json` (11 observations), the
companion suite (91 tests), `test_rec06_provenance.py` (20),
`test_rec06_field_registry_parity.py` (14).

---

## 1. The shape of the refusal

`insertion.classify_control()` returns the **first** reason that applies, in
a fixed order:

```
policy_not_loaded
secure_desktop
protected_process
password_control
policy_<category>
unsupported_control_type
disabled
read_only
offscreen
no_insertion_pattern
target_process_not_accessible
```

Three properties of that list matter more than its contents.

**It fails closed at the top.** `policy_not_loaded` comes first. If the
server's blocked-pattern list did not arrive, or any pattern failed to
compile, nothing is insertable at all. `Policy.loaded` is true only when
every pattern compiled and at least one did.

**`is_password` fails closed.** If UI Automation raises while reading the
password flag, the flag reads `True`. The same is true of
`on_secure_desktop()`. An unreadable answer is treated as the dangerous
answer, which is what §7's "unknown security classification must fail
closed" asks for.

**The type check precedes the state checks.** This was F-DESK-015: the
Submit button was being refused as `read_only`, which is true but
misleading — it would have become insertable the moment someone enabled it.
It is now refused as `unsupported_control_type`, which is a property of what
it *is*.

## 2. Prohibited fields

`policy_<category>` comes from the server, not the companion. The patterns
are the same `scaner.modules.forms.field_policy` list the browser uses; the
companion test fixture builds its policy from the real published policy
rather than from a hand-written copy, so a divergence between the two is a
test failure.

Observed refusals against real controls: password, PIN, OTP, CAPTCHA,
signature, consent. Each is a row in §5 of deliverable 05.

A password control is refused **before any read**. The companion does not
read the value of a control it will not fill, so nothing about it reaches the
panel, the report, or any log.

## 3. Controls that cannot receive a value

Disabled, read-only, offscreen, hidden, and anything exposing neither the
value pattern nor a usable legacy pattern. All five observed as refusals.

The most important of these is the one that used to be wrong. The legacy
pattern's `SetValue` will write to a `STATIC` label, and the read-back then
confirms the write. `Text` has been removed from `INSERTABLE_CONTROL_TYPES`
and the legacy write now honours read-only — both halves of F-DESK-012,
because either alone leaves the label destroyable.

This is the only defect in REC-06 that destroyed data. It is recorded in
full rather than summarised because the failure mode — every layer reporting
success while data is lost — is the reason the brief asks for real runtime
verification instead of mocked objects.

## 4. Target identity

Every preview row stores `identity_at_preview`: runtime id, process id,
window handle, control type, automation id, class name. Confirmation builds
its binding from **that stored identity**, not from a fresh reading.

An earlier version re-derived the identity at insertion time. It passed
every test, and it proved nothing — it compared the control with itself. The
comment in `workflow.py` says so, because the mistake is easy to make twice:

> *"Re-deriving it here would compare the control with itself and pass every
> time, which is the shape of check that looks thorough and proves nothing."*

Refusals observed: `target_changed` when focus moved after preview,
`window_changed` when the window closed, and a refusal against a second
window of the same application whose controls have the same labels and class
names but different runtime ids.

## 5. Eligibility, provenance, revocation

The companion has **no eligibility engine of its own.** It asks the server,
and the server re-decides at preview and again at confirm.

| Condition | Refusal |
|---|---|
| Person with no linked documents | `document_field_without_document_instance` — the document fields are withheld, not blanked |
| Two current passports | `multiple_document_instances` — refused, with a chooser offered |
| Values from two instances | `mixed_document_instances` |
| Document selection changed between preview and confirm | `document_instance_changed` |
| Field type wrong for the document type | `field_not_valid_for_document_type` |
| Verification withdrawn after preview | preview refused on re-decision |

The first of these is the addendum's gap. `scope` was supplied by the
caller, so every document-level check sat behind a door the caller held the
key to; `field_registry.is_document_field()` now decides it from the
registry, and `set_field` refuses to record a document-level key without a
link at all.

## 6. The credential — 11 of 11

`evidence/companion-security.json`:

| # | Observation |
|---|---|
| 1 | Credential file ACL is `acl_owner_only`; principals enumerated via `icacls` are exactly `<HOST>\<owner>` (redacted: exactly one principal, the workspace owner) |
| 2 | Inherited ACEs are included in that enumeration, not only explicit ones |
| 3 | If owner-only cannot be established, provisioning **refuses**: the file is deleted, the token revoked, `integration.session_refused_unprotected` audited, and 500 `integration.session_not_protected` returned |
| 4 | The token is never returned in an API response |
| 5 | Disconnect revokes server-side |
| 6 | A revoked credential is refused |
| 7 | Replay of a confirmed preview is refused |
| 8 | Restart issues a new credential |
| 9 | The old credential is still refused after restart |
| 10 | A session file naming a non-loopback host is refused (`session_not_loopback`) |
| 11 | An incomplete or unreadable session file is refused, not partially trusted |

§3 of the brief says to refuse rather than warn if secure permissions cannot
be established. Observation 3 is that clause, exercised.

One harness bug is worth recording: the credential-refusal probe originally
hit `/api/v1/health`, which needs no authentication, so a garbage token
"passed". It now uses a scoped endpoint. A test that cannot fail is worse
than no test, because it reports confidence.

## 7. The clipboard (§8)

Offered only for an **unsupported but explicitly authorized ordinary**
destination, and only for the single approved value the operator selected.

Refused for: a blocked destination (`refused_blocked_destination`) and an
unidentified one (`refused_unidentified_destination`). The fallback is not a
route around §7.

- No global simulated paste. The operator is given manual paste guidance.
- Unrelated clipboard contents are not monitored or read for any purpose
  other than the guard's own before/after check.
- Clipboard values are never logged. The guard tracks sha256 digests, not
  values, capped at 32 entries.
- Cleanup blanks the value when the previous content was SCANER's own, and
  restores the operator's content otherwise. That distinction is F-DESK-014:
  the first version restored the previous *approved* value, which put a
  verified value back on the clipboard after clearing it.
- Windows clipboard history and cross-device sync are disclosed to the
  operator in `DISCLOSURE`, because SCANER cannot clear either.

## 8. The shortcut

Off by default (`shortcut_enabled: false`). Registration is explicit,
reversible, and released in a `finally`. A conflict is reported
(`shortcut_already_registered`, observed live against `ctrl+alt+f12`) and
refused — there is no silent fallback to a different combination.

No keystroke collection, no continuous screen capture, no inspection of
unrelated applications. The companion reads a control only after the
operator has captured a target, and the only screen capture in the batch is
the harness's `PrintWindow` against its own window.

## 9. What the operator is told

§3 requires disclosing that a value placed in a webpage becomes available to
that page. The equivalent on Windows is that a value placed in a control
belongs to that application. `workflow.GUIDANCE` holds 15 plain-language
explanations, one per refusal reason, so a refusal says why rather than just
failing.

## 10. What this evidence does not cover

1. **Protected interfaces were not raised.** UAC, the secure desktop and
   credential UI are refused by classification and by process name, both
   tested; none was actually displayed, which would need elevation this run
   deliberately did not take.
2. **One machine.** Gate G6.
3. **No operator has pressed the buttons.** Gate G7.
4. **The shipped browser extension remains unwitnessed.** F-BRW-017, gate
   G3, assigned REC-08.
5. **The Chrome permission observation has no root cause.** F-BRW-018, gate
   G4. Four more observations were added this batch; the record stands at 9
   pending, 1 self-resolved. Per §3, the nine successes are not being
   treated as proof.
6. **Non-Win32 frameworks are untested**, and some expose no usable pattern
   at all. Where SCANER cannot classify a control it refuses it, so the
   expected failure mode there is refusal rather than mis-insertion — but
   that is reasoning from the design, not an observation.
