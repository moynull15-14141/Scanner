"""The global shortcut: opt-in, checked before it is claimed, reversible."""
import pytest

from companion import hotkey


def test_the_shortcut_is_off_until_it_is_asked_for(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANER_DATA_DIR", str(tmp_path))
    settings = hotkey.load_settings()
    assert settings["shortcut_enabled"] is False


def test_enabling_and_disabling_are_both_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANER_DATA_DIR", str(tmp_path))
    hotkey.save_settings(enabled=True, shortcut="ctrl+shift+space")
    assert hotkey.load_settings() == {"shortcut_enabled": True,
                                      "shortcut": "ctrl+shift+space"}
    hotkey.save_settings(enabled=False)
    assert hotkey.load_settings()["shortcut_enabled"] is False


@pytest.mark.parametrize("combination,code", [
    ("", "shortcut_empty"),
    ("space", "shortcut_needs_a_modifier"),
    ("ctrl+shift", "shortcut_no_key"),
    ("ctrl+shift+nope", "shortcut_unknown_key"),
    ("ctrl+a+b", "shortcut_two_keys"),
])
def test_an_unusable_combination_is_refused_with_a_reason(combination, code):
    with pytest.raises(hotkey.ShortcutError) as raised:
        hotkey.parse(combination)
    assert raised.value.code == code


def test_a_refused_combination_is_not_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANER_DATA_DIR", str(tmp_path))
    with pytest.raises(hotkey.ShortcutError):
        hotkey.save_settings(enabled=True, shortcut="space")
    assert hotkey.load_settings()["shortcut_enabled"] is False


def test_a_valid_combination_parses_to_its_modifiers_and_key():
    modifiers, key = hotkey.parse("ctrl+shift+space")
    assert modifiers & hotkey.MOD_CONTROL
    assert modifiers & hotkey.MOD_SHIFT
    assert modifiers & hotkey.MOD_NOREPEAT, \
        "auto-repeat would open the panel again while it is open"
    assert key == hotkey.KEYS["space"]


def test_the_default_is_one_of_the_offered_alternatives():
    assert hotkey.DEFAULT_SHORTCUT in hotkey.ALTERNATIVES
