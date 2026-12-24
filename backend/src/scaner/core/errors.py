import uuid

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str = ""):
        self.status, self.code, self.title, self.detail = status, code, title, detail


def problem(request: Request, status: int, code: str, title: str, detail: str = ""):
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={"type": f"https://scaner.local/problems/{code}", "title": title,
                 "status": status, "detail": detail, "code": code,
                 "request_id": getattr(request.state, "request_id", str(uuid.uuid4()))},
    )
