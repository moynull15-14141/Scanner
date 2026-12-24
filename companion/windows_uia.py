"""Windows UI Automation integration (source-only on Linux).

Uses comtypes/UIAutomationCore when available on Windows. Explicit
user invocation only: no background collection, no keylogging, no
secure-desktop or password-control interaction.
"""
import sys


def focused_control():
    if sys.platform != "win32":
        raise RuntimeError("Windows UI Automation requires Windows")
    import comtypes.client  # noqa: F401  (Windows-only dependency)
    uia = comtypes.client.CreateObject(
        "{FF48DBA4-60EF-4201-AA87-54103EEF594E}",
        interface=comtypes.client.GetModule("UIAutomationCore.dll")
        .IUIAutomation)
    element = uia.GetFocusedElement()
    return {"name": element.CurrentName,
            "control_type": element.CurrentControlType,
            "is_password": bool(element.CurrentIsPassword)}


def set_value(element, value: str) -> None:
    """Set via ValuePattern; abort if destination changed (caller checks)."""
    if sys.platform != "win32":
        raise RuntimeError("Windows UI Automation requires Windows")
    pattern = element.GetCurrentPattern(10002)  # ValuePattern
    pattern.SetValue(value)
