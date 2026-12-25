# PH-12.05 Evidence Matrix

| Capability | Evidence class |
|---|---|
| Launcher start/stop/health/diagnostics | Source implemented; Linux health verified earlier |
| Production fail-closed (no plaintext) | Runtime verified on Linux (exit 2) |
| SQLCipher encrypted DB | Runtime verified on Linux; Windows unverified |
| Windows OS keystore | Source-only / environment-blocked |
| Installer upgrade/uninstall preservation | Source implemented; hardware/OS unverified |
| MV3 extension backend binding/token | Runtime verified (synthetic API tests) |
| Extension in desktop Chrome/Edge | Environment-blocked (headless shell only) |
| Native-host registration | Source implemented; Windows unverified |
| Windows UIA companion + shortcut | Source-only; portable adapter tests pass |
| WIA scanner acquisition | Source implemented; hardware unverified |
| TWAIN | Not implemented beyond adapter boundary |
| Mobile pairing/review queue | Runtime verified locally; real phone unverified |
| Owner test package | Build verified (zip + SHA-256 below) |

Owner test package: ../scaner-owner-test.zip (143 files, 5.9 MB)
SHA-256: abab0d1fbe3ddd1897e819ac401b29c888fd555eb0e3596262a98448a984899f
Provenance: built on Linux from commit f41d038 sources; no Windows build.
