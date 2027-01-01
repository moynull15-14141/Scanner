"""Run the companion: connect, register the shortcut, wait.

``python -m companion`` with no arguments starts it. The shortcut is opt-in,
so the first run prints what to do rather than claiming a key combination
nobody asked for.

    python -m companion --enable-shortcut [ctrl+shift+space]
    python -m companion --disable-shortcut
    python -m companion --check          # connection, registry, conflicts
    python -m companion --once           # open the panel once, no shortcut
"""
from __future__ import annotations

import argparse
import ctypes
import sys

from . import hotkey, uia
from .service import NotConnected, Scaner, ServiceError
from .shared import RegistryMissing
from .workflow import Workflow


def check() -> int:
    """Say what is and is not ready, without changing anything."""
    print("SCANER Windows companion")
    try:
        from .adapter import registry_version
        print(f"  field registry : {registry_version()}")
    except RegistryMissing as exc:
        print(f"  field registry : MISSING -- {exc}")
        return 2

    service = Scaner()
    try:
        service.status()
        policy = service.policy()
        print(f"  SCANER         : connected, field policy "
              f"{policy.get('policy_version', '?')}")
    except (NotConnected, ServiceError) as exc:
        print(f"  SCANER         : not connected ({exc.code})")

    settings = hotkey.load_settings()
    print(f"  shortcut       : "
          f"{'enabled ' + settings['shortcut'] if settings['shortcut_enabled'] else 'disabled (opt-in)'}")
    if sys.platform == "win32":
        for combination, status in hotkey.find_conflicts().items():
            print(f"      {combination:<20} {status}")
        print(f"  UI Automation  : "
              f"{'available' if uia.available() else 'unavailable'}")
        print(f"  secure desktop : {uia.on_secure_desktop()}")
    return 0


def activate() -> None:
    """One Quick Insert activation: capture the target, then show the panel."""
    from .quick_insert import show_panel
    workflow = Workflow()
    try:
        workflow.connect()
        workflow.capture_target()
    except uia.UiaUnavailable as exc:
        print(f"Quick Insert could not read the focused control: {exc}")
        return
    show_panel(workflow)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="companion")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--enable-shortcut", nargs="?", const=
                        hotkey.DEFAULT_SHORTCUT, default=None)
    parser.add_argument("--disable-shortcut", action="store_true")
    args = parser.parse_args(argv)

    if args.check:
        return check()
    if args.disable_shortcut:
        hotkey.save_settings(enabled=False)
        print("Global shortcut disabled. The companion still runs from "
              "--once.")
        return 0
    if args.enable_shortcut:
        try:
            hotkey.save_settings(enabled=True, shortcut=args.enable_shortcut)
        except hotkey.ShortcutError as exc:
            print(f"Not recorded: {exc.code} {exc.detail}")
            return 2
        print(f"Global shortcut enabled: {args.enable_shortcut}. "
              "Remove it at any time with --disable-shortcut.")
        return 0
    if args.once:
        activate()
        return 0

    if sys.platform != "win32":
        print("The companion requires Windows. --check still works.")
        return 2

    settings = hotkey.load_settings()
    if not settings["shortcut_enabled"]:
        print("The global shortcut is opt-in and is not enabled.\n"
              "  python -m companion --enable-shortcut ctrl+shift+space\n"
              "  python -m companion --once   (open Quick Insert now)")
        return 0

    try:
        shortcut = hotkey.GlobalShortcut(settings["shortcut"])
        shortcut.register()
    except hotkey.ShortcutError as exc:
        print(f"Shortcut not registered: {exc.code} ({exc.detail})")
        if exc.code == "shortcut_already_registered":
            print("Another application already owns that combination. "
                  "These are free right now:")
            for combination, status in hotkey.find_conflicts().items():
                if status == "free":
                    print(f"  {combination}")
            print("Choose one with --enable-shortcut <combination>.")
        return 1

    print(f"SCANER companion running. {settings['shortcut']} opens Quick "
          f"Insert. Ctrl+C to stop; the shortcut is released on exit.")
    user32 = ctypes.windll.user32
    message = ctypes.wintypes.MSG() if hasattr(ctypes, "wintypes") else None
    if message is None:                                    # pragma: no cover
        from ctypes import wintypes
        message = wintypes.MSG()
    try:
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == hotkey.WM_HOTKEY:
                activate()
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))
    except KeyboardInterrupt:
        pass
    finally:
        shortcut.unregister()
        print("Shortcut released.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
