# SCANER Windows Packaging (PH-11.05)

- Unified launcher: `packaging/launcher.py start|stop|restart|health|diagnostics`
- Application/data separation: code in install dir, data in `data/`
  (configurable via `SCANER_DATA_DIR`); upgrade/uninstall preserve data
  unless explicitly deleted.
- Production: SQLCipher via `SCANER_DB_KEY`, master key via OS keystore
  (`SCANER_MASTER_KEY_B64` injection point); plaintext fallback refused.
- Native host: `launcher.py register-native-host --extension-id <id>`
  then `install.ps1` writes Chrome/Edge registry entries.
- Desktop Companion: `companion/` (PH-11.02).

**Unverified:** Windows installation, SQLCipher Windows compatibility,
OS keystore runtime, native-host registration in real Chrome/Edge.
No installer or extension is published.
