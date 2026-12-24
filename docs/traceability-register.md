# SCANER Requirements Traceability Register (PH-04.01)

Baseline: Master PRD v0.9 (PH-01.03), accepted in PH-01.04. DEC-01–15,
C01–40, U01–22, and master roadmap PH-00–14 are preserved unchanged.
PH-04 is only the core application foundation master phase; subsequent
master phases are not consolidated into PH-04.

## Module → capability mapping

| Module (PH-03) | Capabilities | UX | Primary master phase |
|---|---|---|---|
| core/platform | C31, C36, C37, C39, C40 (foundation) | U01, U14 | PH-04 |
| identity-access | C35, C36 | U09, U18 | PH-04 |
| jobs | C30, C37 | U14, U15 | PH-04 foundation, PH-10 automation |
| documents/vault | C31, C34 | U10, U16 | PH-04 foundation, PH-05/07 workflow |
| capture/intake | C01, C03, C04, C06 | U01, U04, U05 | PH-05, PH-10/11 channels |
| image-processing | C02, C03, C04 | U03, U08 | PH-05 |
| ocr | C07, C08, C14 | U06, U08 | PH-06 |
| extraction | C09, C10, C11, C20, C23 | U08, U19 | PH-06 |
| profiles/subjects | C19, C20, C21, C22, C23, C24 | U07, U09, U17 | PH-07 |
| pdf-tools/studio | C13, C14, C15, C16, C17, C18 | U02, U03, U11, U22 | PH-08 |
| autofill/forms | C25, C26, C27, C28 | U07, U12, U13 | PH-09 |
| cases/packages | C29, C30, C32, C33 | U14, U16, U21 | PH-09 basic, PH-10 advanced |
| scanner/device | C05, C06 | U03, U04, U20 | PH-11 |
| intelligence (optional) | C12 | U18 | PH-11/14 optional |
| integrations | C38, C40 | U20 | PH-11/14 |
| hardening/release | C34, C36, C37 | — | PH-12 |
| pilot | DEC-14 | — | PH-13 |
| commercial | DEC-02, DEC-11 | U21 | PH-14 |

## Decision preservation

DEC-01 universal (no travel-hardcoded schema); DEC-02/11 editions as
entitlement direction only; DEC-03 Bangladesh-first, extensible; DEC-04
C01–40 + U01–22 catalogue, staged; DEC-05 Quick Tools + Professional
Workspace in the shell; DEC-06 no external AI API by default; DEC-07 web/
PWA/extension first; DEC-08 local-capable, cloud-ready hybrid; DEC-09
protected originals, candidate/verified separation; DEC-10 English+Bangla;
DEC-12 PH-00–14 gated batches; DEC-13 React/TS + FastAPI (SQLite local
edition per PH-03, PostgreSQL future path); DEC-14 pilot only with
authorization; DEC-15 working name.

## PH-04.01 scope within the roadmap

Foundation only: shell, auth/RBAC, workspace boundaries, DB/migrations,
encryption interfaces, job queue + demo job, health/system info, contracts,
tests. No C01–40 feature module is claimed functional in PH-04.01; planned
navigation is labelled with its master phase.

## PH-09.03 status update
C25 extension implemented, desktop runtime unverified (blocker retained).
C26/C27 runtime-verified on synthetic AcroForm. C29 basic cases/checklist
implemented; advanced workflow deferred to PH-10. See
docs/mvp-capability-matrix.md.

## Owner-approved roadmap update (PH-10.03, 2026-12-24)
- PH-11: browser inline field suggestions, Fill This Field, Fill All
  Matched Fields; Windows Desktop Autofill Companion (Windows UI
  Automation field detection, global shortcut, Quick Insert Panel,
  controlled clipboard fallback, reusable application-specific mappings).
  Reuse universal mapping/verified-profile/eligibility services across
  browser, PDF and desktop. Explicit activation, profile selection,
  preview and confirmation required; never silently overwrite, submit,
  or fill passwords/OTP/CAPTCHA/signatures/consent.
- PH-12: security, compatibility and runtime validation.
- PH-13: authorized office pilot.
