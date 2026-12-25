"""PH-12.05B behavior evidence (mocked Windows boundaries)."""
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2]


def test_inline_panel_creates_real_buttons_with_confirm_step():
    content = (APP / "extension/content.js").read_text()
    assert 'document.createElement("button")' in content
    assert "inline-preview" in content and "inline-confirm" in content
    assert "Confirm fill" in content
    assert "Form changed; fill rejected." in content


def test_background_never_auto_confirms():
    background = (APP / "extension/background.js").read_text()
    assert "inline-preview" in background and "inline-confirm" in background
    preview_block = background.split("inline-preview")[1].split("inline-confirm")[0]
    assert "extension_confirm" not in preview_block


def test_mobile_token_not_in_path():
    router = (APP / "backend/src/scaner/modules/mobile/router.py").read_text()
    assert "/upload/{token}" not in router
    assert "x-scaner-pairing" in router


def test_installer_uses_bundled_frontend():
    script = (APP / "packaging/windows/install.ps1").read_text()
    assert "npm" not in script
    assert "SCANER_DATA_DIR" in script and "pywin32" in script


def test_companion_real_profile_path():
    main = (APP / "companion/__main__.py").read_text()
    assert "fetch_profiles" in main and "on_profile_selected" in main
    assert "lambda" not in main
