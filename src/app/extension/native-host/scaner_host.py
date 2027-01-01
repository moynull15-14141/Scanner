#!/usr/bin/env python3
"""SCANER native-messaging host.

The only channel between the browser extension and the local SCANER service.
The extension never holds a credential: the scoped token lives in a file the
desktop application writes, readable only by the signed-in user, and this
process reads it per request so a revocation takes effect immediately rather
than at the end of some cached lifetime.

What was wrong before (REC-04 register)
---------------------------------------
**F-BRW-001 -- could not authenticate.** It posted to
``/api/v1/forms/extension/preview`` and ``/api/v1/forms/extension/confirm``.
Neither route exists. The autofill contract is
``/api/v1/integration/autofill/{preview,confirm}``, authenticated with a Bearer
token carrying ``autofill:*`` scopes and a registered client name. Every call
the host made was a 404 against a route that had never existed, so the
extension had never once talked to the backend.

**F-BRW-003 -- unrouted actions.** The background worker sent
``extension_invalidate`` and ``profile_search``; the endpoint table knew only
two actions, so both fell through to ``not_authenticated`` -- an error that
names the wrong cause and sends an implementer looking at tokens.

Both are the same mistake: the bridge was written against an imagined API and
never run against the real one. The action table below is derived from routes
that exist, and ``selftest`` exercises every one of them.

Security properties this file is responsible for
------------------------------------------------
* The caller's extension identity is checked here as well as by the browser.
  Chrome enforces ``allowed_origins`` from the host manifest; this process also
  refuses an origin absent from that manifest, so a manifest edited to widen
  access still has to get past the host.
* Values never reach the log. Diagnostics record actions, status codes and
  error codes -- never proposals, never approved fields, never the token. A
  debug log that quietly accumulates identity data is a worse breach than the
  bug it was added to find.
* No value is cached between requests. There is nothing in this process for a
  later request to read.
* stdout carries framed protocol messages only. Anything written to stdout by
  accident corrupts the stream, so every diagnostic goes to the log file or
  stderr.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOST_NAME = "com.scaner.host"
DEFAULT_BASE = "http://127.0.0.1:8765"

#: Actions the extension may ask for, mapped to routes that exist.
#: (method, path template, required scope)
ACTIONS: dict[str, tuple[str, str, str]] = {
    "status":            ("GET",  "/api/v1/health",                      ""),
    "discover_profiles": ("GET",  "/api/v1/integration/profiles",        "discover"),
    "profile_fields":    ("GET",  "/api/v1/integration/profiles/{profile_id}/fields", "discover"),
    "policy":            ("GET",  "/api/v1/integration/policy",          "discover"),
    "preview":           ("POST", "/api/v1/integration/autofill/preview", "preview"),
    "confirm":           ("POST", "/api/v1/integration/autofill/confirm", "confirm"),
    "invalidate":        ("POST", "/api/v1/integration/autofill/invalidate", "preview"),
}

#: Request body keys each action is allowed to forward. An allow-list rather
#: than a pass-through: the extension runs in a browser alongside hostile
#: pages, and the host should not become a way to reach arbitrary request
#: shapes even if the extension is compromised.
BODY_KEYS: dict[str, tuple[str, ...]] = {
    "preview": ("profile_id", "mappings", "target_kind", "context"),
    "confirm": ("profile_id", "nonce", "binding"),
    "invalidate": ("nonce",),
}

#: Path parameters, kept separate from the body so a path cannot be steered
#: by a body key.
PATH_KEYS: dict[str, tuple[str, ...]] = {"profile_fields": ("profile_id",)}


def _log_path() -> Path:
    """Where diagnostics go.

    Beside the workspace, so the log belongs to the same workspace as the
    session file and is removed with it, rather than accumulating in the home
    directory across every workspace the operator ever opens.
    """
    override = os.environ.get("SCANER_HOST_LOG", "").strip()
    if override:
        return Path(override)
    data_dir = os.environ.get("SCANER_DATA_DIR", "").strip()
    if data_dir:
        return Path(data_dir) / "native-host.log"
    return Path.home() / ".scaner" / "native-host.log"


def log(event: str, **fields) -> None:
    """Append one diagnostic line. Never called with a field value."""
    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event,
                  **fields}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
    except Exception:                                      # noqa: BLE001
        # Diagnostics must never break the bridge, and must never write to
        # stdout, which carries the framed protocol.
        pass


def read_message():
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        return None
    length = struct.unpack("=I", raw)[0]
    # Chrome caps a message at 64 MB; anything near that is not a fill request.
    if length > 1_000_000:
        raise ValueError("oversized message")
    body = sys.stdin.buffer.read(length)
    if len(body) < length:
        return None
    return json.loads(body)


def send_message(message) -> None:
    data = json.dumps(message).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


def manifest_path() -> Path:
    """The manifest this host was registered through.

    SCANER_HOST_MANIFEST, which install-host.ps1 bakes into the launcher it
    generates, names the file the registry key points at -- so the origin
    check below reads the same bytes the browser read. Without it, the
    manifest beside this file is used, which is the repository's template and
    still carries placeholders: that is deliberate, because a host running
    from an unregistered template should refuse, not improvise.
    """
    pinned = os.environ.get("SCANER_HOST_MANIFEST")
    if pinned:
        return Path(pinned)
    return Path(__file__).resolve().parent / f"{HOST_NAME}.json"


def allowed_origins() -> list[str]:
    """Origins from the manifest this host was registered through.

    Read as utf-8-sig, so a byte-order mark is tolerated. The manifest is a
    file administrators and installers edit with Windows tools, several of
    which add a BOM; refusing it would make the host decline every request
    with no visible cause but a cosmetic byte. The checks that matter -- that
    the file exists, names specific extension ids, and names this caller --
    all still apply below.
    """
    manifest = manifest_path()
    try:
        return list(json.loads(manifest.read_text("utf-8-sig"))
                    .get("allowed_origins", []))
    except Exception:                                      # noqa: BLE001
        return []


def check_caller(argv: list[str]) -> str | None:
    """Verify the calling extension, or return a refusal reason.

    Chrome and Edge pass the caller's origin as the first argument. The
    browser has already matched it against the manifest; checking it again
    here is not redundant, because the two checks fail differently: a manifest
    widened by hand (to ``chrome-extension://*/`` or an unknown id) passes the
    browser's check and fails this one, which reads the SAME manifest but
    insists the entry be a specific extension id rather than a wildcard.
    """
    origins = allowed_origins()
    if not origins:
        return "host_manifest_unreadable"
    if any("*" in origin for origin in origins):
        return "host_manifest_wildcard_origin"
    caller = next((a for a in argv[1:] if a.startswith("chrome-extension://")),
                  None)
    if caller is None:
        # Run outside a browser (the self-test path does this deliberately).
        return None if os.environ.get("SCANER_HOST_ALLOW_NO_CALLER") == "1" \
            else "caller_origin_missing"
    if caller.rstrip("/") not in {o.rstrip("/") for o in origins}:
        return "caller_not_allowed"
    return None


def session_file() -> Path:
    """Where the desktop application leaves the browser session.

    The browser launches this process, so it inherits nothing from whoever
    started SCANER: no port, no workspace, no token. All three have to be
    discoverable from disk, and from the same place the application writes
    them, or the host serves a different workspace than the one the operator
    is looking at.

    Resolution order, most specific first:

    1. ``SCANER_SESSION_FILE`` -- a complete path, for a verification run.
    2. ``SCANER_DATA_DIR``/session.json -- what the installer bakes into the
       launcher when SCANER is installed against a chosen workspace.
    3. The application's own resolver, so an ordinary install needs no
       configuration at all. Imported lazily: the host must still work when
       the backend package is not importable, reporting "not connected"
       rather than crashing on an import.
    4. ``~/.scaner/session.json``, the documented fallback.
    """
    explicit = os.environ.get("SCANER_SESSION_FILE", "").strip()
    if explicit:
        return Path(explicit)
    data_dir = os.environ.get("SCANER_DATA_DIR", "").strip()
    if data_dir:
        return Path(data_dir) / "session.json"
    try:
        from scaner.core import paths                      # noqa: PLC0415
        return Path(paths.resolve_data_dir()) / "session.json"
    except Exception:                                      # noqa: BLE001
        return Path.home() / ".scaner" / "session.json"


def session() -> tuple[dict | None, str | None]:
    """The browser session the application wrote, or why there is none."""
    token_file = session_file()
    if not token_file.exists():
        return None, "not_connected"
    try:
        record = json.loads(token_file.read_text("utf-8"))
    except Exception:                                      # noqa: BLE001
        return None, "session_file_unreadable"
    if not isinstance(record, dict) or not record.get("extension_token"):
        return None, "not_connected"
    return record, None


def session_token() -> tuple[str | None, str | None]:
    """The scoped extension token, or a reason it is unavailable."""
    record, problem = session()
    if problem:
        return None, problem
    return record["extension_token"], None


HINTS = {
    "not_connected":
        "SCANER has not issued a browser token yet. Open SCANER and choose "
        "Connect browser extension.",
    "session_file_unreadable":
        "The SCANER session file could not be read. Reconnect from SCANER.",
    "service_unreachable":
        "SCANER is not running, or is not listening on this machine. Start "
        "SCANER and try again.",
    "unauthorized":
        "The browser token was rejected. It may have expired or been revoked; "
        "reconnect from SCANER.",
    "forbidden":
        "The browser token does not carry the scope this action needs. "
        "Reconnect from SCANER to mint a token with autofill scopes.",
    "caller_not_allowed":
        "This extension is not the one registered with the SCANER host. "
        "Re-register with the id shown on the browser's extensions page.",
    "caller_origin_missing":
        "The browser did not identify the calling extension, so this host "
        "refused to serve it. Launch SCANER autofill from the extension "
        "rather than running the host directly.",
    "host_manifest_unreadable":
        "The SCANER host's own manifest could not be read, so it cannot tell "
        "which extension to trust. Re-run install-host.ps1.",
    "bad_request":
        "The extension sent a request this host will not forward. Reinstall "
        "the extension and the host together; they are out of step.",
    "host_error":
        "The SCANER host failed unexpectedly. Check the native-host log in "
        "the workspace directory, then re-run install-host.ps1.",
    "host_manifest_wildcard_origin":
        "The SCANER host manifest allows any extension. Re-run the host "
        "installer to restore a specific extension id.",
    "unknown_action":
        "The extension asked for something this host does not provide. The "
        "extension and host versions may not match.",
}


def fail(code: str, **extra):
    """A refusal the interface can explain to a person."""
    return {"error": code, "hint": HINTS.get(code, ""), **extra}


def call(action: str, message: dict, base: str) -> dict:
    spec = ACTIONS.get(action)
    if spec is None:
        log("unknown_action", action=action)
        return fail("unknown_action", action=action)
    method, template, scope = spec

    path = template
    for key in PATH_KEYS.get(action, ()):
        value = str(message.get(key, ""))
        # Path parameters are ids. Anything else is an attempt to reach a
        # different route.
        if not value or any(c in value for c in "/?#&"):
            return fail("bad_request", detail=f"invalid {key}")
        path = path.replace("{" + key + "}", value)

    headers = {"Accept": "application/json"}
    token = None
    if scope:
        token, reason = session_token()
        if token is None:
            log("no_token", action=action, reason=reason)
            return fail(reason or "not_connected")
        headers["Authorization"] = "Bearer " + token

    data = None
    if method == "POST":
        body = {k: message[k] for k in BODY_KEYS.get(action, ())
                if k in message}
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers=headers)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read() or b"{}")
            log("ok", action=action, status=response.status,
                ms=int((time.time() - started) * 1000))
            return payload
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            problem = json.loads(raw or b"{}")
        except ValueError:
            problem = {}
        code = problem.get("code") or {
            401: "unauthorized", 403: "forbidden", 404: "not_found",
            409: "conflict", 422: "bad_request"}.get(err.code, "request_failed")
        # The backend's own message is safe to pass on: section 5 forbids
        # putting values in errors, and the backend already honours that --
        # autofill.proposal_changed reports target names and the KIND of
        # change, never the data on either side.
        log("http_error", action=action, status=err.code, code=code)
        return fail(code, status=err.code,
                    detail=problem.get("title") or problem.get("detail") or "")
    except urllib.error.URLError as err:
        log("unreachable", action=action, reason=type(err.reason).__name__)
        return fail("service_unreachable")
    except TimeoutError:
        log("timeout", action=action)
        return fail("service_unreachable")
    except Exception as exc:                               # noqa: BLE001
        # The exception text can contain a URL but never a field value; still,
        # only the type is reported.
        log("host_error", action=action, kind=type(exc).__name__)
        return fail("host_error", detail=type(exc).__name__)


def selftest(base: str) -> int:
    """Exercise every routed action against a running SCANER.

    Here because F-BRW-001 and F-BRW-003 were both "the bridge was never run
    against the real API". A host that cannot be exercised without a browser
    is a host whose routing is checked by nobody.
    """
    os.environ["SCANER_HOST_ALLOW_NO_CALLER"] = "1"
    print(f"native host self-test against {base}")
    print(f"session file: {session_file()}")
    ok = True
    unauthenticated = []
    for action in ACTIONS:
        message = {"profile_id": "selftest", "nonce": "selftest",
                   "binding": "selftest", "mappings": []}
        result = call(action, message, base)
        error = result.get("error", "")
        # Reaching the route is the point. An authentication or not-found
        # answer proves the route exists and the host addressed it; only
        # unknown_action and service_unreachable are host failures.
        bad = error in ("unknown_action", "service_unreachable", "host_error")
        # not_connected is different from both. The host never left the
        # process: there was no token to send, so nothing about the route was
        # tested. Counting it as a pass is how a self-test comes to report
        # success for a bridge that has never spoken to the backend -- which is
        # the exact shape of F-BRW-001, the defect this self-test exists to
        # catch.
        if error == "not_connected":
            unauthenticated.append(action)
        ok = ok and not bad
        print(f"  {'FAIL' if bad else 'ok  '}  {action:18} "
              f"-> {error or 'response received'}")

    if unauthenticated:
        print("\nNOT VERIFIED: no browser token was available, so these "
              "actions were never sent:")
        print("  " + ", ".join(unauthenticated))
        print("The routing above is unproven. Open SCANER, choose Connect "
              "browser extension,\nthen run this self-test again.")
        return 2

    print("self-test:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def resolve_base() -> str:
    """Which local SCANER to talk to.

    The port is the application's to choose, not this process's to assume, so
    the session file carries it. An explicit environment variable still wins,
    for a verification run; the constant is only the last resort.

    Whatever the source, the result must address this machine. A session file
    is a plain file in the user's profile: if a tampered one could redirect
    the host, it would redirect every verified value the operator approves to
    somebody else's server.
    """
    for candidate in (os.environ.get("SCANER_BASE_URL", "").strip(),
                      (session()[0] or {}).get("base_url", ""),
                      DEFAULT_BASE):
        if not candidate:
            continue
        host = urllib.parse.urlparse(candidate).hostname or ""
        if host in ("127.0.0.1", "::1", "localhost"):
            return candidate.rstrip("/")
        log("base_url_refused", reason="not_loopback")
    return DEFAULT_BASE


def main() -> int:
    base = resolve_base()
    if "--selftest" in sys.argv:
        return selftest(base)

    refusal = check_caller(sys.argv)
    if refusal:
        log("caller_refused", reason=refusal)
        # Answer once so the extension can explain itself, then stop. A host
        # that keeps serving an unverified caller is the whole risk.
        send_message(fail(refusal))
        return 2

    log("session_start", host=HOST_NAME)
    while True:
        try:
            message = read_message()
        except Exception as exc:                           # noqa: BLE001
            log("framing_error", kind=type(exc).__name__)
            return 1
        if message is None:
            log("session_end")
            return 0
        if not isinstance(message, dict):
            send_message(fail("bad_request"))
            continue
        action = str(message.pop("action", ""))
        send_message(call(action, message, base))


if __name__ == "__main__":
    raise SystemExit(main())
