import logging
import mimetypes
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from scaner.core.config import settings
from scaner.core.errors import ApiError, problem
from scaner.core.logging_setup import setup_logging
from scaner.modules.documents.router import router as documents_router
from scaner.modules.identity_access.router import router as auth_router
from scaner.modules.scan.router import router as scan_router
from scaner.modules.jobs.router import router as jobs_router
from scaner.modules.extraction.router import router as extraction_router
from scaner.modules.identity.router import router as identity_router
from scaner.modules.ocr.router import router as ocr_router
from scaner.modules.cases.router import router as cases_router
from scaner.modules.forms.router import router as forms_router
from scaner.modules.integration.router import router as integration_router
from scaner.modules.admin.router import router as admin_router
from scaner.modules.mobile.router import router as mobile_router
from scaner.modules.scanner.router import router as scanner_router
from scaner.modules.templates.router import router as templates_router
from scaner.modules.pdf.router import router as pdf_router
from scaner.modules.profiles.router import router as profiles_router
from scaner.modules.jobs.worker import start_worker, stop_worker
from scaner.modules.system.router import router as system_router

setup_logging()
log = logging.getLogger("scaner.http")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate()
    start_worker()
    yield
    stop_worker()


app = FastAPI(title="SCANER API", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(documents_router)
app.include_router(scan_router)
app.include_router(jobs_router)
app.include_router(ocr_router)
app.include_router(extraction_router)
app.include_router(identity_router)
app.include_router(profiles_router)
app.include_router(pdf_router)
app.include_router(forms_router)
app.include_router(integration_router)
app.include_router(cases_router)
app.include_router(templates_router)
app.include_router(admin_router)
app.include_router(scanner_router)
app.include_router(mobile_router)
app.include_router(system_router)


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return problem(request, exc.status, exc.code, exc.title, exc.detail)


@app.middleware("http")
async def guard(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    host = (request.headers.get("host") or "").split(":")[0]
    if host and host not in ALLOWED_HOSTS:
        return problem(request, 400, "http.host_not_allowed", "Host not allowed")
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
        allowed = {f"http://127.0.0.1:{settings.port}", f"http://localhost:{settings.port}",
                   "http://127.0.0.1:5173", "http://localhost:5173"}
        if origin not in allowed:
            return problem(request, 403, "http.origin_not_allowed", "Origin not allowed")
    response = await call_next(request)
    response.headers["x-request-id"] = request.state.request_id
    log.info("request", extra={"request_id": request.state.request_id,
                               "path": request.url.path,
                               "status": response.status_code})
    return response


FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"

# Windows answers mimetypes.guess_type("x.mjs") with text/plain, from the
# registry, and a browser will not execute a module served as text/plain --
# it refuses on the MIME type alone. The PDF workspace loads the pdf.js
# worker as an .mjs module, so in every production build the viewer failed
# with "Setting up fake worker failed" and showed no pages at all. The
# development server has its own MIME table and never saw it.
#
# Registered before the mount, which reads the table at request time.
# (F-PDF-001)
mimetypes.add_type("text/javascript", ".mjs")

if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"code": "not_found"})
        return FileResponse(FRONTEND_DIST / "index.html")
