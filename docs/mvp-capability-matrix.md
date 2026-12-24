# SCANER Core MVP Capability Matrix (PH-09.03)

| Capability | Implemented | Runtime-verified (synthetic) | Limited | Unverified |
|---|---|---|---|---|
| Auth/RBAC/workspace, encrypted vault (C31/C35/C36) | Yes | Yes | SQLCipher Windows packaging | OS keystore |
| Scan studio + batch + A4 (C01–C04) | Yes | Yes | Classical detection thresholds | Real scanner/camera devices |
| OCR EN/BN + extraction (C07/C09/C10) | Yes | Yes | Table layout | Real-document accuracy |
| MRZ/NID identity + safe resolution (C11/C20/C21) | Yes | Yes | OCR-dependent MRZ | Authenticity (never claimed) |
| Profiles/readiness/lifecycle (C19/C20/C24) | Yes | Yes | Bounded decrypted search | — |
| PDF workspace/searchable/redaction (C13/C14/C16/C18) | Yes | Yes | Bangla ToUnicode shaping; raster redaction only | Signed/XFA editing (blocked) |
| Form mapping + PDF fill (C26/C27) | Yes | Yes | Same-name suggestion default | Flat overlay fill |
| Browser extension autofill (C25) | Yes | Backend + protocol only | — | **Desktop Chrome/Edge runtime + native-host registration** |
| Cases/checklist (C29 basic) | Yes | Yes | Minimal grouping | Advanced workflow (PH-10) |
| Jobs/audit (C30/C36/C37 basic) | Yes | Yes | — | Reporting dashboards |

Blockers before pilot: desktop Chrome/Edge extension validation; office
hardware/scanner verification; Windows packaging + SQLCipher + OS keystore;
M&N written authorization/IP/privacy review (DEC-14); real-document OCR
validation under authorization. No public deployment, no real customer data.
