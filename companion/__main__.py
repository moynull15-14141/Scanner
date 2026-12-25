"""Executable companion entry point (Windows): global shortcut
Ctrl+Shift+Space via RegisterHotKey, Quick Insert panel on activation.
Portable adapter logic is separate; UIA insertion is Windows-only and
revalidates destination/password restrictions before writing."""
import sys

def fetch_profiles():
    """Authorized profile discovery from the local SCANER service using
    the scoped companion token file; empty list when unavailable."""
    import json, os, urllib.request
    token_path = os.environ.get("SCANER_COMPANION_TOKEN_FILE", "")
    headers = {}
    if token_path and os.path.exists(token_path):
        headers["Authorization"] = "Bearer " + open(token_path).read().strip()
    try:
        request = urllib.request.Request(
            "http://127.0.0.1:8765/api/v1/profiles", headers=headers)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read()).get("profiles", [])
    except Exception:
        return []


def on_profile_selected(profile):
    """Preview/confirm then UIA insertion with destination revalidation;
    clipboard fallback when the focused control is unsupported."""
    from .adapter import fill_controls
    from .windows_uia import focused_control
    control = focused_control()
    if control is None or getattr(control, "is_password", False):
        return {"inserted": False, "reason": "protected_or_no_control"}
    approved = profile.get("approved_fields", {}) if isinstance(profile, dict) else {}
    return fill_controls([control], approved)


def main() -> int:
    if sys.platform != "win32":
        print("Companion requires Windows; portable adapters only here.")
        return 2
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    MOD_CONTROL, MOD_SHIFT, VK_SPACE = 0x0002, 0x0004, 0x20
    if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_SHIFT, VK_SPACE):
        print("Shortcut registration failed (already in use?)")
        return 1
    print("SCANER companion running; Ctrl+Shift+Space opens Quick Insert.")
    msg = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                from .quick_insert import show_panel
                profiles = fetch_profiles()
                show_panel(profiles, on_profile_selected)
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        user32.UnregisterHotKey(None, 1)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
