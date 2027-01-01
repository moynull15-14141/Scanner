"""Compatibility shim. The real UI Automation work lives in :mod:`uia`.

This module's original implementation had two defects that Quick Insert
could not be built on, and both are recorded against REC-06:

* ``focused_control()`` returned a plain dictionary (F-DESK-001). Every
  caller that treated the result as a control — reading ``is_password``,
  asking what patterns it supported, writing a value — silently got a
  dictionary's behaviour instead, which is why insertion crashed and why
  password protection never triggered (F-DESK-002).
* ``set_value()`` fetched the ValuePattern but never checked that the
  control supported it, never read the value back, and was in practice
  never reached from the panel (F-DESK-003).

Nothing is deleted here, so code and documents that import these names keep
working, but each name now forwards to :mod:`uia`, which returns real
``Control`` objects, fails closed on ``is_password`` and proves insertion by
read-back.
"""
from __future__ import annotations

from . import uia
from .uia import UiaUnavailable  # noqa: F401  (re-exported for callers)


def focused_control():
    """The focused control as a :class:`uia.Control`, not a dictionary.

    The old dictionary form is available as ``focused_control().identity()``
    if a caller genuinely wants inert data.
    """
    return uia.focused_control()


def set_value(element, value: str) -> str:
    """Write ``value`` through a supported pattern and return what stuck.

    Raises if the control supports no insertion pattern rather than
    reporting success for a write that did not happen. The return value is
    read back from the control, so an empty string means the control did
    not accept it.
    """
    element.set_value(value)
    return element.read_value()


def available() -> bool:
    return uia.available()
