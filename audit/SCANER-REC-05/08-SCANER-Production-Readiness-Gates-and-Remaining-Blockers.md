# SCANER — Production Readiness Gates and Remaining Blockers (after REC-05)

**Verdict: NO-GO for release. CONDITIONAL GO for a supervised pilot of browser autofill**, limited to approved synthetic or non-binding sites, with the two limitations in section 3 accepted in writing.

---

## 1. Where the project stands

| | REC-04 accepted | After REC-05 |
|---|---|---|
| Implementation, overall | 143.0/180 = 79.4% | **148.0/180 = 82.2%** |
| Implementation, core MVP | 132.5/145 = 91.4% | **137.5/145 = 94.8%** |
| Verification, runtime only | 105/180 = 58.3% | **110/180 = 61.1%** |
| Verification, runtime or test | 153/180 = 85.0% | **158/180 = 87.8%** |
| Findings | 99, 60 resolved | **111, 79 resolved** |
| P0 open | 9 | **4** |
| Backend tests passing | 289 | **334** |

The five P0s closed were all the browser and packaging ones. The four that remain are one cluster: the desktop companion.

## 2. The gates

| Gate | State | What it needs |
|---|---|---|
| **G1 — DEC-14 authorization** | **BLOCKED** | External. Not a code gate and never was. No amount of completion moves it. |
| **G2 — IP and privacy review** | **BLOCKED** | External. Now has more to review: a browser extension that reads pages and writes into them. |
| **G3 — No open P0** | **BLOCKED** | 4 open, all REC-06: the companion crashes on every insertion, its password guard is inert, its insertion path is dead code, and it bypasses the shared eligibility engine. |
| **G4 — Core workflow verified** | **MET for the core** | Scan → OCR → extract → verify → autofill is runtime verified end to end, now including the browser. |
| **G5 — Security controls verified** | **PARTIAL** | Deliverable 04 is evidence, not a security review. No penetration test, no third-party review. F-BRW-018 is open. |
| **G6 — Encryption at rest, fail-closed start** | **MET** | REC-04, re-verified by every REC-05 run: each used a fresh key pair and the encrypted path. |
| **G7 — Packaging and uninstall** | **BLOCKED** | C39 at 0.50. The native-host installer and uninstaller work and are verified; distribution, uninstall with data preservation (F-PKG-005), build checksums and provenance (F-PKG-006) and supervised shutdown (F-PKG-013) are not done. |
| **G8 — Scanner and mobile hardware** | **BLOCKED** | C05 at 0.00; six findings, all REC-07. |
| **G9 — System-wide autofill** | **BLOCKED** | C41 at 0.00, reconciled to REC-06. Browser autofill is not system-wide autofill and is not offered as a substitute. |
| **G10 — Localisation and settings** | **BLOCKED** | C40/C37, REC-08. The extension matches Bangla field labels; the product is not localised. |

## 3. The two limitations a pilot would accept

**F-BRW-017 — the fill journey is verified on a build, not on the shipped package.** One manifest key differs: the synthetic loopback origin sits in `host_permissions` rather than `optional_host_permissions`. The difference is measured byte for byte and key by key, and the shipped package's least-privilege behaviour is verified on the shipped package itself. What is missing is the shipped package completing a fill after a real operator grant. A supervised pilot would supply exactly that evidence, with an operator present — which is also the only way it can currently be obtained.

**F-BRW-018 — one Chrome permission grant in six resolved without an operator.** Disclosed as intermittent, root cause not determined, and bounded by the fact that a grant permits reading a page, not filling one: detect, preview and explicit confirm still stand between it and any value, and the server re-decides at both. A pilot on Chrome should be treated as carrying this open question; Edge showed it in none of its observations.

Neither is offered as resolved, and neither should be closed on the evidence now in hand.

## 4. What must not be done yet

- No real visa portal. No real customer or identity records. Neither was touched in this batch and neither is unblocked by it.
- No production deployment or release. The public-repository authorization covers publication of the source, and nothing else; the brief says so and it remains true.
- No unsupervised autofill on a binding form. Nothing in the product auto-submits, and nothing should be configured to.
- No closing of F-BRW-017 or F-BRW-018 on the strength of this batch's evidence.

## 5. The honest shape of it

The product's core is now demonstrable end to end, in a real browser, with the values read back out of the page rather than claimed. That is a real change from REC-04, where the browser half existed only as a prototype that had never reached the backend.

What has not changed is the shape of the remaining work. The desktop companion is four open P0s and has never run. Scanner and mobile hardware are untouched. Packaging stops at "it installs on this machine". And the two external gates, DEC-14 and the privacy review, were never going to be closed by engineering.

The completion percentage moved 2.8 points. The thing worth reporting is not the percentage: it is that one of the product's two autofill surfaces now works, and is verified to work, with the parts that are not verified named rather than averaged away.

## 6. Recommendation

Accept REC-05 with the two disclosed limitations recorded. Begin REC-06 — the desktop companion and system-wide Quick Insert — only on the Main Architect's acceptance; the four remaining P0s are all there, and C41 has been reconciled to that batch.

---

## 7. Commit, remote and working tree

| | |
|---|---|
| Branch | `recovery/REC-05` |
| Baseline | `6eb1a61` (`recovery/REC-04`, accepted) |
| Commits in this batch | `7d7507e`, `94b1df4`, `a787fce`, `bbbb58c`, `7338ac3`, `0ccf11b`, `33d2337`, `0ad0656`, `6308262`, and this one |
| Working tree | clean at `6308262` |
| Remote | `https://github.com/moynull15-14141/Scanner.git` |

## 8. Push record

**Before pushing**, the new material was scanned: no `.db`, `.sqlite`, `.key`, `.pem`, `.env` or `session.json`; no private-key headers, no `SCANER_DB_KEY` or `SCANER_MASTER_KEY_B64` value, no bearer token or API key in any file, including the native-host logs, which were committed unredacted and can be read directly. The only identity values in the evidence — a name, a date of birth and a document number — belong to the synthetic subject the harness creates and destroys; no real record was used at any point. The built extension package under `audit/SCANER-REC-05/package/` is excluded as a build artefact, since `scripts/package_extension.py` regenerates it and one variant carries a machine-specific origin.

**The push.** `git push origin recovery/REC-05`, creating the branch on the remote. Verified with `git ls-remote`:

| Ref | Commit |
|---|---|
| `refs/heads/recovery/REC-05` | **`6308262`** — matches the local head |
| `refs/heads/recovery/REC-04` | `6eb1a61` — unchanged |
| `refs/heads/recovery/REC-03` | `5ae41cb` — unchanged |
| `refs/heads/recovery/REC-02` | `8cae0a5` — unchanged |
| `refs/heads/master` | `bc0dcf1` — unchanged |

Nothing was force-pushed, no history was rewritten, and no branch other than `recovery/REC-05` was written to. This commit, which adds the record above, is pushed to the same branch immediately after it; the repository's history is complete and continuous from the transfer bundle forward.

**This does not authorize release.** The owner's authorization covers publishing the source to that repository and nothing else. DEC-14 remains mandatory, and the verdict in this document stands.

---

## 9. Machine state left behind

The HKCU native-messaging registration created for the browser verification has been removed — `uninstall-host.ps1 -Browser Both -RemoveFiles`, which reported both keys removed and both generated files deleted. Nothing of this batch's verification remains registered on the owner's machine. Re-register with `install-host.ps1` when the extension is next exercised.
