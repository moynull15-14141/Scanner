"""A synthetic Windows application with real controls, for REC-06 §9.

Not a mock. This creates an actual top-level window with native Win32
controls, so UI Automation sees genuine ``Edit`` elements with a real
ValuePattern, a real ``IsPassword`` on the password box, real disabled and
read-only states, and a real window handle that can be closed or replaced
mid-test.

A tkinter form was tried first and rejected: tkinter draws its own widgets,
so UI Automation sees unnamed ``pane`` elements with no value pattern and
``IsPassword`` false on a ``show="*"`` entry. The companion refuses those,
correctly -- but refusing them proves nothing about insertion, and a
password box that does not report itself as one would have made the
password test meaningless.

Synthetic data only. No real person, document or portal is involved.

    python synthetic_app.py                 # the visa-style application form
    python synthetic_app.py --second-window # a second window, to test focus
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_BORDER = 0x00800000
WS_TABSTOP = 0x00010000
WS_DISABLED = 0x08000000
ES_PASSWORD = 0x0020
ES_READONLY = 0x0800
ES_AUTOHSCROLL = 0x0080
ES_MULTILINE = 0x0004
BS_PUSHBUTTON = 0x00000000
SW_SHOW = 5
WM_DESTROY = 0x0002
WM_SETFONT = 0x0030
CW_USEDEFAULT = 0x80000000


#: (label, kind) in tab order. "kind" decides the control's real style, and
#: therefore what UI Automation reports about it -- these are not labels on a
#: mock, they are the styles Windows itself enforces.
FIELDS = [
    ("Full name", "text"),
    ("Father's name", "text"),
    ("Date of birth", "text"),
    ("Nationality", "text"),
    ("Passport number", "text"),
    ("Date of issue", "text"),
    ("Date of expiry", "text"),
    ("Issuing authority", "text"),
    ("Email address", "text"),
    ("Mobile number", "text"),
    ("Present address", "text"),
    ("Reference number", "readonly"),
    ("Application status", "disabled"),
    ("Password", "password"),
    ("One-time code (OTP)", "text"),
    ("CAPTCHA", "text"),
    ("Signature", "text"),
    ("I agree to the declaration", "text"),
    ("Name", "text"),
    ("Date", "text"),
]

SECOND_WINDOW_FIELDS = [
    ("Full name", "text"),
    ("Passport number", "text"),
]


class Window:
    def __init__(self, title: str, fields, *, width=520):
        self.title = title
        self.fields = fields
        self.width = width
        self.hwnd = None
        self.controls: dict[str, int] = {}
        self._class = None
        self._wndproc = None

    def create(self) -> int:
        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND,
                                     ctypes.c_uint, ctypes.c_size_t,
                                     ctypes.c_ssize_t)
        # Without explicit argtypes, ctypes narrows the handle and the
        # parameters to int and DefWindowProcW raises OverflowError inside
        # the callback -- where the exception is swallowed, so the window
        # half-works and the failure only shows up as odd behaviour later.
        user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint,
                                          ctypes.c_size_t, ctypes.c_ssize_t]
        user32.DefWindowProcW.restype = ctypes.c_longlong

        def proc(hwnd, message, wparam, lparam):
            if message == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)

        self._wndproc = WNDPROC(proc)

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", ctypes.c_uint),
                        ("lpfnWndProc", WNDPROC),
                        ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE),
                        ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE),
                        ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        instance = kernel32.GetModuleHandleW(None)
        name = "ScanerSyntheticForm" + str(id(self))
        wndclass = WNDCLASS()
        wndclass.lpfnWndProc = self._wndproc
        wndclass.hInstance = instance
        wndclass.hCursor = user32.LoadCursorW(None, ctypes.c_wchar_p(32512))
        wndclass.hbrBackground = gdi32.GetStockObject(0)   # WHITE_BRUSH = 0
        wndclass.lpszClassName = name
        if not user32.RegisterClassW(ctypes.byref(wndclass)):
            raise ctypes.WinError(ctypes.get_last_error())
        self._class = name

        height = 60 + len(self.fields) * 32
        user32.CreateWindowExW.restype = wintypes.HWND
        self.hwnd = user32.CreateWindowExW(
            0, name, self.title, WS_OVERLAPPEDWINDOW, CW_USEDEFAULT,
            CW_USEDEFAULT, self.width, height, None, None, instance, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

        font = gdi32.GetStockObject(17)                    # DEFAULT_GUI_FONT
        for index, (label, kind) in enumerate(self.fields):
            top = 14 + index * 30
            # The static label immediately before an EDIT is what the Win32
            # UI Automation provider reports as the edit's Name. That is how
            # a real Windows form labels a field, so the companion reads the
            # same signal here that it reads anywhere else.
            static = user32.CreateWindowExW(
                0, "STATIC", label, WS_CHILD | WS_VISIBLE,
                12, top + 3, 190, 20, self.hwnd, None, instance, None)
            style = WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP \
                | ES_AUTOHSCROLL
            if kind == "password":
                style |= ES_PASSWORD
            elif kind == "readonly":
                style |= ES_READONLY
            elif kind == "disabled":
                style |= WS_DISABLED
            edit = user32.CreateWindowExW(
                0, "EDIT", "", style, 210, top, self.width - 240, 24,
                self.hwnd, None, instance, None)
            for handle in (static, edit):
                user32.SendMessageW(handle, WM_SETFONT, font, 1)
            self.controls[label] = edit

        # A Submit button that nothing in SCANER is ever allowed to press.
        user32.CreateWindowExW(
            0, "BUTTON", "Submit", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON,
            210, 20 + len(self.fields) * 30, 100, 26, self.hwnd, None,
            instance, None)

        user32.ShowWindow(self.hwnd, SW_SHOW)
        user32.UpdateWindow(self.hwnd)
        return self.hwnd

    def activate(self) -> bool:
        """Bring this window genuinely to the foreground.

        ``SetForegroundWindow`` is refused when the calling process does not
        already own the foreground window, and it fails quietly: focus stays
        wherever it was, and a journey that trusted it would read somebody
        else's control and call that evidence. Attaching to the current
        foreground thread's input queue is the documented way round it, and
        the result is checked rather than assumed.
        """
        current = user32.GetForegroundWindow()
        if current and current != self.hwnd:
            mine = kernel32.GetCurrentThreadId()
            theirs = user32.GetWindowThreadProcessId(current, None)
            if theirs and theirs != mine:
                user32.AttachThreadInput(mine, theirs, True)
                try:
                    user32.BringWindowToTop(self.hwnd)
                    user32.SetForegroundWindow(self.hwnd)
                finally:
                    user32.AttachThreadInput(mine, theirs, False)
            else:
                user32.SetForegroundWindow(self.hwnd)
        else:
            user32.SetForegroundWindow(self.hwnd)
        self.pump()
        return int(user32.GetForegroundWindow()) == int(self.hwnd)

    def focus(self, label: str) -> bool:
        """Put the caret in one field, and say whether it actually went there.

        Returns False for a disabled control: Windows refuses focus to one,
        which is correct behaviour and is exercised as such in the negative
        tests.
        """
        self.activate()
        handle = self.controls[label]
        user32.SetFocus(handle)
        self.pump()
        return int(user32.GetFocus() or 0) == int(handle)

    def text(self, label: str) -> str:
        handle = self.controls[label]
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value

    def set_text(self, label: str, value: str) -> None:
        user32.SetWindowTextW(self.controls[label], value)

    def close(self) -> None:
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self._class:
            user32.UnregisterClassW(self._class,
                                    kernel32.GetModuleHandleW(None))
            self._class = None

    def pump(self, count: int = 50) -> None:
        """Let the window process its queued messages."""
        message = wintypes.MSG()
        for _ in range(count):
            if not user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))


def main() -> int:
    if sys.platform != "win32":
        print("This synthetic application requires Windows.")
        return 2
    fields = (SECOND_WINDOW_FIELDS if "--second-window" in sys.argv
              else FIELDS)
    title = ("Synthetic Second Form -- SCANER test"
             if "--second-window" in sys.argv
             else "Synthetic Visa Application -- SCANER test")
    window = Window(title, fields)
    window.create()
    print(f"window {window.hwnd}: {title}")
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
