# SCANER — Real Browser Runtime Verification Report (REC-05)

Section 6 of the brief: "Manual UI verification was blocked during REC-04. Do not repeat that evidence gap." This is what was actually observed, in what, and what was not.

---

## 1. The environment

| | |
|---|---|
| Microsoft Edge | 159.0.4402.78 — `C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` |
| Google Chrome | 159.0.8154.113 — `C:\Program Files\Google\Chrome\Application\chrome.exe` |
| Profiles | A fresh disposable profile per run, in a temporary directory, discarded afterwards. The owner's normal profiles were never loaded. |
| Pages | Four local synthetic pages served over loopback. No real portal, no real identity data. |
| Backend | A disposable workspace per run, with a freshly generated database key **and** master key, so the encrypted path is the one exercised. Migrated with `alembic upgrade head` before start. |
| System change | The HKCU native-messaging registration for Chrome and Edge, explicitly authorised by the owner, reversible with `uninstall-host.ps1`. |

## 2. How the browsers were driven, and why

No automation library is installed — `selenium`, `playwright` and `puppeteer` are all absent — and installing one is an environment change that was not authorised. Rather than report the evidence as blocked a second time, the harness talks to the browsers over the DevTools Protocol through a WebSocket client written for this batch from the standard library only: `audit/SCANER-REC-05/scripts/cdp.py`, about 200 lines, no installation of anything.

Two browser-specific facts, both discovered the hard way and both recorded because they will bite the next person:

- Edge 159 still honours `--load-extension` with `--enable-unsafe-extension-debugging`.
- Chrome removed `--load-extension` in M137. Passing it anyway is **worse than ignored**: the extension loads into a state whose pages do not render, so the panel opens blank and every symptom points elsewhere. Chrome is loaded through `Extensions.loadUnpacked` instead, and the journal records which mechanism each run used.

## 3. The result

| Browser | Observations |
|---|---|
| Edge 159.0.4402.78 | **60 of 60 PASS** |
| Chrome 159.0.8154.113 | **60 of 60 PASS** |

Full records, with the evidence behind each observation: `evidence/msedge/journey.json`, `evidence/chrome/journey.json`. Screenshots: `<browser>-1-connected.png` through `-5-filled-page.png` for the main journey, and `neg-changed-form`, `neg-ambiguous`, `neg-dynamic`, `neg-remembered`, `neg-service-down`, `shipped-permission-prompt` for the negative scenarios.

## 4. The operator journey, step by step

Exactly the sequence the brief specifies — start SCANER, open the synthetic page, open the extension, select the verified profile, detect, inspect, preview, confirm, verify the populated controls:

| Observation | What was measured |
|---|---|
| SCANER started, profile created | A synthetic person with verified and unverified fields |
| Browser extension connected | Through native messaging; **the credential was not returned to the caller** |
| Native host reaches every routed action | Each entry in the action table exercised; a `not_connected` anywhere fails the run |
| Panel opened, connection shown | In its own window, so the panel cannot be mistaken for the page |
| Authorized people searched, person selected | With the person's field list loaded before the table renders |
| Fields detected | **28 controls** on the standard page |
| Semantic matches correct | **7 of 7**, each against the expected SCANER field |
| Prohibited fields blocked in the panel | **6 of 6** classes |
| An existing value shown as occupied | Not proposed for silent overwrite |
| Individual fields selected | Then Fill Selected |
| Preview presented | **8 rows** |
| **Nothing filled before confirmation** | The controls were read; they were empty |
| Confirmation reported filled/skipped/blocked/failed | Filled 7, skipped 0, blocked 0, failed 0 |
| **The controls actually hold the verified values** | All **7 read back out of the live DOM**, not inferred from a success message |
| No prohibited control was filled | Read back directly |
| The operator's existing value was not overwritten | `prefilled_name` still "DO NOT OVERWRITE" |
| The form was never submitted | **submit events: 0** |

One fixture correction is worth recording because it shows which side was wrong: the harness first used `passport_number`, `date_of_issue` and `date_of_expiry`. SCANER's extraction vocabulary is `document_number`, `issue_date`, `expiry_date`. The matcher was right and the fixture was wrong; the fixture was corrected.

## 5. The negative scenarios

Each is summarised with its finding in deliverable 04. In this browser run they are: a form changed after preview, refused; a preview not surviving navigation; a preview not surviving a single-page route change; ambiguous labels offered as a choice; lookalike controls matching nothing and receiving nothing; a dynamically added field detected; relabelling changing the fingerprint; 200 mutations adding no host calls; a correction saved, applied on a later visit, unable to unblock a blocked field, and forgettable; and a stopped service reported with an actionable error while filling nothing.

## 6. The verification build — what was and was not the shipped package

This is the honest core of this report.

The shipped extension holds **no** site access. It asks for one origin at a time through `chrome.permissions.request`, which opens a browser bubble outside the page. The DevTools Protocol cannot click it. `chrome.action.openPopup()` reports success but does not count as a user invocation and confers no `activeTab`. The grant record lives in an HMAC-protected `Secure Preferences` file that cannot be seeded. There is therefore no way for this harness to grant the shipped package access to a page.

So the 60-step journey ran on a **verification build**: the same extension with the single synthetic loopback origin moved from `optional_host_permissions` to `host_permissions`. Nothing else. That claim is measured rather than asserted — `scripts/package_extension.py` compares every code file byte for byte and the manifest key by key against an allow-list of exactly `host_permissions`, `name` and `description`, and the first two observations of every run record the comparison and fail if anything else differs.

The shipped package's own behaviour is verified separately, in its own browser, with its own derived extension id:

- it starts with **no** access to the synthetic origin;
- the browser refuses injection into the page — *"Extension manifest must request permission to access this host"*;
- the grant request **stays pending for the operator** rather than self-approving.

**And one observation did not.** In 1 of 6 recorded observations of that last step, Chrome returned `true` with no operator decision and no bubble dismissed; the other five — two full Edge runs, two full Chrome runs, and one Chrome re-run of the scenario alone — reported pending. Six observations is too few to call it settled in either direction. It is recorded as **F-BRW-018**, open, assigned to REC-08, with twenty consecutive clean Chrome observations as the verification it needs. Its root cause is not determined, and is not claimed to be.

What bounds it: a grant confers the ability to read a page, not to fill it. Nothing is read or filled without detect, preview and explicit confirm, and the server re-decides eligibility at preview and again at confirm. A self-resolved grant does not by itself put a value into a control.

**What this means for the reader.** The fill behaviour is verified on a build differing from the shipped package by one manifest key. The least-privilege behaviour is verified on the shipped package itself. Neither is verified on the shipped package completing a fill after a real operator grant — that needs either an authorized UI automation tool that can click browser chrome, or an operator-witnessed manual run. It is F-BRW-017, open, REC-08.

## 7. Diagnostics and leakage

The native-host log for each run was scanned for the synthetic person's name, document number and date of birth, and for `Bearer` and token strings. Clean in both browsers, 95 lines each. The logs are in `evidence/<browser>/native-host.log` and can be read directly; nothing was redacted out of them before they were committed.

## 8. Reproducing it

```powershell
src\app\backend\.venv\Scripts\python.exe `
  audit\SCANER-REC-05\scripts\verify_browser_journey.py --browser both
```

`--only <scenario>` runs one scenario; `--keep` leaves the temporary workspace behind for inspection. The script starts its own SCANER, creates its own synthetic person, registers the host, launches the browsers, discards both profiles, and writes the journal and screenshots into `evidence/`. It imports REC-04's `_harness` rather than duplicating it.
