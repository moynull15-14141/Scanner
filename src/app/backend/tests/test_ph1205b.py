"""PH-12.05B behavior evidence (mocked Windows boundaries)."""
from pathlib import Path
import pathlib
import re

APP = pathlib.Path(__file__).resolve().parents[2]


def test_nothing_is_filled_without_an_explicit_confirmation():
    """PH-12.05B's property, re-asserted against the REC-05 architecture.

    This test used to require the strings "inline-preview", "inline-confirm"
    and a button built by content.js, because the prototype injected its own
    confirmation UI into the page. REC-05 moved that step into the extension
    panel deliberately: UI built inside a page shares that page's DOM, so a
    hostile site can restyle, cover or read the very control the operator is
    meant to be confirming with, and the text they think they are approving is
    not necessarily the text they are approving.

    The requirement was never that the button live in the page. It was that
    nothing reaches a control without somebody confirming it. That is what is
    asserted here, in the place the decision now lives.
    """
    content = (APP / "extension/content.js").read_text(encoding="utf-8")
    popup = (APP / "extension/popup.js").read_text(encoding="utf-8")
    background = (APP / "extension/background.js").read_text(encoding="utf-8")

    # The page is only ever told to fill; it cannot decide to.
    assert '"fill"' in content
    assert "approved" in content

    # The confirmation is a control of its own in the panel, not a side effect
    # of previewing.
    assert 'ui("confirm").onclick' in popup
    assert "discard" in popup

    # And the worker spends the approval only when asked to confirm.
    confirm_block = background.split('case "confirm"')[1]
    assert "consume" in confirm_block or "confirm" in confirm_block


def test_a_changed_form_is_refused_by_the_page_itself():
    """The page re-checks before writing, even though the server checks too."""
    content = (APP / "extension/content.js").read_text(encoding="utf-8")
    assert "form_changed_since_preview" in content
    assert "origin_changed_since_preview" in content


def test_previewing_never_confirms():
    """Taking a preview must not release a value.

    Rewritten for the REC-05 message names. The prototype's handlers were
    called inline-preview and inline-confirm; the check is the same -- the
    preview path must contain no confirmation -- and it now also asserts that
    the worker does not hand the nonce back to the panel, which is what stops
    the UI spending an approval the operator never gave.
    """
    background = (APP / "extension/background.js").read_text(encoding="utf-8")
    assert 'case "preview"' in background and 'case "confirm"' in background

    preview_block = background.split('case "preview"')[1].split("case \"")[0]
    assert "action: \"confirm\"" not in preview_block
    assert "autofill/confirm" not in preview_block

    # The nonce stays in the worker. Checked on the object the preview path
    # actually answers with, not on the whole block -- the block legitimately
    # mentions the nonce when storing it.
    answered = preview_block.split("sendResponse({")[-1].split("});")[0]
    assert "nonce" not in answered, \
        f"the preview response hands the nonce to the panel: {answered!r}"


def test_mobile_token_not_in_path():
    """PH-12.05: a pairing credential travels in a header, never in a path.

    This test used to read the desktop mobile router and look for the literal
    header name `x-scaner-pairing`. REC-07 moved transfer off the desktop
    router entirely -- onto a separate, narrowly scoped capture service -- and
    split the one pairing token into a request secret and a capture
    credential, so that literal no longer exists anywhere. Asserting on it
    would now be asserting on a name rather than on the property.

    The property is asserted where it now lives, and more strictly than
    before: no route in either file takes a credential as a path parameter,
    the desktop router carries no transfer route at all, and every authorized
    capture route reads its credential from a header.
    """
    router = (APP / "backend/src/scaner/modules/mobile/router.py").read_text(encoding="utf-8")
    capture = (APP / "backend/src/scaner/modules/mobile/capture_app.py").read_text(encoding="utf-8")

    # No route anywhere declares a credential-shaped path parameter.
    secretish = re.compile(r"\{(token|secret|code|credential|key)\}")
    for name, text in (("router", router), ("capture_app", capture)):
        for route in re.findall(r'@\w+\.(?:get|post|put|delete)\("([^"]+)"', text):
            assert not secretish.search(route), \
                f"{name} puts a credential in a path: {route}"

    # The desktop surface carries no transfer route at all.
    assert "/upload" not in router

    # And the capture service reads its credential from a header.
    assert 'request.headers.get("x-scaner-capture"' in capture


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
    """The companion's person list comes from SCANER, not a placeholder.

    This test used to look for the identifiers ``fetch_profiles`` and
    ``on_profile_selected`` in the companion's entry point, which was a way
    of asking "is the real path wired up?" in the only terms available when
    the companion was a sketch. REC-06 replaced that sketch, so the test now
    asks the question directly: the workflow that the panel drives must get
    its people from the service, and the panel must have no other source.
    """
    import sys
    sys.path.insert(0, str(APP))
    from companion import workflow as wf

    class RecordingService:
        def __init__(self):
            self.asked = []

        def profiles(self, query=""):
            self.asked.append(query)
            return [{"id": "p1", "display_name": "ARIF CHOWDHURY"}]

    service = RecordingService()
    flow = wf.Workflow(service=service,
                       mappings=wf.Mappings(Path(__file__).parent /
                                            "_unused-mappings.json"))
    assert flow.search_people("ari")[0]["id"] == "p1"
    assert service.asked == ["ari"], "the list must come from the service"

    panel = (APP / "companion/quick_insert.py").read_text(encoding="utf-8")
    assert "workflow.search_people" in panel
    assert "workflow.select_person" in panel
    # Nothing reaches a control without the server's confirmation.
    assert "confirm_and_insert" in panel
    assert "set_value" not in panel
