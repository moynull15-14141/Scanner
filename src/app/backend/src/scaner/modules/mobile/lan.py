"""Activation and lifecycle of the mobile capture service (section 6.2).

The capture service is a *separate* ASGI application on its own port, with
only the capture routes on it. Section 6.1 forbids exposing the complete
SCANER backend to the office LAN in order to enable mobile capture, and the
honest way to honour that is for the thing listening on the LAN not to have
the rest of the application in it at all -- not to have it behind a flag, or
behind a permission check, but genuinely absent from the routing table.

It is off until an operator turns it on, it serves TLS or it does not
serve, and it turns itself off again after a window the operator chose.

State here is in memory on purpose. A restart means the listener is gone,
and reporting "enabled" from a file after a restart would be reporting an
intention as though it were a measurement.
"""
from __future__ import annotations

import ipaddress
import socket
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scaner.core.errors import ApiError

from . import tls

#: Default window before the service shuts itself off again.
DEFAULT_TTL_MINUTES = 20
MAX_TTL_MINUTES = 120
DEFAULT_PORT = 8443

_lock = threading.Lock()
_state: dict = {"running": False}


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host in ("localhost",)


def local_addresses() -> list[dict]:
    """Addresses the operator could bind to, with what each one means."""
    found: list[dict] = []
    seen = set()
    for info in socket.getaddrinfo(socket.gethostname(), None,
                                   socket.AF_INET):
        address = info[4][0]
        if address in seen:
            continue
        seen.add(address)
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if parsed.is_link_local:
            # 169.254.x.x means the interface never got an address. Offering
            # it would produce a QR code pointing nowhere.
            continue
        found.append({
            "address": address,
            "reachable_from_other_devices": not parsed.is_loopback,
            "note": ("This machine only. Safe, but a phone cannot reach it."
                     if parsed.is_loopback
                     else "Reachable from other devices on this network.")})
    found.insert(0, {"address": "127.0.0.1",
                     "reachable_from_other_devices": False,
                     "note": "This machine only. Safe, but a phone cannot "
                             "reach it."})
    unique, addresses = [], set()
    for entry in found:
        if entry["address"] not in addresses:
            addresses.add(entry["address"])
            unique.append(entry)
    return unique


def status() -> dict:
    """What is actually listening, right now."""
    with _lock:
        if not _state.get("running"):
            return {"enabled": False, "status": "not_configured",
                    "detail": "Mobile capture is off. Nothing is listening.",
                    "addresses": local_addresses()}
        expires = _state["expires_at"]
        return {
            "enabled": True,
            "status": "connected",
            "host": _state["host"],
            "port": _state["port"],
            "loopback_only": _loopback(_state["host"]),
            "base_url": _state["base_url"],
            "expires_at": expires.isoformat(),
            "seconds_remaining": max(
                0, int((expires - datetime.now(UTC)).total_seconds())),
            "tls": {k: _state["tls"][k] for k in
                    ("ca_fingerprint_sha256", "leaf_fingerprint_sha256",
                     "not_after", "san_kind", "key_protection")},
            "addresses": local_addresses(),
        }


def enable(*, data_dir: Path, host: str = "127.0.0.1",
           port: int = DEFAULT_PORT,
           ttl_minutes: int = DEFAULT_TTL_MINUTES) -> dict:
    """Start the capture service on one address, over TLS, for a while."""
    if ttl_minutes < 1 or ttl_minutes > MAX_TTL_MINUTES:
        raise ApiError(422, "mobile.invalid_window",
                       f"Choose a window between 1 and {MAX_TTL_MINUTES} "
                       f"minutes")
    if not 1024 <= port <= 65535:
        raise ApiError(422, "mobile.invalid_port",
                       "Choose a port between 1024 and 65535")
    offered = {entry["address"] for entry in local_addresses()}
    if host not in offered:
        raise ApiError(422, "mobile.invalid_host",
                       f"{host} is not an address of this machine. "
                       f"Available: {', '.join(sorted(offered))}")

    with _lock:
        if _state.get("running"):
            raise ApiError(409, "mobile.already_enabled",
                           "Mobile capture is already on. Turn it off "
                           "before changing the address.")

    # TLS first: if a certificate cannot be issued, nothing starts. There is
    # no plaintext fallback, by section 6.2.
    material = tls.issue_leaf(data_dir, host)

    import uvicorn

    from .capture_app import build_capture_app

    app = build_capture_app()
    config = uvicorn.Config(
        app, host=host, port=port, log_level="warning",
        ssl_certfile=material["certfile"], ssl_keyfile=material["keyfile"],
        # A phone on a slow link still has to finish a 12 MB page.
        timeout_keep_alive=20, access_log=False)
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True,
                              name="scaner-capture")
    thread.start()

    # Wait for the socket to actually be listening before telling the
    # operator it is on, so a bind failure is an error rather than a QR code
    # pointing at nothing.
    import time
    deadline = time.time() + 10
    while time.time() < deadline:
        if getattr(server, "started", False):
            break
        if not thread.is_alive():
            raise ApiError(500, "mobile.capture_service_failed",
                           f"The capture service could not start on "
                           f"{host}:{port}. The port may be in use.")
        time.sleep(0.05)
    else:
        server.should_exit = True
        raise ApiError(500, "mobile.capture_service_timeout",
                       f"The capture service did not start on {host}:{port} "
                       f"within ten seconds.")

    expires_at = datetime.now(UTC) + timedelta(minutes=ttl_minutes)
    base_url = f"https://{host}:{port}"

    def shut_down_when_due() -> None:
        while True:
            with _lock:
                if not _state.get("running"):
                    return
                due = _state["expires_at"]
            remaining = (due - datetime.now(UTC)).total_seconds()
            if remaining <= 0:
                disable(reason="window_expired")
                return
            threading.Event().wait(min(remaining, 5))

    with _lock:
        _state.update(running=True, host=host, port=port, server=server,
                      thread=thread, expires_at=expires_at,
                      base_url=base_url, tls=material)
    threading.Thread(target=shut_down_when_due, daemon=True,
                     name="scaner-capture-ttl").start()
    return status()


def disable(*, reason: str = "operator") -> dict:
    """Stop the capture service. Safe to call when it is already off."""
    with _lock:
        if not _state.get("running"):
            return {"enabled": False, "status": "not_configured",
                    "already_off": True}
        server = _state.get("server")
        thread = _state.get("thread")
        _state.clear()
        _state["running"] = False
        _state["last_stop_reason"] = reason
    if server is not None:
        server.should_exit = True
    if thread is not None:
        thread.join(timeout=10)
    return {"enabled": False, "status": "not_configured",
            "stopped_because": reason,
            "stopped_cleanly": thread is None or not thread.is_alive()}


def base_url() -> str:
    with _lock:
        if not _state.get("running"):
            raise ApiError(409, "mobile.capture_disabled",
                           "Mobile capture is off. Turn it on before "
                           "creating a pairing code.")
        return _state["base_url"]
