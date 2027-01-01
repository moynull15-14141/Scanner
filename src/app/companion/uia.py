"""Real Windows UI Automation, wrapped in something the rest can test.

F-DESK-003 was that the previous insertion path never ran: ``set_value`` took
an element nobody passed it, and the code that claimed to fill wrote to a
Python attribute on a dictionary. F-DESK-001 was the crash that followed --
``focused_control()`` returned a dict and the adapter expected an object with
attributes. F-DESK-002 was the password guard reading ``is_password`` off that
dict with ``getattr``, which on a dict is always False.

So this module does three things and is explicit about each:

* It talks to UIAutomationCore through comtypes, on Windows, for real.
* It presents each element as a :class:`Control` with the identity and
  capability information the insertion path needs -- including which patterns
  the control actually supports, because "supported" is the difference between
  an insertion and a lie about one.
* It refuses, clearly, when it cannot do any of that. An unreachable element,
  a secure desktop, an elevated target process: each returns a named refusal,
  never a success.

Nothing here decides whether a value may be inserted. That is the field policy
and the shared readiness service, both server-side.
"""
from __future__ import annotations

import ctypes
import sys

#: UI Automation pattern ids, from UIAutomationClient.h.
UIA_VALUE_PATTERN = 10002
UIA_LEGACY_PATTERN = 10018
UIA_TEXT_PATTERN = 10014

#: GetAncestor(hwnd, GA_ROOT): the top-level window a control belongs to.
GA_ROOT = 2

#: UIA control type ids (UIAutomationClient.h), so the type a control reports
#: does not depend on the language Windows is installed in.
CONTROL_TYPES = {
    50000: "Button", 50001: "Calendar", 50002: "CheckBox", 50003: "ComboBox",
    50004: "Edit", 50005: "Hyperlink", 50006: "Image", 50007: "ListItem",
    50008: "List", 50009: "Menu", 50010: "MenuBar", 50011: "MenuItem",
    50012: "ProgressBar", 50013: "RadioButton", 50014: "ScrollBar",
    50015: "Slider", 50016: "Spinner", 50017: "StatusBar", 50018: "Tab",
    50019: "TabItem", 50020: "Text", 50021: "ToolBar", 50022: "ToolTip",
    50023: "Tree", 50024: "TreeItem", 50025: "Custom", 50026: "Group",
    50027: "Thumb", 50028: "DataGrid", 50029: "DataItem", 50030: "Document",
    50031: "SplitButton", 50032: "Window", 50033: "Pane", 50034: "Header",
    50035: "HeaderItem", 50036: "Table", 50037: "TitleBar",
    50038: "Separator", 50039: "SemanticZoom", 50040: "AppBar",
}

#: Control types we will consider inserting into at all. Anything else is
#: reported unsupported rather than attempted.
INSERTABLE_CONTROL_TYPES = {
    "Edit", "Document", "ComboBox",
}
# "Text" was in this set and has been taken out. A UIA Text element is a
# label, not an input -- and a Windows STATIC label exposes the legacy
# pattern, so a legacy SetValue on one returns without error and erases the
# label. Observed on the synthetic form: the caption "Full name" was blanked.
# The read-back check would have reported it as not inserted, but the damage
# was already done, which is the difference between reporting a failure and
# not causing one.

#: Processes that own an interactive authentication surface. Never touched,
#: whatever the control looks like.
PROTECTED_PROCESSES = {
    "consent.exe", "logonui.exe", "lsass.exe", "winlogon.exe",
    "credentialuibroker.exe", "securityhealthsystray.exe",
}


class UiaUnavailable(RuntimeError):
    """UI Automation could not be reached at all."""


class Control:
    """One UIA element, with the facts the insertion path binds to."""

    def __init__(self, element, automation=None):
        self._element = element
        self._automation = automation

    # -- identity ---------------------------------------------------------
    @property
    def runtime_id(self) -> str:
        try:
            return "-".join(str(part) for part in
                            self._element.GetRuntimeId())
        except Exception:                                  # noqa: BLE001
            return ""

    @property
    def process_id(self) -> int:
        try:
            return int(self._element.CurrentProcessId)
        except Exception:                                  # noqa: BLE001
            return 0

    @property
    def window_handle(self) -> int:
        try:
            return int(self._element.CurrentNativeWindowHandle)
        except Exception:                                  # noqa: BLE001
            return 0

    @property
    def name(self) -> str:
        return self._text("CurrentName")

    @property
    def automation_id(self) -> str:
        return self._text("CurrentAutomationId")

    @property
    def class_name(self) -> str:
        return self._text("CurrentClassName")

    @property
    def help_text(self) -> str:
        return self._text("CurrentHelpText")

    @property
    def control_type(self) -> str:
        """The canonical UIA control type name, from its id.

        Not ``CurrentLocalizedControlType``, which is what this used to read.
        That property is a string for a person to read: it is lower-cased
        ("edit", not "Edit") and it is translated, so on a Windows installed
        in another language it would not match anything in
        ``INSERTABLE_CONTROL_TYPES`` and every control on the machine would
        have been reported as an unsupported type. The numeric id is the same
        in every locale.
        """
        try:
            type_id = int(self._element.CurrentControlType)
        except Exception:                                  # noqa: BLE001
            return "Unknown"
        return CONTROL_TYPES.get(type_id, "Unknown")

    @property
    def localized_control_type(self) -> str:
        """What Windows calls this control, for showing to the operator."""
        return self._text("CurrentLocalizedControlType")

    # -- state ------------------------------------------------------------
    @property
    def is_password(self) -> bool:
        """Read from the element, not from a dictionary that never had it.

        Fails closed: if the property cannot be read, the control is treated
        as a password control. An unknown security classification is not an
        invitation to type into it.
        """
        try:
            return bool(self._element.CurrentIsPassword)
        except Exception:                                  # noqa: BLE001
            return True

    @property
    def enabled(self) -> bool:
        try:
            return bool(self._element.CurrentIsEnabled)
        except Exception:                                  # noqa: BLE001
            return False

    @property
    def offscreen(self) -> bool:
        try:
            return bool(self._element.CurrentIsOffscreen)
        except Exception:                                  # noqa: BLE001
            return True

    @property
    def read_only(self) -> bool:
        pattern = self._pattern(UIA_VALUE_PATTERN)
        if pattern is None:
            return True
        try:
            return bool(pattern.CurrentIsReadOnly)
        except Exception:                                  # noqa: BLE001
            return True

    @property
    def process_name(self) -> str:
        return process_name(self.process_id)

    # -- capability -------------------------------------------------------
    def supports(self, pattern: str) -> bool:
        """Whether the control really offers the pattern we would write with.

        Queried, not inferred from the control type. A control can call itself
        an Edit and offer no ValuePattern, and that is precisely the case the
        previous implementation reported as a successful insertion.
        """
        if pattern == "value":
            return self._pattern(UIA_VALUE_PATTERN) is not None
        if pattern == "legacy":
            return self._pattern(UIA_LEGACY_PATTERN) is not None
        if pattern == "text":
            return self._pattern(UIA_TEXT_PATTERN) is not None
        return False

    def patterns(self) -> list[str]:
        return [name for name in ("value", "legacy", "text")
                if self.supports(name)]

    # -- value ------------------------------------------------------------
    def read_value(self) -> str:
        pattern = self._pattern(UIA_VALUE_PATTERN)
        if pattern is not None:
            try:
                return str(pattern.CurrentValue or "")
            except Exception:                              # noqa: BLE001
                pass
        legacy = self._pattern(UIA_LEGACY_PATTERN)
        if legacy is not None:
            try:
                return str(legacy.CurrentValue or "")
            except Exception:                              # noqa: BLE001
                pass
        return ""

    def set_value(self, value: str) -> None:
        """Write through ValuePattern, falling back to LegacyIAccessible.

        Raises on every failure. A silent failure here becomes a report that
        says "inserted" about a control that is still empty, which is the
        single worst outcome this component can produce.
        """
        pattern = self._pattern(UIA_VALUE_PATTERN)
        if pattern is not None:
            if bool(getattr(pattern, "CurrentIsReadOnly", True)):
                raise RuntimeError("control_read_only")
            pattern.SetValue(value)
            return
        legacy = self._pattern(UIA_LEGACY_PATTERN)
        if legacy is not None:
            # The legacy path gets the same read-only check as the value
            # path. It did not have one, and a legacy SetValue on a label
            # erased the label instead of refusing.
            if bool(getattr(legacy, "CurrentIsReadOnly", True)):
                raise RuntimeError("control_read_only")
            legacy.SetValue(value)
            return
        raise RuntimeError("no_supported_insertion_pattern")

    def identity(self) -> dict:
        from .adapter import control_identity
        return control_identity(self)

    # -- internals --------------------------------------------------------
    def _text(self, attribute: str) -> str:
        try:
            return str(getattr(self._element, attribute) or "")
        except Exception:                                  # noqa: BLE001
            return ""

    def _pattern(self, pattern_id: int):
        """The pattern as its own interface, not as a bare IUnknown.

        ``GetCurrentPattern`` returns ``IUnknown``. Returning that directly
        looked like it worked -- the object is not None, so ``supports()``
        said yes -- but every typed property on it raised AttributeError,
        which ``read_only`` caught and turned into "read only", which made
        ``set_value`` refuse every real control in the world. The synthetic
        controls in the tests have real attributes, so nothing noticed until
        a native Win32 edit box was put in front of it. Hence the
        QueryInterface here, and hence a runtime test against a real control.
        """
        interface = PATTERN_INTERFACES.get(pattern_id)
        try:
            pattern = self._element.GetCurrentPattern(pattern_id)
        except Exception:                                  # noqa: BLE001
            return None
        if not pattern:
            return None
        if interface is None:
            return pattern
        try:
            return pattern.QueryInterface(_interface(interface))
        except Exception:                                  # noqa: BLE001
            # A pattern whose own interface cannot be obtained is not a
            # usable pattern. Saying None means "unsupported", which is the
            # honest answer and makes the caller refuse.
            return None


#: Pattern id -> the name of the interface that pattern's properties live on.
PATTERN_INTERFACES = {
    UIA_VALUE_PATTERN: "IUIAutomationValuePattern",
    UIA_LEGACY_PATTERN: "IUIAutomationLegacyIAccessiblePattern",
    UIA_TEXT_PATTERN: "IUIAutomationTextPattern",
}


def available() -> bool:
    return sys.platform == "win32"


def _interface(name: str):
    """One named interface from the UIAutomationCore type library."""
    import comtypes.client
    module = comtypes.client.GetModule("UIAutomationCore.dll")
    return getattr(module, name)


def automation():
    """The IUIAutomation root, or a refusal naming why there is none."""
    if not available():
        raise UiaUnavailable("windows_only")
    try:
        import comtypes.client
    except ImportError as exc:                             # pragma: no cover
        raise UiaUnavailable("comtypes_not_installed") from exc
    try:
        module = comtypes.client.GetModule("UIAutomationCore.dll")
        return comtypes.client.CreateObject(
            "{FF48DBA4-60EF-4201-AA87-54103EEF594E}",
            interface=module.IUIAutomation)
    except Exception as exc:                               # noqa: BLE001
        raise UiaUnavailable(f"uia_unavailable:{type(exc).__name__}") from exc


def process_name(process_id: int) -> str:
    """Image name for a process id, or "" when it cannot be read.

    Used to refuse authentication surfaces by owner as well as by control
    type. Failure to read is not treated as safe by the caller.
    """
    if not available() or not process_id:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False,
                                  int(process_id))
    if not handle:
        return ""
    try:
        size = ctypes.c_uint32(260)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer,
                                               ctypes.byref(size)):
            return buffer.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def process_is_accessible(process_id: int) -> bool:
    """Whether this process can even be opened for a query.

    An elevated target refuses, and UI Automation writes into it will fail.
    Reported rather than worked around: section 7 forbids bypassing integrity
    levels or asking for privileges the companion does not need.
    """
    if not available() or not process_id:
        return False
    return bool(process_name(process_id))


def focused_control(uia=None) -> Control:
    """The control with keyboard focus, as a :class:`Control`.

    Raises :class:`UiaUnavailable` rather than returning a dict. The previous
    implementation returned ``{"name": ..., "is_password": ...}`` and every
    caller treated it as an object, which is F-DESK-001.
    """
    root = uia or automation()
    try:
        element = root.GetFocusedElement()
    except Exception as exc:                               # noqa: BLE001
        raise UiaUnavailable(
            f"no_focused_element:{type(exc).__name__}") from exc
    if element is None:
        raise UiaUnavailable("no_focused_element")
    return Control(element, root)


def element_from_handle(window_handle: int, uia=None) -> Control | None:
    root = uia or automation()
    try:
        element = root.ElementFromHandle(int(window_handle))
    except Exception:                                      # noqa: BLE001
        return None
    return Control(element, root) if element else None


#: TreeScope_Descendants, from UIAutomationClient.h.
TREE_SCOPE_DESCENDANTS = 0x4


def descendants(control, uia=None, limit: int = 400) -> list[Control]:
    """Every control inside one window, for the explicit bulk fill.

    Section 5 allows "Fill All Matched Fields within an explicitly selected
    supported form". On Windows the form is a window the operator names, so
    this walks that window and nothing else -- never the desktop, never
    another application.

    Bounded. A malformed or enormous tree is reported short rather than
    hanging the panel; the operator can still fill field by field.
    """
    root = uia or control._automation or automation()
    try:
        condition = root.CreateTrueCondition()
        found = control._element.FindAll(TREE_SCOPE_DESCENDANTS, condition)
    except Exception:                                      # noqa: BLE001
        return []
    out = []
    try:
        count = int(found.Length)
    except Exception:                                      # noqa: BLE001
        return []
    for index in range(min(count, limit)):
        try:
            element = found.GetElement(index)
        except Exception:                                  # noqa: BLE001
            continue
        if element is not None:
            out.append(Control(element, root))
    return out


def top_level_window(control, uia=None) -> Control | None:
    """The window a control belongs to, by handle.

    The handle is read from the control itself when it has one, otherwise
    from the foreground window -- which is the window the operator was
    looking at when they pressed the shortcut.
    """
    handle = int(getattr(control, "window_handle", 0) or 0) \
        or foreground_window()
    if not handle:
        return None
    # A child control carries its own window handle, which is not the window
    # the operator chose. GA_ROOT walks up to the top-level window; without
    # it, "fill every field in this window" found one control and stopped.
    root = int(ctypes.windll.user32.GetAncestor(handle, GA_ROOT) or 0)
    return element_from_handle(root or handle, uia)


def foreground_window() -> int:
    if not available():
        return 0
    return int(ctypes.windll.user32.GetForegroundWindow())


def on_secure_desktop() -> bool:
    """Whether the input desktop is one we must not automate.

    The secure desktop -- UAC prompts, the logon screen, Ctrl+Alt+Del --
    cannot be read by an ordinary process, and must not be, so the companion
    checks before it looks rather than interpreting the resulting silence.

    Fails closed: if the desktop name cannot be read, the answer is yes.
    """
    if not available():
        return False
    user32 = ctypes.windll.user32
    desktop = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not desktop:
        return True
    try:
        needed = ctypes.c_uint32()
        buffer = ctypes.create_unicode_buffer(256)
        ok = user32.GetUserObjectInformationW(
            desktop, 2, buffer, ctypes.sizeof(buffer), ctypes.byref(needed))
        if not ok:
            return True
        return buffer.value.lower() not in ("default", "")
    finally:
        user32.CloseDesktop(desktop)
