"""Executable companion entry point (Windows): global shortcut
Ctrl+Shift+Space via RegisterHotKey, Quick Insert panel on activation.
Portable adapter logic is separate; UIA insertion is Windows-only and
revalidates destination/password restrictions before writing."""
import sys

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
                from .quick_insert import show_panel as show_quick_insert
                show_quick_insert([], lambda *_: None)
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        user32.UnregisterHotKey(None, 1)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
