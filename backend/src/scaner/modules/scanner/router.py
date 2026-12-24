"""Scanner integration layer (PH-11.03).

Adapter architecture with a synthetic adapter for development
verification. Windows WIA/TWAIN adapters are source-level stubs that
raise clearly on non-Windows; hardware compatibility is never claimed
without testing the actual device.
"""
import io
import json
import sys

from fastapi import APIRouter, Depends, Request
from PIL import Image, ImageDraw
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from scaner.core.errors import ApiError
from scaner.db.session import get_db
from scaner.modules.documents import service as doc_service
from scaner.modules.identity_access.router import check_csrf, require_permission
from scaner.modules.identity_access.service import audit

router = APIRouter(prefix="/api/v1/scanner", tags=["scanner"])


class SyntheticScanner:
    name = "Synthetic Scanner (development)"
    capabilities = {"resolutions_dpi": [150, 300, 600],
                    "color_modes": ["color", "grayscale"],
                    "paper_sizes": ["A4", "Letter"],
                    "adf": True, "duplex": True}

    def scan(self, pages: int = 1, dpi: int = 300,
             color_mode: str = "color") -> list[bytes]:
        output = []
        for index in range(pages):
            image = Image.new("RGB", (1240, 1754), "white")
            draw = ImageDraw.Draw(image)
            draw.text((80, 80),
                      f"SYNTHETIC SCAN PAGE {index + 1} {dpi}dpi {color_mode}",
                      fill="black")
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            output.append(buffer.getvalue())
        return output


class WiaScanner:
    name = "Windows WIA"

    def scan(self, **_kwargs):
        if sys.platform != "win32":
            raise ApiError(501, "scanner.windows_required",
                           "WIA requires Windows and a tested device")
        raise ApiError(501, "scanner.not_validated",
                       "WIA device validation pending (PH-12)")


ADAPTERS = {"synthetic": SyntheticScanner(), "wia": WiaScanner()}


@router.get("/devices")
def devices(session=Depends(require_permission("documents.read"))):
    return {"devices": [
        {"id": key, "name": adapter.name,
         "capabilities": getattr(adapter, "capabilities", {}),
         "hardware_verified": False}
        for key, adapter in ADAPTERS.items()]}


class ScanBody(BaseModel):
    device_id: str = "synthetic"
    pages: int = 1
    dpi: int = 300
    color_mode: str = "color"
    paper_size: str = "A4"
    duplex: bool = False


@router.post("/scan", status_code=201)
def scan(body: ScanBody, request: Request,
         db: DbSession = Depends(get_db),
         session=Depends(require_permission("documents.write"))):
    check_csrf(request, session)
    adapter = ADAPTERS.get(body.device_id)
    if adapter is None:
        raise ApiError(404, "scanner.not_found", "Scanner not found")
    pages = adapter.scan(pages=body.pages, dpi=body.dpi,
                         color_mode=body.color_mode)
    documents = []
    for index, data in enumerate(pages, start=1):
        document = doc_service.create_document(
            db, workspace_id=session.workspace_id, user_id=session.user_id,
            data=data, filename=f"scan-page-{index}.png",
            title=f"Scanned page {index}", document_type="scan",
            storage_area="persistent", retention_class="standard",
            metadata_json=json.dumps(
                {"source": "scanner", "device": adapter.name,
                 "dpi": body.dpi, "color_mode": body.color_mode,
                 "paper_size": body.paper_size, "duplex": body.duplex,
                 "page": index, "hardware_verified": False}))
        documents.append(document.id)
    audit(db, "scanner.scan_completed", session.workspace_id,
          session.user_id, "scanner", body.device_id)
    db.commit()
    return {"document_ids": documents, "pages": len(documents)}
