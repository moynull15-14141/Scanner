"""The controlled clipboard fallback.

Section 8. The fallback exists because some ordinary destinations offer no
pattern SCANER can write through, and retyping a passport number by hand is
how transcription errors get into applications. It is deliberately narrow:

* One value at a time, the one the operator approved, for a destination they
  explicitly authorized.
* Never for a blocked or unidentified control. A control SCANER refused to
  fill is not a control it helps the operator fill another way -- that would
  make the field policy a formality.
* No simulated paste. Sending Ctrl+V means sending it to whatever has focus
  when it arrives, which may not be the window the operator meant.
* Cleared afterwards, but only if it is still ours: content the operator
  copied in the meantime is never destroyed.
* No monitoring. The clipboard is read once, to know what to restore, and
  once at clear time to know whether our value is still there.

**Never logged.** No function here writes a value anywhere but the clipboard.

Windows limitations, disclosed rather than glossed: clipboard **history**
(Win+V) and **cloud sync** keep copies outside this process. SCANER asks
Windows to exclude its value from both, using the documented clipboard
formats, but that is a request to the shell, not a guarantee -- and a
clipboard manager installed by someone else will not honour it. The panel
says so before it copies.
"""
from __future__ import annotations

import ctypes
import hashlib
import sys
import threading

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

DISCLOSURE = (
    "The value is placed on the Windows clipboard so you can paste it "
    "yourself. SCANER asks Windows to keep it out of clipboard history "
    "(Win+V) and cloud sync, but cannot guarantee it: another clipboard "
    "manager may still keep a copy. SCANER will clear the value in "
    "{seconds}, unless you copy something else first -- in which "
    "case your content is left alone.")

PASTE_GUIDANCE = (
    "Click the field you want it in, then press Ctrl+V. SCANER will not "
    "paste for you: it cannot be sure which window would receive it.")


class ClipboardUnavailable(RuntimeError):
    pass


class WindowsClipboard:
    """Minimal clipboard backend. Opens, acts, closes -- never holds it."""

    def __init__(self):
        if sys.platform != "win32":
            raise ClipboardUnavailable("windows_only")
        self.user32 = ctypes.windll.user32
        self.kernel32 = ctypes.windll.kernel32
        # Without these, ctypes assumes every function returns a C int, so a
        # 64-bit HGLOBAL comes back truncated. GlobalLock was then handed a
        # broken handle, returned NULL, and memmove wrote to address zero --
        # an access violation on the first real use of the fallback. Found by
        # running it against a real clipboard; the fake backend in the tests
        # has no handles to truncate.
        self.kernel32.GlobalAlloc.restype = ctypes.c_void_p
        self.kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        self.kernel32.GlobalLock.restype = ctypes.c_void_p
        self.kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        self.kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        self.kernel32.GlobalFree.restype = ctypes.c_void_p
        self.kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        self.user32.GetClipboardData.restype = ctypes.c_void_p
        self.user32.GetClipboardData.argtypes = [ctypes.c_uint]
        self.user32.SetClipboardData.restype = ctypes.c_void_p
        self.user32.SetClipboardData.argtypes = [ctypes.c_uint,
                                                 ctypes.c_void_p]
        # Documented formats that ask the shell to leave this content out of
        # clipboard history and the cloud clipboard.
        self._exclusions = [
            self.user32.RegisterClipboardFormatW(name) for name in
            ("ExcludeClipboardContentFromMonitorProcessing",
             "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")]

    def _open(self) -> None:
        for _ in range(10):
            if self.user32.OpenClipboard(None):
                return
            ctypes.windll.kernel32.Sleep(20)
        raise ClipboardUnavailable("clipboard_busy")

    def get_text(self) -> str:
        self._open()
        try:
            handle = self.user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            pointer = self.kernel32.GlobalLock(handle)
            if not pointer:
                return ""
            try:
                return ctypes.c_wchar_p(pointer).value or ""
            finally:
                self.kernel32.GlobalUnlock(handle)
        finally:
            self.user32.CloseClipboard()

    def set_text(self, value: str, *, exclude_from_history: bool = True) -> None:
        data = ctypes.create_unicode_buffer(value)
        size = ctypes.sizeof(data)
        self._open()
        try:
            self.user32.EmptyClipboard()
            handle = self.kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not handle:
                raise ClipboardUnavailable("clipboard_allocation_failed")
            pointer = self.kernel32.GlobalLock(handle)
            if not pointer:
                self.kernel32.GlobalFree(handle)
                raise ClipboardUnavailable("clipboard_lock_failed")
            ctypes.memmove(pointer, data, size)
            self.kernel32.GlobalUnlock(handle)
            if not self.user32.SetClipboardData(CF_UNICODETEXT, handle):
                # Ownership only passes to the clipboard on success; freeing
                # it otherwise is the difference between a failed copy and a
                # leak on every failed copy.
                self.kernel32.GlobalFree(handle)
                raise ClipboardUnavailable("clipboard_write_refused")
            if exclude_from_history and value:
                for fmt in self._exclusions:
                    if fmt:
                        marker = self.kernel32.GlobalAlloc(GMEM_MOVEABLE, 4)
                        if not marker:
                            continue
                        pointer = self.kernel32.GlobalLock(marker)
                        if not pointer:
                            self.kernel32.GlobalFree(marker)
                            continue
                        ctypes.memset(pointer, 0, 4)
                        self.kernel32.GlobalUnlock(marker)
                        if not self.user32.SetClipboardData(fmt, marker):
                            self.kernel32.GlobalFree(marker)
        finally:
            self.user32.CloseClipboard()


#: Digests of the values SCANER has placed on the clipboard this session.
#: Digests, not values: the point of the clean-up is not to hold a copy of
#: what it is cleaning up. Bounded, so a long session cannot grow it without
#: limit.
_PLACED: list[str] = []
_PLACED_LIMIT = 32


def _digest(value: str) -> str:
    return hashlib.sha256(("scaner-clipboard:" + (value or "")).encode(
        "utf-8")).hexdigest()


def _remember(value: str) -> None:
    if not value:
        return
    _PLACED.append(_digest(value))
    del _PLACED[:-_PLACED_LIMIT]


def _was_ours(value: str) -> bool:
    return bool(value) and _digest(value) in _PLACED


class ClipboardGuard:
    """Copy one approved value, and clear it again if it is still ours."""

    def __init__(self, backend):
        self.backend = backend  # get_text()/set_text(value)

    def copy_with_clear(self, value: str, clear_after_seconds: float = 30):
        previous = self.backend.get_text()
        _remember(value)
        self.backend.set_text(value)

        def clear():
            # Only clear if our value is still present; never destroy
            # unrelated clipboard content the user copied afterwards.
            if self.backend.get_text() != value:
                return
            # What was there before goes back -- unless SCANER put it there
            # too. Two fallbacks in a row would otherwise end with the first
            # approved value restored onto the clipboard by the clean-up
            # that was supposed to remove it. Observed in the REC-06 runtime
            # run, where "the clipboard was cleared" left the previous
            # approved value sitting on it.
            self.backend.set_text("" if _was_ours(previous)
                                  else (previous or ""))

        timer = threading.Timer(clear_after_seconds, clear)
        timer.daemon = True
        timer.start()
        return timer


def offer(value: str, *, classification: dict, seconds: int = 30,
          backend=None) -> dict:
    """The only entry point the panel uses. Refuses what the policy refuses.

    ``classification`` is the verdict :func:`companion.insertion.
    classify_control` gave for the destination. A control that was refused for
    policy reasons, or that could not be identified at all, gets no fallback:
    section 8 forbids using the clipboard to get around either.
    """
    reason = str(classification.get("reason", ""))
    if reason.startswith("policy_") or reason in (
            "password_control", "secure_desktop", "protected_process",
            "policy_not_loaded"):
        return {"copied": False, "reason": "refused_blocked_destination",
                "explanation": ("SCANER will not put a value on the clipboard "
                                "for a field it refuses to fill.")}
    if reason in ("target_changed", "window_changed"):
        return {"copied": False, "reason": "refused_unidentified_destination",
                "explanation": ("The destination changed, so SCANER cannot "
                                "tell where the value would go.")}

    try:
        guard = ClipboardGuard(backend or WindowsClipboard())
    except ClipboardUnavailable as exc:
        return {"copied": False, "reason": exc.args[0],
                "explanation": "The Windows clipboard is not available."}

    guard.copy_with_clear(value, clear_after_seconds=seconds)
    return {"copied": True, "reason": "", "seconds": seconds,
            "disclosure": DISCLOSURE.format(
                seconds=("1 second" if seconds == 1
                         else f"{seconds} seconds")),
            "guidance": PASTE_GUIDANCE}
