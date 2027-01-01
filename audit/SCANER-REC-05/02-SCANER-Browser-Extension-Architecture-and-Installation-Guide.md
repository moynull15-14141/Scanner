# SCANER Browser Extension — Architecture and Installation Guide

Manifest V3, Chrome and Edge, `minimum_chrome_version` 116. Version 0.5.0.

---

## 1. Why there is a native host at all

A browser extension cannot be trusted with a credential that unlocks verified identity data, and a webpage must never be able to reach SCANER. So the extension holds nothing: it sends a message to a native-messaging host, and the host holds the scoped token, calls the local API over loopback, and returns the answer.

```
 webpage  ──  content.js  ──  background.js  ──  native host  ──  SCANER (127.0.0.1)
 (no access    (injected       (service          (holds the      (decides
  to any of     on demand,      worker; holds     token; refuses   eligibility,
  this)         per origin)     the preview       a non-loopback   mints and
                                nonce in RAM)     base URL)        revokes)
```

Each boundary is there for a reason:

- **The page** never sees the extension's messages, the token, or any value it did not already have. `content.js` runs in an isolated world and answers only `ping`, `detect`, `verify-fingerprint` and `fill`.
- **The worker** holds the preview nonce in memory only. It is never returned to the panel, never written to `chrome.storage`, and is discarded when the tab closes or navigates.
- **The host** is the only component with the token. It reads it from `session.json` in the workspace, owner-readable only, and will not talk to a base URL that is not loopback.
- **SCANER** re-decides. The host is not trusted to have asked the right question: eligibility, the field policy and the preview's binding to origin, tab, frame and profile version are all re-evaluated server-side at preview and again at confirm.

## 2. The files

| File | What it is |
|---|---|
| `manifest.json` | MV3. Permissions `activeTab, scripting, nativeMessaging, storage, tabs`. `host_permissions` **empty**. `optional_host_permissions` `http://*/*`, `https://*/*`. CSP `script-src 'self'; object-src 'none'; connect-src 'none'`. |
| `background.js` | Service worker. Routes every request to the host, holds the one live preview, invalidates it on tab close, navigation, fingerprint change or forgetting a site's mappings. |
| `content.js` | Injected on demand. Detects, fills, and refuses a fill whose target is not in the approved plan. |
| `fields.js` | Detection and semantic matching. No network, no storage, no DOM writes. |
| `popup.html/.js/.css` | The operator's five steps. Never builds DOM from strings; never holds the nonce. |
| `aliases.json` | Shipped, and currently unused by any code — see F-DOC-001, REC-06. |
| `native-host/scaner_host.py` | The bridge. An explicit action table; no route it was not given. |
| `native-host/install-host.ps1` | Registration, then verification by reading everything back. |
| `native-host/uninstall-host.ps1` | Removes only `com.scaner.host`. |
| `test-site/` | Four synthetic pages. No real portal, no real data. |

## 3. What the host will and will not do

`scaner_host.py` carries an `ACTIONS` table mapping each accepted action to exactly one method, one real route and one required scope:

| Action | Route | Scope |
|---|---|---|
| `status` | `GET /api/v1/health` | none |
| `discover_profiles` | `GET /api/v1/integration/profiles` | `discover` |
| `profile_fields` | `GET /api/v1/integration/profiles/{profile_id}/fields` | `discover` |
| `policy` | `GET /api/v1/integration/policy` | `discover` |
| `preview` | `POST /api/v1/integration/autofill/preview` | `preview` |
| `confirm` | `POST /api/v1/integration/autofill/confirm` | `confirm` |
| `invalidate` | `POST /api/v1/integration/autofill/invalidate` | `preview` |

Body and path keys are allow-listed per action — `preview` may carry only `profile_id`, `mappings`, `target_kind` and `context`; `confirm` only `profile_id`, `nonce` and `binding`; `invalidate` only `nonce` — and path parameters are kept separate from the body so a path cannot be steered by a body key. An action not in the table is refused, not forwarded. The allow-list is there because the extension runs beside hostile pages: even a compromised extension should not be able to reach an arbitrary request shape through the host.

Before any of that, `check_caller` refuses:

| Refusal | Meaning |
|---|---|
| `host_manifest_unreadable` | The host cannot read the manifest it was registered through. |
| `host_manifest_wildcard_origin` | The manifest was widened by hand to allow any extension. |
| `caller_origin_missing` | No calling extension was named and the no-caller override is not set. |
| `caller_not_allowed` | The caller is not the extension this host was registered for. |

Every refusal code carries operator guidance, and a test asserts that, so a new code cannot ship without one.

The wildcard check is deliberately redundant with the browser's own: a manifest edited to `chrome-extension://*/` passes the browser and fails here, because the host re-reads the same file and insists on specific ids.

## 4. Installing

1. Start SCANER and choose **Connect browser extension**. SCANER mints a short-lived token scoped to autofill discovery, preview and confirm, writes it to `session.json` in the workspace with owner-only permissions, and — deliberately — does not show it to anyone, including the caller that asked for it.
2. Load the extension unpacked (Developer mode on). Copy its 32-character id.
3. From PowerShell:
   ```powershell
   cd src\app\extension\native-host
   .\install-host.ps1 -ExtensionId <the 32-character id> -Browser Both
   ```
   Add `-WhatIf` first to see every change it would make. Add `-DataDir <path>` when the machine has more than one workspace.
4. The script writes the manifest and launcher under `%LOCALAPPDATA%\SCANER\native-host`, creates the HKCU key for each browser chosen, reads all of it back, and runs the host's self-test through the generated launcher. It prints `Host registered and verified.` only when real routes were exercised. If SCANER has not issued a token it says the verification is pending instead — because a bridge that has never reached the backend must not be reported as working.
5. Open the extension. Step 1 shows the connection and, if it failed, what to do about it.

Nothing requires administrator rights. Nothing outside the current user's profile is touched. `install-host.ps1` is also what `packaging/launcher.py register-native-host` calls; the launcher validates the id and reports *registered* and *verified* as two separate claims rather than one.

**Removing it:** `.\uninstall-host.ps1 -Browser Both`, plus `-RemoveFiles` to delete the generated files. It removes only the `com.scaner.host` value: four other applications on a typical machine register hosts beside ours, and a cleanup that removed the parent key would break them.

**The two files in the repository** (`com.scaner.host.json`, `scaner-host.bat`) are templates and still carry `REPLACE_WITH_...` placeholders. Do not edit and register them. A host started from an unregistered template refuses rather than improvises.

## 5. The operator's five steps

1. **Connection.** Status, or an actionable error.
2. **Person.** Search authorized people, choose one, see which document instance each field came from — link id, title, type, role, whether it is current, and its status — so two instances of the same document are distinguishable.
3. **Fields.** Detect on the active page. Each row shows the control, the proposed SCANER field as a chooser, the confidence and the basis for it, the provenance, and whether the control is blocked, unsupported or already occupied.
4. **Preview.** Explicit. Nothing is written to the page at this point, which the journey asserts by reading the controls.
5. **Confirm.** Then a result: filled, skipped, blocked, failed — each named.

Fill This Field, Fill Selected Fields and Fill All Matched Fields all pass through steps 4 and 5. There is no path that writes to the page without them.

## 6. Permissions, and why the list is short

`host_permissions` is empty. The extension asks for one origin at a time, when the operator acts, through `chrome.permissions.request`. `<all_urls>`, `*://*/*` and `file:` are absent from the optional list as well, and the package validator fails the build if any of them appear.

This is also the reason the automated verification of the shipped package is partial: a bubble the harness cannot click is the cost of not holding access the operator did not grant. See deliverable 05, section 6.
