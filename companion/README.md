# SCANER Desktop Autofill Companion (PH-11.02)

Windows-first companion reusing the universal mapping, verified-profile
and eligibility services. Explicit invocation (Ctrl+Shift+Space),
Quick Insert panel, Fill This/Selected/All, application-specific
mappings (rules only), controlled clipboard fallback with best-effort
clearing. No background collection, keylogging, secure-desktop or
password-control interaction; confirmation binds target app/window/
control/approved values and aborts if destination changes.

Install (Windows, unverified): Python 3.12, `pip install comtypes`,
register native host, run `python -m companion.quick_insert`.
Actual Windows UI Automation behaviour is **unverified** until tested
on supported Windows hardware.
