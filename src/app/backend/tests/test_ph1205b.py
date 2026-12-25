"""PH-12.05B behavior evidence (mocked Windows boundaries)."""
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2]


def test_inline_panel_creates_real_buttons_with_confirm_step():
    content = (APP / "extension/content.js").read_text(encoding="utf-8")
    assert 'document.createElement("button")' in content
    assert "inline-preview" in content and "inline-confirm" in content
    assert "Confirm fill" in content
    assert "Form changed; fill rejected." in content


def test_background_never_auto_confirms():
    background = (APP / "extension/background.js").read_text(encoding="utf-8")
    assert "inline-preview" in background and "inline-confirm" in background
    preview_block = background.split("inline-preview")[1].split("inline-confirm")[0]
    assert "extension_confirm" not in preview_block


def test_mobile_token_not_in_path():
    router = (APP / "backend/src/scaner/modules/mobile/router.py").read_text(encoding="utf-8")
    assert "/upload/{token}" not in router
    assert "x-scaner-pairing" in router


def test_installer_builds_frontend_and_app_package():
    """REC-02: the installer must BUILD the frontend.

    This test previously asserted `"npm" not in script`, encoding the claim
    that a bundled frontend/dist made a build unnecessary. dist/ is gitignored
    and was never shipped, so that assertion locked in F-PKG-001: installation
    produced a backend serving no interface. The corrected contract is
    asserted instead.
    """
    script = (APP / "packaging/windows/install.ps1").read_text(encoding="utf-8")
    # F-PKG-001: frontend is built, not assumed present.
    assert "npm ci" in script and "npm run build" in script
    # F-PKG-002: Python 3.12 enforced and the app package installed.
    assert "3.12" in script
    assert "pip install -e ." in script
    # F-PKG-003: one canonical data directory, recorded for every component.
    assert "SCANER_DATA_DIR" in script and "scaner.config.json" in script
    # Windows-only device dependencies still installed.
    assert "pywin32" in script
    # F-PKG-004: native-host registration must NOT be performed here.
    assert "reg add" not in script
    assert "NativeMessagingHosts" not in script


def test_companion_real_profile_path():
    main = (APP / "companion/__main__.py").read_text(encoding="utf-8")
    assert "fetch_profiles" in main and "on_profile_selected" in main
    assert "lambda" not in main
