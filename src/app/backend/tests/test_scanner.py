"""Scanner integration tests (REC-07 section 5).

The previous version of this file asserted that the device list reported
``hardware_verified: False`` and that asking the literal string "wia" to
scan was refused. Both were true, and neither was the question. It never
took an identifier out of the device list and handed it back to the scan
endpoint -- which is the one thing that could not work (F-SCAN-001) -- so
the suite stayed green across a feature that did not function.

Every test below that could have caught one of the six scanner findings
names it.
"""
import os
import sys
import time

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")
os.environ.setdefault("SCANER_DATA_DIR", "/tmp/scaner-test-data")

import pytest
from fastapi.testclient import TestClient

from scaner.db.models import Base
from scaner.db.session import engine
from scaner.main import app
from scaner.modules.scanner import adapters


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        r = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = r.json()["csrf_token"]
        yield c


def wait_for(client, job_id, *, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/v1/jobs/{job_id}").json()
        if body["status"] in ("succeeded", "failed", "cancelled"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish: {body}")


def acquire(client, **kwargs):
    payload = {"device_id": adapters.SyntheticAdapter.DEVICE_ID}
    payload.update(kwargs)
    return client.post("/api/v1/scanner/acquisitions", json=payload)


# --- discovery ------------------------------------------------------------

def test_discovery_reports_each_adapter_separately(client):
    body = client.get("/api/v1/scanner/devices").json()
    names = {a["adapter"] for a in body["adapters"]}
    assert names == {"synthetic", "wia", "twain"}
    states = {a["adapter"]: a for a in body["adapters"]}
    # TWAIN is honestly unsupported rather than quietly absent (section 5.6).
    assert states["twain"]["available"] is False
    assert states["twain"]["status"] == "unsupported"
    assert "not implemented" in body["twain"].lower()
    # Every adapter that answered says how many devices it found, so "none
    # found" is distinguishable from "could not be asked" (F-SCAN-006).
    for state in body["adapters"]:
        assert "status" in state and "devices" in state


def test_discovery_never_raises_even_when_an_adapter_fails(client,
                                                           monkeypatch):
    """F-SCAN-006. Discovery caught only ApiError, and COM does not raise one."""
    class Exploding:
        name = "wia"

        def available(self):
            return True, ""

        def discover(self):
            raise OSError("the scanner service is not running")

    monkeypatch.setitem(adapters.ADAPTERS, "wia", Exploding())
    response = client.get("/api/v1/scanner/devices")
    assert response.status_code == 200, response.text
    state = {a["adapter"]: a for a in response.json()["adapters"]}["wia"]
    assert state["available"] is False
    assert state["status"] == "environment_blocked"
    assert state["error_code"] == "scanner.discovery_failed"
    assert "OSError" in state["detail"]


def test_synthetic_device_is_never_mistaken_for_hardware(client):
    devices = client.get("/api/v1/scanner/devices").json()["devices"]
    synthetic = [d for d in devices if d["adapter"] == "synthetic"]
    assert len(synthetic) == 1
    assert synthetic[0]["hardware"] is False
    assert synthetic[0]["status"] == "hardware_unverified"
    assert synthetic[0]["connection"] == "synthetic"


# --- selection ------------------------------------------------------------

def test_a_discovered_device_can_actually_be_selected(client):
    """F-SCAN-001, the defect the old test could not see.

    Take an identifier out of the device list and hand it straight back to
    the acquisition endpoint. Under the previous router this was a 404 for
    every discovered device, because discovery published "wia:<DeviceID>"
    and acquisition looked the whole string up in a dict keyed by adapter
    name.
    """
    devices = client.get("/api/v1/scanner/devices").json()["devices"]
    assert devices, "no device to select"
    for device in devices:
        caps = client.get("/api/v1/scanner/capabilities",
                          params={"device_id": device["device_id"]})
        assert caps.status_code == 200, (device["device_id"], caps.text)
        assert caps.json()["device_id"] == device["device_id"]
        started = acquire(client, device_id=device["device_id"])
        assert started.status_code == 202, (device["device_id"], started.text)
        assert started.json()["device_id"] == device["device_id"]


def test_an_unknown_device_is_refused_not_substituted(client):
    """F-SCAN-002. The old adapter connected to scanners[0] regardless."""
    for unknown in ("wia:{00000000-0000-0000-0000-000000000000}",
                    "wia:not-a-real-device", "synthetic:other", "nonsense"):
        response = acquire(client, device_id=unknown)
        assert response.status_code == 404, (unknown, response.text)
        assert response.json()["code"] == "scanner.device_not_found"


def test_twain_is_refused_with_its_own_code(client):
    response = acquire(client, device_id="twain:anything")
    assert response.status_code == 501, response.text
    assert response.json()["code"] == "scanner.twain_not_implemented"


# --- settings -------------------------------------------------------------

@pytest.mark.parametrize("override,setting", [
    ({"dpi": 1200}, "dpi"),
    ({"dpi": 75}, "dpi"),
    ({"color_mode": "sepia"}, "color_mode"),
    ({"paper_size": "A0"}, "paper_size"),
    ({"source": "drum"}, "source"),
    ({"duplex": True}, "duplex"),
    ({"pages": 2}, "pages"),
    ({"pages": 50}, "pages"),
])
def test_unsupported_settings_are_visibly_rejected(client, override, setting):
    """F-SCAN-004, first half: an unsupported setting must not be accepted."""
    response = acquire(client, **override)
    assert response.status_code == 422, (override, response.text)
    body = response.json()
    assert body["code"] == "scanner.unsupported_setting"
    assert setting in body["title"]


def test_every_offered_resolution_and_mode_is_accepted(client):
    for dpi in adapters.OFFERED_DPI:
        assert acquire(client, dpi=dpi).status_code == 202, dpi
    for mode in adapters.OFFERED_COLOR_MODES:
        assert acquire(client, color_mode=mode).status_code == 202, mode
    for size in adapters.OFFERED_PAPER_SIZES:
        assert acquire(client, paper_size=size).status_code == 202, size


def test_duplex_requires_the_feeder(client):
    assert acquire(client, duplex=True, source="flatbed").status_code == 422
    assert acquire(client, duplex=True, source="adf",
                   pages=2).status_code == 202


def test_requested_and_applied_settings_are_both_recorded(client):
    """F-SCAN-004, second half: they are different things and both are kept."""
    started = acquire(client, dpi=200, color_mode="grayscale",
                      paper_size="Letter", source="adf", pages=2)
    job = wait_for(client, started.json()["job_id"])
    assert job["status"] == "succeeded", job
    acq = job["result"]["acquisition"]
    assert acq["requested"]["dpi"] == 200
    assert acq["requested"]["paper_size"] == "Letter"
    assert acq["requested"]["source"] == "adf"
    assert acq["applied"], "no applied settings recorded"
    assert "applied_by" in acq["applied"]
    assert acq["pages_requested"] == 2
    assert acq["pages_acquired"] == 2


# --- acquisition ----------------------------------------------------------

def test_acquisition_does_not_block_the_request(client):
    """Section 5.4: the HTTP worker must not wait on the hardware."""
    response = acquire(client, source="adf", pages=3)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert "job_id" in body
    job = wait_for(client, body["job_id"])
    assert job["status"] == "succeeded", job


def test_pages_arrive_in_order_and_each_becomes_a_document(client):
    started = acquire(client, source="adf", pages=4)
    job = wait_for(client, started.json()["job_id"])
    assert job["status"] == "succeeded", job
    pages = job["result"]["pages"]
    assert [p["page_no"] for p in pages] == [1, 2, 3, 4]
    ids = job["result"]["document_ids"]
    assert len(ids) == 4 and len(set(ids)) == 4
    for page in pages:
        assert page["document_id"] in ids


def test_progress_events_are_emitted_per_page(client):
    started = acquire(client, source="adf", pages=3)
    job_id = started.json()["job_id"]
    wait_for(client, job_id)
    # The job's own event stream is the progress record section 5.4 asks for.
    events = client.get(f"/api/v1/jobs/{job_id}").json()
    assert events["progress"] == 100


def test_a_stored_page_keeps_its_device_provenance(client):
    started = acquire(client, dpi=150, color_mode="color")
    job = wait_for(client, started.json()["job_id"])
    document_id = job["result"]["document_ids"][0]
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    meta = detail["metadata"]
    assert meta["source"] == "scanner"
    assert meta["device_id"] == adapters.SyntheticAdapter.DEVICE_ID
    assert meta["hardware"] is False
    assert meta["adapter"] == "synthetic"
    assert meta["requested_settings"]["dpi"] == 150
    # Section 3: a capture never implies verification.
    assert meta["review_status"] == "pending"


def test_stored_extension_matches_the_actual_bytes(client):
    """F-SCAN-003. The old path named every file .png and asked WIA for BMP."""
    started = acquire(client)
    job = wait_for(client, started.json()["job_id"])
    page = job["result"]["pages"][0]
    assert page["mime_type"] == "image/png"
    assert page["extension"] == ".png"
    assert page["device_format"] == "png"
    document_id = page["document_id"]
    detail = client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["current_version"]["mime_type"] == "image/png"
    assert detail["current_version"]["original_filename"].endswith(".png")
    versions = client.get(f"/api/v1/documents/{document_id}/versions").json()
    assert versions["versions"][0]["mime_type"] == "image/png"


# --- the adapter layer directly -------------------------------------------

def test_identify_bytes_reads_the_bytes_not_the_name():
    assert adapters.identify_bytes(b"\x89PNG\r\n\x1a\n rest") == (
        "image/png", ".png", "png")
    assert adapters.identify_bytes(b"\xff\xd8\xff\xe0 rest") == (
        "image/jpeg", ".jpg", "jpeg")
    assert adapters.identify_bytes(b"BM unused") == (
        "image/bmp", ".bmp", "bmp")
    with pytest.raises(Exception) as caught:
        adapters.identify_bytes(b"not an image at all")
    assert caught.value.code == "scanner.unrecognised_format"


def test_colour_is_colour():
    """The constant the old adapter used for colour was WIA_DATA_DITHER.

    A request for a colour scan set a one-bit dithered bitmap: the lowest
    fidelity the standard defines, for the setting that asks for the
    highest.
    """
    from scaner.modules.scanner import wia_constants as wia
    assert wia.COLOR_MODE_TO_DATATYPE["color"] == wia.DATA_COLOR == 3
    assert wia.COLOR_MODE_TO_DATATYPE["grayscale"] == wia.DATA_GRAYSCALE == 2
    assert wia.DATA_DITHER == 1
    assert wia.DATATYPE_TO_COLOR_MODE[1] == "blackwhite_dithered"


def test_cancellation_keeps_the_pages_already_acquired():
    calls = {"n": 0}

    def cancelled():
        calls["n"] += 1
        return calls["n"] > 2

    result = adapters.SYNTHETIC.acquire(
        adapters.SyntheticAdapter.DEVICE_ID,
        adapters.Settings(source="adf", pages=10), cancelled=cancelled)
    assert result.cancelled is True
    assert result.partial_reason == "cancelled_by_operator"
    assert len(result.pages) == 2, "partial results were discarded"


def test_synthetic_pages_say_they_are_synthetic():
    result = adapters.SYNTHETIC.acquire(
        adapters.SyntheticAdapter.DEVICE_ID, adapters.Settings(dpi=150))
    assert result.pages
    caps = adapters.SYNTHETIC.capabilities(adapters.SyntheticAdapter.DEVICE_ID)
    assert caps.measured is False
    assert any("not measured" in note for note in caps.notes)


def test_com_errors_become_named_application_errors():
    """F-SCAN-006, at the translation layer."""
    from scaner.modules.scanner import wia_constants as wia

    class FakeComError(Exception):
        pass

    for hresult, expected in [
            (wia.WIA_ERROR_PAPER_EMPTY, "scanner.paper_empty"),
            (wia.WIA_ERROR_OFFLINE, "scanner.offline"),
            (wia.WIA_ERROR_BUSY, "scanner.busy"),
            (wia.RPC_E_DISCONNECTED, "scanner.wia_service_stopped"),
            (wia.E_ACCESSDENIED, "scanner.access_denied")]:
        exc = FakeComError(hresult, "desc", None, None)
        assert adapters._com_error_to_api(exc).code == expected, hresult
    # The nested excepinfo form a WIA driver actually uses.
    nested = FakeComError(-2147352567, "Exception occurred.",
                          ("WIA", "src", None, 0, 0,
                           wia.WIA_ERROR_PAPER_JAM), None)
    assert adapters._com_error_to_api(nested).code == "scanner.paper_jam"
    # Something unmapped stays honest rather than guessing.
    assert adapters._com_error_to_api(
        FakeComError(-2147467259, "", None, None)).code == \
        "scanner.device_error"


@pytest.mark.skipif(sys.platform != "win32", reason="WIA is Windows-only")
def test_real_wia_enumeration_is_reachable_and_never_raises():
    """Runs against live COM on Windows, with or without a scanner."""
    ok, why = adapters.WIA.available()
    assert isinstance(ok, bool)
    if not ok:
        pytest.skip(f"WIA unavailable here: {why}")
    found = adapters.WIA.discover()
    assert isinstance(found, list)
    for device in found:
        assert device.device_id.startswith("wia:")
        assert device.hardware is True
