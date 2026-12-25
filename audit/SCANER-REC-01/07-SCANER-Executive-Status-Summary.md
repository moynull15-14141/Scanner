# 07 — SCANER Executive Status Summary

**For:** Md Moynul Hasan, Product Owner · **Mission:** SCANER-REC-01 · **Date:** 2026-12-25

---

## In one paragraph

SCANER's document core is real and well built — scanning, OCR, extraction, passport and
NID handling, profiles, PDF tools and form filling are genuinely implemented, with a
careful separation between machine-guessed and human-verified data that most products of
this kind get wrong. But the project is **not where the previous reports said it was**.
The two capabilities you named as principal goals — browser autofill and Windows
system-wide autofill — **do not work at all**, each broken by several independent faults.
**Backups cannot be restored**, because the archive leaves out the database and the
encryption key. And the software **cannot currently be installed on your PC**. Fifteen of
twenty-five previously "fixed" defects are still present. The verdict is **NO-GO**, with
an estimated **71–107 engineer-days** of recovery work.

---

## 1. Original product goals — and what actually exists

| Goal | Status |
|---|---|
| 1. Intelligent document capture and correction | **Built** — edge detection, perspective correction, deskew, crop, enhancement, quality checks |
| 2. Local OCR and editable text extraction | **Built**, but Tesseract is not installed, so unproven here |
| 3. Configurable structured document understanding | **Built** — versioned schemas, aliases, validators |
| 4. Human-verified document and identity data | **Built and well designed** — the candidate/verified separation is sound |
| 5. Universal reusable profiles | **Built** — with a real eligibility engine |
| 6. PDF and image productivity | **Mostly built** — Bangla searchable-PDF fidelity incomplete |
| 7. **Browser-based smart form autofill** | **Does not work** |
| 8. **Windows system-wide autofill** | **Does not work** |
| 9. Case management and document packages | **Built** |
| 10. Templates, batch and workflow automation | **Backend built; the screens are demonstrations** |
| 11. Secure mobile capture and scanner integration | **Both broken** |
| 12. Secure storage and production-ready desktop operation | **Storage strong; recovery absent; not installable** |

---

## 2. What is genuinely working

- **Document core:** capture → scan correction → OCR → classification → extraction →
  MRZ/NID → verified fields → profiles → PDF → form filling. Coherent and real.
- **Safety model:** machine-resolved data never becomes human-verified automatically;
  MRZ checksums are never presented as proof of authenticity; originals stay immutable;
  only eligible verified fields may be reused. This is genuinely good work.
- **Encryption:** AES-256-GCM with a fresh key per document wrapped by a master key, and
  **SQLCipher now proven to work on Windows** — I verified it myself: nothing readable on
  disk, wrong key rejected. This closes a gate that has been open for months.
- **The frontend builds cleanly** — install, typecheck and build all succeeded.
- **Upload defences are real:** size caps, file-signature checks, pixel and page limits,
  ZIP traversal and zip-bomb protection.
- **The project is honest in places it did not have to be:** TWAIN is openly marked
  unimplemented, and scanner results are labelled `hardware_verified: false`.

---

## 3. What is missing

- **Any way to restore a backup.** There is no restore function at all.
- **Multi-factor authentication** (required by your PRD).
- **Fill Selected Fields** in the browser (one of three approved modes).
- **Secure LAN transport**, so a real phone can never reach the software.
- **Uninstall, a build script, checksums and a license inventory** — there is no
  distributable package of any kind.
- **Any physical-device evidence.** No scanner has ever been tested.
- **Written office authorization, IP assignment and privacy review (DEC-14).**

## 4. What is defective

- **Browser autofill** — the native host cannot log in to the backend at all (it sends no
  session cookie and no CSRF token, both of which the server demands), so every request
  fails. Separately, the inline panel sends an incomplete request, has no profile
  selector, and two of its four actions are not wired up.
- **Windows autofill** — crashes the moment you use it. I reproduced it:
  `AttributeError: 'dict' object has no attribute 'label'`. The password protection is
  inert for the same reason, and the function that would actually type text into Word or
  Excel **is never called from anywhere**. It also bypasses the verification rules the
  rest of the product enforces.
- **Backups** — the archive contains encrypted document blobs but **not the database and
  not the key**, so it is undecryptable and unmappable. "Verify" only checks the archive
  against its own packing list and always passes.
- **Retention** — deletes nothing and reports success, including a hardcoded
  "legal hold protected: true" that no code backs up.
- **Mobile capture** — uploads to a web address that does not exist, approves its own
  pairing without asking you, and still puts the security token in the URL.
- **Scanner** — you can discover a scanner but not select it; images come back as BMP
  saved under a `.png` name; paper size and duplex are recorded as applied when they
  never were.
- **Installation** — dependencies cannot install on your PC (Python 3.14 is present, 3.12
  is required), and the built interface was never included, so even a successful install
  would show no screens.

## 5. What is partially implemented

Bangla searchable-PDF shaping · roughly a third of the interface is hardcoded English ·
Settings display values but cannot be changed · the Devices screen is status text, not a
scanner control · Templates and Batch create one hardcoded example each · the sharing
recipient workflow · OCR batch tuning · observability and reporting.

---

## 6. Actual completion percentages

| Measure | Result |
|---|---|
| **Core functional MVP (28 P0 capabilities)** | **78.6 %** |
| **Overall approved product (all 40 capabilities)** | **68.0 %** |
| Approved deferred (12 P1/P2, separate denominator) | 25.7 % |
| Frontend / UI | 68.8 % |
| Backend / API | 79.4 % |
| **Browser integration** | 31.3 % *(end-to-end function: **0 %**)* |
| **Windows companion** | 29.4 % *(end-to-end function: **0 %**)* |
| Scanner + mobile integration | 40.0 % |
| Security implementation | 66.1 % |
| **Runtime verification coverage** | **2.5 %** |
| Packaging and distribution | 27.8 % |

**Please read the last two rows together.** The 78.6 % describes code that exists and
that I read. Because the backend will not install on your PC, **almost none of it has
been proven to run on Windows**. The browser and desktop scores of 31 % and 29 % count
pieces that exist; as working features they are at zero.

---

## 7. Remaining development effort

**71–107 engineer-days (≈ 14–21 engineer-weeks)** for one engineer, or roughly **9–13
calendar weeks with three engineers**, since four batches can run in parallel after the
security work completes.

| Batch | Work | Days |
|---|---|---|
| REC-02 | Environment and core recovery | 5–8 |
| REC-03 | Security and data integrity | 8–12 |
| REC-04 | Core workflow completion | 6–9 |
| REC-05 | Browser autofill | 10–15 |
| REC-06 | Desktop autofill | 10–14 |
| REC-07 | Scanner and mobile | 8–12 |
| REC-08 | UI/UX completion | 8–12 |
| REC-09 | Packaging and distribution | 6–9 |
| REC-10 | Regression, performance, security QA | 6–10 |
| REC-11 | Release candidate and pilot readiness | 4–6 |

---

## 8. Current readiness

| Gate | Verdict |
|---|---|
| Core MVP functionality | **CONDITIONAL GO** |
| Windows installation | **NO-GO** |
| Office pilot | **NO-GO** |
| Commercial production | **NO-GO** |
| **Overall** | **NO-GO** |

---

## 9. Final evidence-based status table

| Measure | Value |
|---|---|
| Total approved capabilities | **40** (C01–C40) |
| In release scope (P0) | 28 |
| Approved deferred (P1/P2) | 12 |
| Complete | **18** |
| Partial | **14** |
| Missing | **5** (C12, C22, C28, C33, C38 — all approved deferrals) |
| Defective | **3** (C25 browser autofill, C34 retention/backup, C05 scanner) |
| Runtime-verified on Windows (application level) | **0** |
| Partially runtime-verified (component level) | **2** (SQLCipher library, frontend build) |
| Unverified / source-only / environment-blocked | **38** |
| P0 findings | **22** |
| P1 findings | **31** |
| P2 findings | **12** |
| P3 findings | **0** |
| **Total findings** | **65** |
| Previously reported defects re-confirmed present | **15 of 25** |
| Core MVP implementation | **78.6 %** |
| Overall approved implementation | **68.0 %** |
| Runtime verification coverage | **2.5 %** |
| Remaining effort | **71–107 engineer-days** |
| Core MVP readiness | **CONDITIONAL GO** |
| Windows installation readiness | **NO-GO** |
| Office pilot readiness | **NO-GO** |
| Commercial production readiness | **NO-GO** |

# FINAL VERDICT: NO-GO

---

## 10. Recommended next batch

**REC-02 — Environment Setup & Core Application Recovery**, immediately followed by
**REC-03 — Critical Security & Data Integrity**.

Three things should start now, in parallel, because they do not depend on each other:

1. **Install Python 3.12 and Tesseract with Bengali, restore the Git repository, and
   build the interface.** Until this is done, nothing beyond reading the code can be
   verified — including everything in this audit that is marked blocked.
2. **Make backups restorable.** This is the single highest-value fix in the project. If
   your office begins using SCANER before it is fixed, a disk failure or a lost Windows
   profile would destroy every document permanently, with no recovery.
3. **Begin the DEC-14 written authorization, IP assignment and privacy review.** These
   are your decisions and your lawyer's, not engineering tasks, and they have lead time
   that no amount of development can shorten.

A closing note on process. The recurring pattern behind fifteen re-confirmed defects is
that each fix was applied to **one side of an interface** while the other side was left
alone, and the accompanying test exercised only the side that changed. The companion's
two tests pass against a stand-in class and therefore cannot see the fault that makes the
real companion crash on first use. I recommend that the recovery work treat
**"verified" as meaning observed running on Windows**, and that no defect be marked
closed on the basis of a code change alone.

---

**Implementation has not begun. Awaiting your approval and the Main Architect's approval
of the recovery roadmap (deliverable 04) before any development starts.**
