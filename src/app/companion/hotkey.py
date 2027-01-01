"""The global shortcut: opt-in, conflict-aware and reversible.

Section 5. Three properties the previous implementation did not have:

* **Opt-in.** A global hotkey is a claim on every application on the machine,
  so it is off until the operator turns it on. ``companion.json`` in the
  workspace records that choice; with no file there is no hotkey.
* **Conflict detection.** ``RegisterHotKey`` fails with
  ``ERROR_HOTKEY_ALREADY_REGISTERED`` when something else owns the
  combination. The previous code printed "already in use?" and exited 1,
  which leaves the operator guessing. This reports the conflict, keeps the
  companion running, and offers the alternatives that are free.
* **Reversible.** Registration is undone on exit, including when the process
  is interrupted, and the recorded choice can be cleared without editing
  anything by hand.

This module registers a shortcut. It does not read keystrokes: there is no
hook, no key logging, and nothing is observed between activations.
"""
from __future__ import annotations

import ctypes
import json
import sys
from pathlib import Path

from .shared import data_dir

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

MODIFIERS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT,
             "shift": MOD_SHIFT, "win": MOD_WIN}

#: Virtual key codes for the keys a shortcut may use. Deliberately small: a
#: shortcut the operator cannot describe is a shortcut they cannot reclaim.
KEYS = {"space": 0x20, "insert": 0x2D, "f2": 0x71, "f4": 0x73, "f8": 0x77,
        "f9": 0x78, "f10": 0x79, "f12": 0x7B,
        **{chr(code): code for code in range(ord("A"), ord("Z") + 1)},
        **{chr(code).lower(): code for code in range(ord("A"), ord("Z") + 1)}}

DEFAULT_SHORTCUT = "ctrl+shift+space"

#: Offered when the preferred combination is taken.
ALTERNATIVES = ("ctrl+shift+space", "ctrl+alt+insert", "ctrl+shift+f9",
                "ctrl+alt+f12", "ctrl+shift+insert")


class ShortcutError(RuntimeError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def settings_file() -> Path:
    return data_dir() / "companion.json"


def load_settings() -> dict:
    path = settings_file()
    if not path.exists():
        return {"shortcut_enabled": False, "shortcut": DEFAULT_SHORTCUT}
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {"shortcut_enabled": False, "shortcut": DEFAULT_SHORTCUT}
    return {"shortcut_enabled": bool(data.get("shortcut_enabled", False)),
            "shortcut": str(data.get("shortcut", DEFAULT_SHORTCUT))}


def save_settings(*, enabled: bool, shortcut: str = DEFAULT_SHORTCUT) -> dict:
    """Record the operator's choice. Writing nothing is also a valid state."""
    parse(shortcut)  # refuse to record something that cannot be registered
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"shortcut_enabled": bool(enabled), "shortcut": shortcut,
               "note": ("Written by the SCANER companion. Delete this file to "
                        "remove the global shortcut entirely.")}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def parse(shortcut: str) -> tuple[int, int]:
    """``"ctrl+shift+space"`` -> ``(modifiers, virtual key)``."""
    parts = [p.strip().lower() for p in str(shortcut).split("+") if p.strip()]
    if not parts:
        raise ShortcutError("shortcut_empty")
    modifiers = 0
    key = None
    for part in parts:
        if part in MODIFIERS:
            modifiers |= MODIFIERS[part]
        elif part in KEYS:
            if key is not None:
                raise ShortcutError("shortcut_two_keys", shortcut)
            key = KEYS[part]
        else:
            raise ShortcutError("shortcut_unknown_key", part)
    if key is None:
        raise ShortcutError("shortcut_no_key", shortcut)
    if not modifiers:
        # A bare key would swallow that key everywhere on the machine.
        raise ShortcutError("shortcut_needs_a_modifier", shortcut)
    return modifiers | MOD_NOREPEAT, key


def available() -> bool:
    return sys.platform == "win32"


class GlobalShortcut:
    """Registers on enter, unregisters on exit. Always both."""

    def __init__(self, shortcut: str = DEFAULT_SHORTCUT, hotkey_id: int = 1):
        self.shortcut = shortcut
        self.hotkey_id = hotkey_id
        self.registered = False
        self._user32 = ctypes.windll.user32 if available() else None

    def __enter__(self) -> "GlobalShortcut":
        self.register()
        return self

    def __exit__(self, *exc) -> None:
        self.unregister()

    def register(self) -> None:
        if not available():
            raise ShortcutError("windows_only")
        modifiers, key = parse(self.shortcut)
        if self._user32.RegisterHotKey(None, self.hotkey_id, modifiers, key):
            self.registered = True
            return
        error = ctypes.get_last_error() or ctypes.GetLastError()
        if error == ERROR_HOTKEY_ALREADY_REGISTERED:
            raise ShortcutError("shortcut_already_registered", self.shortcut)
        raise ShortcutError("shortcut_registration_failed", f"error {error}")

    def unregister(self) -> None:
        if self.registered and self._user32 is not None:
            self._user32.UnregisterHotKey(None, self.hotkey_id)
            self.registered = False


def find_conflicts(candidates=ALTERNATIVES) -> dict:
    """Which of the offered combinations are free, right now.

    Tested by taking each one briefly and letting it go again -- there is no
    Windows call that asks "is this taken" without taking it. The probe uses
    its own id so it cannot disturb a shortcut this process already holds.
    """
    report = {}
    for candidate in candidates:
        try:
            probe = GlobalShortcut(candidate, hotkey_id=0x4000)
            probe.register()
            probe.unregister()
            report[candidate] = "free"
        except ShortcutError as exc:
            report[candidate] = exc.code
    return report
