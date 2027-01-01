"""The built frontend's assets must be served as something a browser will run.

REC-08 Phase H. The PDF workspace loads the pdf.js worker as an ES module
with an .mjs extension. Windows' mimetypes table, read from the registry,
answers text/plain for .mjs, and Chromium refuses to execute a module served
with that type -- so the viewer failed with "Setting up fake worker failed"
and rendered no pages, in every production build, while the development
server (which has its own table) worked.

This is a test about a header, which is unusual, but the header is the whole
defect: the file was present, the request returned 200, and the browser threw
it away.
"""
from __future__ import annotations

import subprocess
import sys

from fastapi.testclient import TestClient


def test_mjs_is_served_as_javascript():
    """Importing the app must make .mjs executable, whatever the registry says.

    Asked of a fresh interpreter, deliberately. The first version of this
    test called ``mimetypes.init()`` to get the registry's own answer, which
    resets the table -- and so erased the registration it was there to
    check. It passed alone and failed in the suite, where ``scaner.main`` had
    already been imported and would not re-register on a second import. A
    subprocess is the condition the defect actually lives in: one process,
    importing the app once, then serving a file.
    """
    probe = subprocess.run(
        [sys.executable, "-c",
         "import mimetypes, scaner.main; "
         "print(mimetypes.guess_type('pdf.worker.min-ABC123.mjs')[0])"],
        capture_output=True, text=True, timeout=120)
    assert probe.returncode == 0, probe.stderr[-2000:]
    guess = probe.stdout.strip()
    assert guess == "text/javascript", (
        f"a browser refuses to execute a module served as {guess!r}; "
        "the PDF viewer does not load")


def test_app_still_serves_the_api():
    """The mapping must not disturb anything else."""
    from scaner.main import app
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
