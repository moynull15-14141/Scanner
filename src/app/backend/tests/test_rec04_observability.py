"""REC-04 section 7: C37 processing metrics and C40 dependency inventory.

Both capabilities stood at 0.50 (P0, weight 5) with the same shape of gap:
the underlying facts existed somewhere in the system, but there was no way
for an operator to ask the questions that matter.

* C37 had job and audit listings, which answer "what happened" but not "how
  often does this fail", "how long does it take" or "what is failing now".
* C40 had an engine abstraction, but nothing that could answer "what code is
  processing a passport on this machine, and under what licence".

These tests check the answers are measured, workspace-scoped, and honest
about what they do not know -- which is the part a metrics endpoint most
easily gets wrong.
"""
import datetime as dt
import json
import os
import uuid

os.environ.setdefault("SCANER_ALLOW_PLAINTEXT_SYNTHETIC", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from scaner.db.models import Base, Job, JobEvent  # noqa: E402
from scaner.db.session import SessionLocal, engine  # noqa: E402
from scaner.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        if c.get("/api/v1/auth/setup-status").json()["needs_setup"]:
            c.post("/api/v1/auth/setup", json={
                "username": "admin", "display_name": "Synthetic Admin",
                "password": "synthetic-test-password",
                "workspace_name": "Professional Workspace"})
        login = c.post("/api/v1/auth/login", json={
            "username": "admin", "password": "synthetic-test-password"})
        c.headers["x-csrf-token"] = login.json()["csrf_token"]
        yield c


def _workspace_id(client) -> str:
    return client.get("/api/v1/auth/me").json()["workspace_id"]


def _scratch_workspace(label: str = "metrics") -> str:
    """A real workspace row: jobs carry a foreign key to one."""
    from scaner.db.models import Workspace

    workspace_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Workspace(id=workspace_id,
                         name=f"REC-04 {label} scratch",
                         kind="professional"))
        db.commit()
    return workspace_id


def _make_job(workspace_id, *, job_type, status, attempts=1,
              started_ago_s=120, duration_s=10.0, error_code=None,
              retryable=None):
    """Insert a settled job with the events a duration is measured from."""
    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    started = now - dt.timedelta(seconds=started_ago_s)
    ended = started + dt.timedelta(seconds=duration_s)
    job_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(Job(id=job_id, workspace_id=workspace_id, type=job_type,
                   status=status, attempts=attempts, progress=100,
                   error_code=error_code, created_at=started))
        db.add(JobEvent(job_id=job_id, event="started",
                        detail_json="{}", created_at=started))
        detail = {}
        if retryable is not None:
            detail["retryable"] = retryable
        if error_code:
            detail["error_code"] = error_code
        db.add(JobEvent(job_id=job_id, event=status,
                        detail_json=json.dumps(detail), created_at=ended))
        db.commit()
    return job_id


# ---------------------------------------------------------------------------
# C37 — processing metrics
# ---------------------------------------------------------------------------

def test_an_unsupported_window_is_refused_not_silently_substituted(client):
    """Returning 30 days labelled as 90 is worse than refusing."""
    response = client.get("/api/v1/system/metrics", params={"window": "90d"})
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "metrics.unsupported_window"


@pytest.mark.parametrize("window", ["24h", "7d", "30d"])
def test_every_supported_window_answers(client, window):
    response = client.get("/api/v1/system/metrics", params={"window": window})
    assert response.status_code == 200, response.text
    assert response.json()["window"] == window


def test_no_jobs_reports_no_jobs_rather_than_a_zero_failure_rate(client):
    """0% over no work reads as reassurance and is not.

    This runs against a fresh scratch workspace so the window really is
    empty, which the shared admin workspace cannot guarantee.
    """
    from scaner.modules.system.metrics import processing_metrics

    with SessionLocal() as db:
        result = processing_metrics(db, _scratch_workspace("empty"),
                                    "24h")

    assert result["total"] == 0
    assert "failure_rate" not in result, \
        "a failure rate was reported for a window with no jobs"
    assert "no work" in result["note"]


def test_failure_rate_and_timings_are_measured_from_real_events(client):
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    for duration in (2.0, 4.0, 6.0):
        _make_job(workspace, job_type="pdf_operation", status="succeeded",
                  duration_s=duration)
    _make_job(workspace, job_type="pdf_operation", status="failed",
              error_code="pdf.signed", retryable=False, duration_s=1.0)

    with SessionLocal() as db:
        result = processing_metrics(db, workspace, "24h")

    assert result["total"] == 4
    assert result["settled"] == 4
    assert result["by_status"] == {"succeeded": 3, "failed": 1}
    assert result["failure_rate"] == 0.25

    durations = result["duration_seconds"]
    assert durations["measured_jobs"] == 4
    assert durations["unmeasurable_jobs"] == 0
    assert durations["median"] in (2.0, 4.0), durations
    assert durations["slowest"] == 6.0


def test_a_job_missing_its_events_is_counted_as_unmeasurable_not_dropped(
        client):
    """Silently excluding the awkward rows is how a metric starts lying."""
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    _make_job(workspace, job_type="ocr", status="succeeded", duration_s=3.0)
    # A job with no events at all, as a crash mid-flight would leave.
    with SessionLocal() as db:
        db.add(Job(id=str(uuid.uuid4()), workspace_id=workspace, type="ocr",
                   status="succeeded", attempts=1, progress=100,
                   created_at=dt.datetime.now(dt.UTC).replace(tzinfo=None)))
        db.commit()

    with SessionLocal() as db:
        result = processing_metrics(db, workspace, "24h")

    assert result["total"] == 2, "the eventless job was dropped from the total"
    assert result["duration_seconds"]["measured_jobs"] == 1
    assert result["duration_seconds"]["unmeasurable_jobs"] == 1


def test_a_deterministic_refusal_is_distinguished_from_a_fault(client):
    """An operator who cannot tell them apart chases phantom faults."""
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    _make_job(workspace, job_type="pdf_operation", status="failed",
              error_code="pdf.signed", retryable=False, attempts=1)
    _make_job(workspace, job_type="pdf_operation", status="failed",
              error_code="ConnectionError", retryable=True, attempts=3)

    with SessionLocal() as db:
        result = processing_metrics(db, workspace, "24h")

    by_code = {f["error_code"]: f for f in result["failures"]}
    assert by_code["pdf.signed"]["deterministic_refusal"] is True
    assert by_code["pdf.signed"]["attempts_spent"] == 1
    assert by_code["ConnectionError"]["deterministic_refusal"] is False
    assert by_code["ConnectionError"]["attempts_spent"] == 3


def test_metrics_are_scoped_to_the_callers_workspace(client):
    """Another workspace's processing history is not this operator's."""
    from scaner.modules.system.metrics import processing_metrics

    mine = _scratch_workspace("mine")
    theirs = _scratch_workspace("theirs")
    _make_job(mine, job_type="ocr", status="succeeded")
    for _ in range(5):
        _make_job(theirs, job_type="ocr", status="failed",
                  error_code="boom", retryable=True)

    with SessionLocal() as db:
        result = processing_metrics(db, mine, "24h")

    assert result["total"] == 1
    assert result["by_status"] == {"succeeded": 1}
    assert result["failures"] == []


def test_metrics_read_no_document_content(client):
    """Job type, status, attempts and error code only."""
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    secret = "CHOWDHURY-SYN000142"
    job_id = _make_job(workspace, job_type="ocr", status="succeeded")
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        job.payload_json = json.dumps({"filename": f"{secret}.png",
                                       "title": secret})
        job.result_json = json.dumps({"surname": secret})
        db.commit()

    with SessionLocal() as db:
        result = processing_metrics(db, workspace, "24h")

    assert secret not in json.dumps(result), \
        "document content reached the metrics response"
    assert result["scope"]["workspace_scoped"] is True


def test_a_job_outside_the_window_is_excluded(client):
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    _make_job(workspace, job_type="ocr", status="succeeded",
              started_ago_s=60)
    _make_job(workspace, job_type="ocr", status="failed",
              error_code="old", started_ago_s=60 * 60 * 40)  # 40 hours ago

    with SessionLocal() as db:
        day = processing_metrics(db, workspace, "24h")
        week = processing_metrics(db, workspace, "7d")

    assert day["total"] == 1, "a job older than the window was counted"
    assert week["total"] == 2


def test_the_retry_rate_counts_jobs_that_were_retried(client):
    from scaner.modules.system.metrics import processing_metrics

    workspace = _scratch_workspace()
    _make_job(workspace, job_type="ocr", status="succeeded", attempts=1)
    _make_job(workspace, job_type="ocr", status="failed", attempts=3,
              error_code="boom", retryable=True)

    with SessionLocal() as db:
        result = processing_metrics(db, workspace, "24h")

    assert result["retry_rate"] == 0.5
    ocr = next(t for t in result["by_type"] if t["type"] == "ocr")
    assert ocr["retried"] == 1
    assert ocr["failure_rate"] == 0.5


# ---------------------------------------------------------------------------
# C40 — dependency, licence and engine inventory
# ---------------------------------------------------------------------------

def test_the_inventory_needs_an_administrator(client):
    """It describes the machine the product runs on."""
    created = client.post("/api/v1/admin/users", json={
        "username": f"viewer{uuid.uuid4().hex[:8]}",
        "display_name": "Synthetic Viewer",
        "password": "synthetic-viewer-password",
        "role": "viewer"})
    assert created.status_code == 201, created.text

    with TestClient(app) as other:
        login = other.post("/api/v1/auth/login", json={
            "username": created.json()["username"],
            "password": "synthetic-viewer-password"})
        assert login.status_code == 200, login.text
        other.headers["x-csrf-token"] = login.json()["csrf_token"]
        response = other.get("/api/v1/system/inventory")
    assert response.status_code == 403, response.text
    assert response.json()["code"] == "admin.required"


def test_the_inventory_lists_installed_packages_with_their_licences(client):
    response = client.get("/api/v1/system/inventory")
    assert response.status_code == 200, response.text
    body = response.json()

    deps = body["python_dependencies"]
    assert deps["count"] > 10, deps["count"]
    names = {p["name"].lower() for p in deps["packages"]}
    for expected in ("fastapi", "sqlalchemy", "pypdf", "reportlab", "pillow"):
        assert expected in names, f"{expected} missing from the inventory"

    # Every package carries where its licence string came from, because the
    # three metadata fields disagree often enough that it matters.
    for package in deps["packages"]:
        assert package["license_source"] in (
            "License-Expression", "Classifier", "License", "License (text)",
            "absent", "unavailable"), package


def test_unresolved_licences_are_listed_rather_than_assumed_permissive(client):
    body = client.get("/api/v1/system/inventory").json()
    deps = body["python_dependencies"]

    classified = {p["name"]: p["classification"] for p in deps["packages"]}
    for name in deps["needs_review"]:
        assert classified[name] == "needs_review"
    # Nothing may be classified outside the three groups.
    assert set(classified.values()) <= {"permissive", "reciprocal",
                                        "needs_review"}
    assert "not a legal determination" in body["review"]["note"]
    assert "DEC-14" in body["review"]["note"]


def test_reciprocal_licences_are_surfaced_separately(client):
    """Shipping these in a proprietary product is the owner's decision."""
    body = client.get("/api/v1/system/inventory").json()
    reciprocal = body["python_dependencies"]["reciprocal"]
    assert isinstance(reciprocal, list)
    for entry in reciprocal:
        assert entry["license"], entry
    assert body["review"]["reciprocal_count"] == len(reciprocal)


def test_the_inventory_measures_the_engines_that_touch_a_document(client):
    """The entries a lock file cannot give."""
    body = client.get("/api/v1/system/inventory").json()
    engines = {e["name"]: e for e in body["processing_engines"]["engines"]}

    assert "tesseract" in engines
    tesseract = engines["tesseract"]
    assert tesseract["state"] in ("runtime_verified", "not_resolved")
    if tesseract["state"] == "runtime_verified":
        assert tesseract["version"], tesseract
        assert tesseract["resolved"] is True

    font = next(e for e in body["processing_engines"]["engines"]
                if e["kind"] == "font")
    assert font["state"] in ("runtime_verified", "not_resolved")
    assert font["used_for"].startswith("searchable-PDF")


def test_the_inventory_discloses_no_filesystem_paths(client):
    """A full path discloses the owner's directory layout."""
    body = client.get("/api/v1/system/inventory").json()
    text = json.dumps(body)
    for marker in ("C:\\\\", "C:/", "/home/", "/Users/", "AppData"):
        assert marker not in text, \
            f"the inventory disclosed a filesystem path containing {marker!r}"


def test_an_engine_that_cannot_be_resolved_is_not_reported_as_working(
        client, monkeypatch):
    from scaner.modules.ocr import engine as ocr_engine
    from scaner.modules.system import inventory

    monkeypatch.setattr(ocr_engine, "engine_version", lambda: "unavailable")
    result = inventory.processing_engines()
    ocr = next(e for e in result["engines"] if e["name"] == "tesseract")
    assert ocr["resolved"] is False
    assert ocr["state"] == "not_resolved"
    assert ocr["version"] is None, \
        "an unavailable engine reported a version anyway"


def test_every_named_extension_point_actually_exists(client):
    """An extension point named but absent is the claim this audit prevents."""
    body = client.get("/api/v1/system/inventory").json()
    points = body["extension_points"]
    assert points["count"] >= 4
    missing = [p for p in points["points"] if not p["available"]]
    assert not missing, f"named but absent: {missing}"


# ---------------------------------------------------------------------------
# Section 9 scope boundaries, verified rather than asserted
# ---------------------------------------------------------------------------

#: The six classes §9 names explicitly, with a realistic field name for each.
SENSITIVE_FIELDS = [
    ("password", "login_password", "credential"),
    ("otp", "otp_code", "one_time_code"),
    ("captcha", "g-recaptcha-response", "captcha"),
    ("signature", "applicant_signature", "signature"),
    ("consent", "consent_to_processing", "legal_acceptance"),
    ("declaration", "i_declare_the_above_is_true", "legal_acceptance"),
]


@pytest.mark.parametrize("label,field,expected", SENSITIVE_FIELDS)
def test_each_field_class_named_in_scope_boundaries_is_refused(
        label, field, expected):
    """§9: never autofill passwords, OTP, CAPTCHA, signatures, consent or
    legally binding declarations. Checked per named class, not in aggregate:
    a single regex covering five of six would pass a looser test."""
    from scaner.modules.forms import field_policy

    verdict = field_policy.classify(field)
    assert verdict is not None, f"{label} field {field!r} was not refused"
    category, reason = verdict
    assert category == expected, f"{field!r} classified as {category}"
    assert reason, "a refusal with no reason tells the operator nothing"


def test_a_signature_field_type_is_refused_whatever_it_is_called():
    """The field's type is a legal act regardless of its name."""
    from scaner.modules.forms import field_policy

    verdict = field_policy.classify("full_name", field_type="/Sig")
    assert verdict is not None
    assert verdict[0] == "signature"


def test_ordinary_fields_are_not_swept_up_by_the_refusal(client):
    """A policy that refuses everything is not a policy."""
    from scaner.modules.forms import field_policy

    for field in ("full_name", "date_of_birth", "passport_number",
                  "nationality", "address_line_1", "service"):
        assert field_policy.classify(field) is None, \
            f"{field!r} was refused, which blocks ordinary autofill"


def test_no_code_path_submits_a_form():
    """§9: no automatic form submission.

    Source-level, and stated as such: this searches the backend and the
    extension for a submission call rather than observing a page. Combined
    with the runtime evidence that the contract returns values for a person
    to confirm, it is the available evidence; a browser-level check belongs
    to REC-05.
    """
    import pathlib
    import re as re_mod

    root = pathlib.Path(__file__).resolve().parents[3]
    suspicious = re_mod.compile(
        r"\.submit\s*\(|requestSubmit\s*\(|form\.submit\b", re_mod.I)
    hits = []
    for path in list((root / "backend" / "src").rglob("*.py")) + \
            list((root / "extension").rglob("*.js")) + \
            list((root / "extension").rglob("*.ts")):
        if "node_modules" in str(path) or "test-site" in str(path):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in suspicious.finditer(text):
            line = text[:match.start()].count("\n") + 1
            hits.append(f"{path.name}:{line}")
    assert not hits, f"a form-submission call was found: {hits}"
