"""The companion's only way to reach SCANER.

Every decision that matters is made on the other side of this module: which
people the operator may see, which fields are eligible, which document
instance a value came from, whether a target is permitted, and whether a
preview may be confirmed. The companion asks and reports; it does not decide.

That is F-DESK-004. The previous implementation read ``approved_fields`` off
whatever dictionary the panel happened to hold and matched against its own
blocked-word regex, so the desktop could insert a value the browser would
refuse. There is no local eligibility engine here and there must never be one.

Authentication is the browser's mechanism, reused rather than reinvented
(section 6): SCANER writes a scoped, short-lived credential into a file it
has narrowed to this Windows account, and this module reads it from there.
If the file is absent the companion is disconnected -- which is a state it
reports, not one it works around.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .shared import data_dir

SESSION_FILENAME = "companion-session.json"
TIMEOUT_SECONDS = 15


class NotConnected(RuntimeError):
    """No usable credential. Carries a code the panel turns into guidance."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


class ServiceError(RuntimeError):
    def __init__(self, code: str, status: int = 0, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.status = status
        self.detail = detail


def session_file() -> Path:
    return data_dir() / SESSION_FILENAME


def read_session() -> dict:
    path = session_file()
    if not path.exists():
        raise NotConnected(
            "not_connected",
            "SCANER has not connected the companion. In SCANER, choose "
            "Connect desktop companion.")
    try:
        payload = json.loads(path.read_text("utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NotConnected("session_unreadable", type(exc).__name__) from None
    if not payload.get("companion_token"):
        raise NotConnected("session_incomplete",
                           "The session file holds no credential.")
    base = str(payload.get("base_url", ""))
    if not (base.startswith("http://127.0.0.1")
            or base.startswith("http://localhost")):
        # A credential for identity data is never sent off this machine.
        raise NotConnected("session_not_loopback", base)
    return payload


class Scaner:
    """A thin client over the integration API."""

    def __init__(self, session: dict | None = None):
        self._session = session

    @property
    def session(self) -> dict:
        if self._session is None:
            self._session = read_session()
        return self._session

    def forget(self) -> None:
        """Drop the cached credential, so the next call re-reads the file.

        Called after a refusal: a revoked or expired token is indistinguishable
        from a stale cache until the file is read again.
        """
        self._session = None

    # -- transport --------------------------------------------------------
    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        session = self.session
        url = session["base_url"].rstrip("/") + path
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization",
                          "Bearer " + session["companion_token"])
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request,
                                        timeout=TIMEOUT_SECONDS) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            detail, code = "", f"http_{exc.code}"
            try:
                payload = json.loads(exc.read() or b"{}")
                code = payload.get("code", code)
                detail = payload.get("title", "")
            except (OSError, ValueError, json.JSONDecodeError):
                pass
            if exc.code in (401, 403):
                self.forget()
                raise NotConnected("credential_refused", detail or code)
            raise ServiceError(code, exc.code, detail) from None
        except urllib.error.URLError as exc:
            raise ServiceError("service_unreachable", 0, str(exc.reason)) \
                from None
        except TimeoutError:
            raise ServiceError("service_timeout") from None

    # -- the calls the companion makes -------------------------------------
    def status(self) -> dict:
        return self._call("GET", "/api/v1/health")

    def policy(self) -> dict:
        """The shared field policy, as the server publishes and enforces it.

        Compiled locally for the panel's own marking, never as the decision:
        the server re-applies it at preview and at confirm.
        """
        return self._call("GET", "/api/v1/integration/policy")

    def profiles(self, query: str = "") -> list[dict]:
        suffix = f"?q={urllib.parse.quote(query)}" if query else ""
        return self._call(
            "GET", "/api/v1/integration/profiles" + suffix).get("profiles", [])

    def profile_fields(self, profile_id: str) -> dict:
        return self._call(
            "GET", f"/api/v1/integration/profiles/{profile_id}/fields")

    def preview(self, *, profile_id: str, mappings: list[dict],
                context: dict, target_kind: str = "windows_uia") -> dict:
        return self._call("POST", "/api/v1/integration/autofill/preview", {
            "profile_id": profile_id, "mappings": mappings,
            "target_kind": target_kind, "context": context})

    def confirm(self, *, profile_id: str, nonce: str, binding: str) -> dict:
        return self._call("POST", "/api/v1/integration/autofill/confirm", {
            "profile_id": profile_id, "nonce": nonce, "binding": binding})

    def invalidate(self, nonce: str) -> dict:
        return self._call("POST", "/api/v1/integration/autofill/invalidate",
                          {"nonce": nonce})
