# SCANER-REC-05 — Implementation and Verification Report

**Mission:** Smart Browser Autofill & Browser Integration
**Branch:** `recovery/REC-05`, created from `6eb1a61` (`recovery/REC-04`, accepted with limitations)
**Repository:** https://github.com/moynull15-14141/Scanner.git
**Recommendation:** NO-GO for release; CONDITIONAL GO for a supervised pilot of browser autofill on approved synthetic or non-binding sites, with the two disclosed limitations in section 7 accepted in writing.

---

## 1. What was asked and what was built

The brief asked for "a genuinely working, secure browser autofill extension, not a mock interface or backend-only implementation." What REC-04 left behind was the second thing: a 403-line inline prototype that posted to two routes which do not exist, with no credential, and a native host that reported success for a bridge that had never reached the backend.

This batch replaced it. The operator journey the brief specifies — start SCANER, open a page, open the extension, select a verified profile, detect fields, inspect matches, preview, confirm, verify the populated controls — now runs end to end in Chrome 159 and Edge 159, and the values are read back out of the live DOM rather than inferred from a success message.

It is not finished as a product. Two things about the verification itself are weaker than the journey result suggests, and they are stated in section 7 rather than left for a reader to notice.

## 2. Commits

| Commit | What it did |
|---|---|
| `7d7507e` | Section 5: the server-side half — field discovery without values, preview invalidation, the published field policy, the browser session endpoints |
| `94b1df4` | Section 4: field matching, and the four defects its own tests found |
| `a787fce` | Section 3: the extension, rebuilt around the operator's decision |
| `bbbb58c` | The native host, its installer, and the synthetic pages |
| `7338ac3` | The defects a real browser found |
| `0ccf11b` | Section 7: three inherited tests, rewritten rather than removed |
| `33d2337` | Section 4: per-site mapping, and a chooser on every row |
| `0ad0656` | An install must not write into the repository |

Baseline `6eb1a61`. The head of the branch and the remote verification are recorded in section 9 of this report, written after the deliverables themselves were committed.

## 3. Findings closed

All twelve findings the register assigned to REC-05 are closed on recorded evidence, nine of them from the browser domain and one from packaging:

| ID | Sev | What it was |
|---|---|---|
| F-BRW-001 | P0 | The native host could not authenticate to the backend |
| F-BRW-002 | P0 | The inline preview payload did not satisfy the backend schema |
| F-BRW-003 | P0 | Two of the four actions the worker sent were not routed at all |
| F-BRW-004 | P0 | No profile or document-instance selection — a raw Profile ID text box |
| F-BRW-005 | P1 | Fill Selected Fields was not implemented |
| F-BRW-006 | P1 | Every DOM mutation spawned a native-host process |
| F-BRW-007 | P1 | The content script was re-injected on each detect |
| F-BRW-009 | P2 | The form fingerprint was target and type only |
| F-PKG-004 | P0 | Native-host registration pointed at a manifest full of placeholders |

The register's REC-05 column carries the evidence for each; none of it is source review alone.

## 4. Defects this batch found and fixed

Twelve further findings were discovered while building and verifying the work. Ten were fixed inside this batch; two are disclosed limitations and are **not** closed. They are in the register in full; the ones worth a reader's attention here:

- **F-BRW-010 (P0)** — PowerShell 5.1 writes a byte-order mark. Registration reported success, the registry keys were correct, and the host refused every request because it could not read its own manifest. Fixed on both sides: the installer writes without a BOM, the host reads `utf-8-sig`.
- **F-PKG-014 (P1)** — the installer's self-test could not fail. With no token, every action returned `not_connected` before a request was sent, and each was counted as ok. This is why F-BRW-010 survived registration. The host now exits non-zero with `NOT VERIFIED`, and the installer separates *registered* from *verified*.
- **F-PKG-015 (P1)** — installing the host generated its manifest and launcher over the repository's tracked templates, so an ordinary install dirtied the working tree with this machine's absolute paths and the operator's extension id. One commit in this batch carried exactly that before it was corrected. Generated files now live under `%LOCALAPPDATA%\SCANER\native-host`.
- **F-BRW-013 (P1)** — the panel could target itself. One observation reported 16 selectable fields on an 11-field page.
- **F-BRW-014/015/016 (P1)** — a low-confidence match could be accepted or ignored but not corrected; corrections were not remembered; and the field table rendered before the person's field list arrived, so on a slower machine every row read "not held for this person" for a person who held them.
- **F-TEST-006 (P2)** — three inherited tests asserted the literal text of the old inline panel, so a correct reimplementation failed them. All three were rewritten to assert the same property against the new implementation. None was removed.

## 5. Measurements, reported separately

**Implementation** (weighted, established methodology: P0=5, P1=3, P2=2, P3=1; Complete=1.00, Partial=0.50, Missing/Defective=0.00):

| | REC-04 accepted | REC-05 |
|---|---|---|
| Overall | 143.0/180 = 79.4% | **148.0/180 = 82.2%** |
| Core MVP | 132.5/145 = 91.4% | **137.5/145 = 94.8%** |

One capability moved: C25, Browser form inspection and autofill, 0.00 → 1.00, weight 5.

**Verification coverage**, which is a different question and is reported as such:

| | REC-04 (recomputed from the same rows) | REC-05 |
|---|---|---|
| Overall, runtime only | 105/180 = 58.3% | **110/180 = 61.1%** |
| Overall, runtime or test | 153/180 = 85.0% | **158/180 = 87.8%** |
| Core MVP, runtime only | 105/145 = 72.4% | **110/145 = 75.9%** |
| Core MVP, runtime or test | 135/145 = 93.1% | **140/145 = 96.6%** |

The REC-04 figures are recomputed by this batch's generator from the same rows and reproduce the accepted baseline exactly, which is the check that the methodology was not quietly changed to favour the new number.

**Gap register:** 111 findings, 79 resolved, 32 open. P0: 32 total, **4 open** — F-DESK-001 through F-DESK-004, all of them the desktop companion, all REC-06. No P0 remains in the browser domain.

## 6. Regression and compatibility

| Check | Result |
|---|---|
| Full backend suite | **334 passed**, 176.91 s (REC-04 baseline: 289) |
| REC-05 browser contract tests | 44 passed |
| Extension field-matching tests | 27 passed, 0 failed |
| Frontend `npm run typecheck` | clean |
| Frontend `npm run build` | built in 2.21 s |
| Extension package and manifest | PACKAGE VALID |
| Edge 159.0.4402.78 | **60 of 60 observations PASS** |
| Chrome 159.0.8154.113 | **60 of 60 observations PASS** |

No test was deleted, skipped or weakened. The suite grew by 45.

## 7. The two limitations, stated plainly

**F-BRW-017 — the journey ran on a verification build.** The shipped extension holds no site access by design: it asks for one origin at a time through `chrome.permissions.request`, which opens a browser bubble the DevTools Protocol cannot click, and the grant record lives in an HMAC-protected file that cannot be seeded. So the 60-step journey ran on a build whose only difference from the shipped package is that the single synthetic loopback origin sits in `host_permissions` instead of `optional_host_permissions`. That difference is *measured*, not asserted — every code file compared byte for byte, the manifest key by key — and the first two steps of every run record the comparison. The shipped package's own least-privilege behaviour is verified separately, in its own browser: it starts with no access, the browser refuses injection into the page, and the grant request stays pending for the operator.

**F-BRW-018 — one Chrome grant resolved without an operator.** In 1 of 6 recorded observations, Chrome returned `true` from `chrome.permissions.request` with no operator decision. The other five reported pending. Six observations is too few to call it settled either way, which is why the register asks for twenty before it is closed. What bounds it: a grant confers the ability to read the page, not to fill it. Nothing is read or filled without detect, preview and explicit confirm, and the server re-decides eligibility at preview and again at confirm — so a self-resolved grant does not by itself put a value into a control.

Both are in the register as open, assigned to REC-08, with the verification each needs.

## 8. Scope held

Desktop companion, system-wide Quick Insert, scanner and mobile hardware completion and UI redesign were not touched. C41's inconsistent phase assignment was reconciled to REC-06 — the capability matrices are authoritative, and C41 is the companion's capability, so it cannot land in a batch that does not build the companion — with its approved scope, P0 priority, weight and 0.00 score unchanged. No external AI service, telemetry or remote code was added; `connect-src 'none'` is in the manifest and the package validator fails on any remote URL.

The only system change was the HKCU native-messaging registration for Chrome and Edge, which the owner authorised explicitly, and which `uninstall-host.ps1` reverses.

## 9. Commit, remote and working tree

| | |
|---|---|
| Branch | `recovery/REC-05` |
| Baseline | `6eb1a61` |
| Deliverables commit | **`6308262`** |
| Remote | `https://github.com/moynull15-14141/Scanner.git`, verified at `refs/heads/recovery/REC-05` = `6308262` |
| Other branches | `master` `bc0dcf1`, `recovery/REC-02` `8cae0a5`, `recovery/REC-03` `5ae41cb`, `recovery/REC-04` `6eb1a61` — all unchanged; nothing force-pushed |
| Working tree | clean at the deliverables commit |

One further commit follows this one: it records the push itself in section 8 of deliverable 08, and is pushed the same way. Full details there.
