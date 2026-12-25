# SCANER PH-12.01 Capability Audit & Gap Register

Evidence date: 2026-12-25. Baseline `e1b6de9`. Synthetic verification
only; source/API tests do not prove real-world usability.

## Runtime verification matrix

| Capability | State | Evidence |
|---|---|---|
| Auth/RBAC/workspace, vault encryption | Verified (synthetic) | PH-04 tests, screenshots |
| Scan studio, batch, regions, A4 | Verified (synthetic) | PH-05 tests/screenshots |
| OCR EN/BN, extraction, MRZ/NID safe resolution | Verified (synthetic) | PH-06 tests; real documents unverified |
| Profiles, readiness, lifecycle | Verified (synthetic) | PH-07 tests |
| PDF workspace/privacy/redaction/searchable | Verified (synthetic); Bangla shaping partial | PH-08 tests |
| PDF form filling, mapping registry | Verified (synthetic AcroForm) | PH-09.01 tests |
| Browser extension backend binding | Partially verified | PH-09.02/11.01 API tests |
| Browser extension desktop runtime/native host | Environment-blocked | Headless-shell cannot load extensions |
| Cases, packages, templates, batch | Verified (synthetic); OCR batch timeout noted | PH-10.01/02 tests |
| Admin/settings/sharing/collection | Verified (synthetic); enforcement partial | PH-10.03 tests |
| Windows UIA companion + shortcut | Source-only | Portable adapter tests only |
| Scanner WIA/TWAIN | Source-only/synthetic adapter | WIA returns 501 unvalidated |
| Mobile pairing/transfer | Locally verified; real phone unverified | PH-11.04 tests |
| Windows packaging/SQLCipher/keystore | Source-only; launcher verified on Linux | Production plaintext refusal verified |
| Jobs/Audit/Settings UI | Fixed in PH-12.01 (was disabled nav) | New system endpoints + views |

## Prioritized gaps

### P0 — blocks production/pilot
1. Desktop Chrome/Edge extension + native-host runtime validation.
2. Windows installer, SQLCipher Windows, OS keystore runtime.
3. Production security hardening: settings enforcement (retention,
   session), sharing recipient workflow, extension token auth path
   enforcement, ZIP upload restriction review.
4. Office authorization/IP/privacy gates (DEC-14) before real records.
5. Real-document OCR/extraction validation under authorization.

### P1 — blocks device workflows
6. Windows UIA companion + global shortcut registration on Windows.
7. Physical scanner WIA/TWAIN compatibility (make/model unknown).
8. Real-phone mobile pairing over office LAN, transport security review.
9. Batch OCR timeout under load: queue concurrency/timeout policy.

### P2 — quality/completeness
10. Rich template layout (formatting/tables/wrapping).
11. Bangla searchable-PDF shaping fidelity.
12. Component-level EN/BN localization consistency (mixed labels remain).
13. Flat-form overlay filling; XFA/signed PDF handling disclosure.
14. Sharing recipient download page; collection review actions UI.

### P3 — polish
15. Thumbnail drag-reorder, PDF zoom controls.
16. Duplicate-profile merge workflow (currently review-only by design).

## Shared-service reuse audit
Profile readiness/eligibility, mapping registry, encrypted document
service, workspace authorization and audit are reused across PDF,
browser, templates, cases, scanner, mobile and companion adapter.
No duplicate eligibility engine found. Companion mapping aliases are a
portable copy of extension aliases — consolidate in PH-12.03.

## PH-12 implementation checklist
- [ ] 12.02 Security hardening: settings enforcement, token auth path,
      ZIP restriction, session/retention policy, audit review UI depth.
- [ ] 12.03 Browser/desktop runtime validation on Windows + alias
      consolidation + shortcut registration.
- [ ] 12.04 Scanner/mobile device validation on office hardware.
- [ ] 12.05 Packaging: Windows installer, SQLCipher, OS keystore,
      upgrade/uninstall data preservation test.
- [ ] 12.06 Quality: OCR batch policy, Bangla shaping, rich templates,
      localization consistency, recipient workflow.

## Windows & office-device testing checklist (Product Owner)
- [ ] Windows PC: install, first-run setup, SQLCipher DB created,
      restart persistence, uninstall preserves data.
- [ ] Chrome + Edge: load unpacked extension, native host registration,
      inline suggestion, Fill This/All on synthetic form, wrong-origin
      and stale-preview rejection.
- [ ] Companion: shortcut opens Quick Insert in Word/Excel/Notepad,
      fill + clipboard fallback + clearing, password field refusal.
- [ ] Scanner: make/model/driver, WIA/TWAIN discovery, ADF/duplex,
      300dpi A4 scan into Scan Studio, cancellation.
- [ ] Phone: QR pairing on office LAN, camera capture, review queue,
      expiry/revocation.
- [ ] Office facts: PC specs, admin rights, network, scanner model.

## PH-12.02 security hardening update (2026-12-25)
Implemented: deactivated-user session revocation on every request,
workspace session_minutes enforcement, ZIP traversal/bomb/entry
validation, exact-version share download with scope/expiry/revocation,
retention run (expired shares revoked, legal-hold protected), encrypted
backup manifest with SHA-256 integrity, audit action filtering with
actor visibility. Remaining: idle-timeout distinction, full restore
execution, extension-token Bearer enforcement path, DEC-14 and
Windows/device blockers unchanged. PH-12 sequence preserved:
12.03 functional, 12.04 UI/UX, 12.05 Windows/packaging/device,
12.06 final QA/RC.

## PH-12.03 update (2026-12-25)
Part A: scoped extension Bearer enforcement (invalid/revoked 401),
idle timeout separate from absolute expiry (last_activity_at),
retention incl. expired collections, encrypted backup archive +
isolated restore verification, view-only share cannot download.
Part B: shared aliases.json (extension+companion), batch limit 20,
template wrapping/pagination/bold/table rows, flat PDF overlay
preview/confirm, collection review actions. Partial: Bangla shaping
fidelity, PDF drag-reorder/zoom polish, OCR concurrency tuning —
PH-12.04/06. Duplicate profiles remain review-only.
