"""A BMP-only scanner is refused before the paper moves.

REC-08 section 16. REC-07 documented the limitation honestly and left it:
a device publishing only BMP acquired every page and then failed at storage
with ``document.unsupported_type``. The pages were real, they had physically
fed through an ADF, and they were lost.

The brief allows a safe conversion that preserves the original acquisition
bytes, or a refusal before acquisition. This tests the refusal, and it tests
the thing that makes it worth having: that ``Transfer`` is never called.
"""
from __future__ import annotations

import pytest

from scaner.core.errors import ApiError
from scaner.modules.scanner import wia_constants as wia
from scaner.modules.scanner.adapters import (
    WiaAdapter, require_storable_transfer_format)


class _Prop:
    def __init__(self, value):
        self.Value = value
        self.IsRange = False
        self.SubTypeValues = None


class _Item:
    """Just enough WIA item to reach the format decision."""

    def __init__(self, offered):
        self.offered = offered
        self.transfers = 0

    def Properties(self, key):                     # noqa: N802
        if key == wia.IPA_FORMAT:
            values = type("V", (), {
                "Count": len(self.offered),
                "Item": lambda _self, i, o=self.offered: o[i - 1]})()
            prop = _Prop(self.offered[0])
            prop.IsRange = False
            prop.SubTypeValues = values
            return prop
        return _Prop(None)

    def Transfer(self, fmt):                       # noqa: N802
        self.transfers += 1
        raise AssertionError(
            "Transfer was called: the paper moved before the format was "
            "checked, which is the defect this test exists for")


def test_bmp_only_device_is_refused_before_transfer():
    item = _Item([wia.FORMAT_BMP])
    adapter = WiaAdapter()
    chosen = adapter._choose_format(item)
    assert chosen.upper() == wia.FORMAT_BMP.upper()
    assert item.transfers == 0


def test_a_device_offering_png_is_not_refused():
    item = _Item([wia.FORMAT_BMP, wia.FORMAT_PNG])
    adapter = WiaAdapter()
    assert adapter._choose_format(item).upper() == wia.FORMAT_PNG.upper()


def test_the_refusal_names_a_code_and_says_nothing_was_lost():
    """The message matters as much as the code: an operator standing at a
    scanner needs to know whether to go looking in the feeder."""
    with pytest.raises(ApiError) as caught:
        require_storable_transfer_format(wia.FORMAT_BMP)
    error = caught.value
    assert error.status == 422
    assert error.code == "scanner.format_not_storable"
    assert "no page has been lost" in error.detail


def test_a_storable_format_passes_the_rule():
    for fmt in (wia.FORMAT_PNG, wia.FORMAT_JPEG, wia.FORMAT_TIFF):
        require_storable_transfer_format(fmt)
