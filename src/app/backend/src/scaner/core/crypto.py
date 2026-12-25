"""Encryption and key-management interfaces.

Database encryption uses SQLCipher when a key is supplied by a key
provider. Field/file encryption uses AES-256-GCM with per-item data keys
wrapped by the master key. OS key-store providers (Windows DPAPI, Linux
Secret Service, macOS Keychain) are packaging-phase implementations behind
the same interface; they are explicitly not implemented in PH-04.01.
"""
import base64
import os
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class KeyProvider(Protocol):
    def master_key(self) -> bytes: ...
    def status(self) -> dict: ...


class EnvKeyProvider:
    """Development/CI provider: base64 32-byte key from environment."""

    def master_key(self) -> bytes:
        raw = os.environ.get("SCANER_MASTER_KEY_B64", "")
        if not raw:
            raise RuntimeError("SCANER_MASTER_KEY_B64 not configured")
        key = base64.b64decode(raw)
        if len(key) != 32:
            raise RuntimeError("Master key must be 32 bytes")
        return key

    def status(self) -> dict:
        return {"provider": "environment", "os_keystore": False,
                "note": "Development/CI only; production uses OS key store."}


def _dpapi_blob():
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    return ctypes, Blob


def _dpapi_protect(data: bytes, description: str = "SCANER master key") -> bytes:
    """Wrap ``data`` with CryptProtectData under the current-user scope."""
    import ctypes
    ctypes_mod, Blob = _dpapi_blob()
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), description, None, None, None, 0,
            ctypes.byref(blob_out)):
        raise RuntimeError("DPAPI protect failed")
    wrapped = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    return wrapped


def _dpapi_unprotect(wrapped: bytes) -> bytes:
    """Unwrap a CryptProtectData blob. Fails if the user/machine differs."""
    import ctypes
    ctypes_mod, Blob = _dpapi_blob()
    buf = ctypes.create_string_buffer(wrapped, len(wrapped))
    blob_in = Blob(len(wrapped), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0,
            ctypes.byref(blob_out)):
        raise RuntimeError("DPAPI unprotect failed")
    data = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    return data


class OSKeystoreProvider:
    """Windows DPAPI provider: master key wrapped with CryptProtectData
    (current-user scope) stored beside the data directory. On non-Windows
    it fails closed with a clear error; environment provider is separate."""

    def _path(self):
        """Location of the wrapped key, inside the resolved data directory.

        Uses the shared resolver so the launcher, Alembic and the application
        agree on where the key lives (F-PKG-003), rather than re-reading the
        environment variable alone.
        """
        try:
            from scaner.core import paths
            data_dir = str(paths.resolve_data_dir())
        except Exception:
            data_dir = os.environ.get("SCANER_DATA_DIR", "data")
        return os.path.join(data_dir, "master-key.dpapi")

    def master_key(self, *, create: bool = False) -> bytes:
        """Return the DPAPI-protected master key.

        ``create`` must be requested explicitly. Generating a key when one
        should already exist would silently orphan an existing encrypted
        database and vault, so the caller decides -- never this method.
        """
        import sys
        if sys.platform != "win32":
            raise RuntimeError("DPAPI keystore requires Windows")
        path = self._path()
        if os.path.exists(path):
            with open(path, "rb") as handle:
                wrapped = handle.read()
            key = _dpapi_unprotect(wrapped)
            if len(key) != 32:
                raise RuntimeError(
                    "DPAPI-stored master key is not 32 bytes; refusing to use it")
            return key
        if not create:
            raise RuntimeError(f"No DPAPI-protected master key at {path}")
        key = os.urandom(32)
        wrapped = _dpapi_protect(key)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(wrapped)
        return key

    def available(self) -> bool:
        import sys
        return sys.platform == "win32"

    def has_stored_key(self) -> bool:
        return os.path.exists(self._path())

    def status(self, *, probe: bool = False) -> dict:
        """Report what is actually true, optionally after a real key operation.

        Resolves F-EVID-001. The previous implementation returned
        ``implemented: true`` unconditionally and derived ``runtime_verified``
        from ``sys.platform == "win32"`` alone -- so merely running on Windows
        asserted runtime verification of a provider that was never used for
        key retrieval. Nothing was measured.

        ``runtime_verified`` is now set only after this process has actually
        wrapped and unwrapped a value through DPAPI in this call.
        """
        import sys
        report = {
            "provider": "windows_dpapi",
            "os_keystore": True,
            "platform": sys.platform,
            "available": self.available(),
            "stored_key_present": self.has_stored_key(),
            "state": "not_operational",
            "runtime_verified": False,
            "probe_performed": False,
        }
        if not self.available():
            report["state"] = "environment_blocked"
            report["detail"] = "DPAPI requires Windows"
            return report
        report["state"] = "implemented"
        if not probe:
            report["detail"] = ("Source present and platform supported; no key "
                                "operation performed in this call.")
            return report
        # Measured: round-trip a throwaway value through DPAPI.
        report["probe_performed"] = True
        try:
            sample = os.urandom(16)
            wrapped = _dpapi_protect(sample, "SCANER provider probe")
            if _dpapi_unprotect(wrapped) == sample:
                report["state"] = "runtime_verified"
                report["runtime_verified"] = True
                report["detail"] = ("DPAPI protect/unprotect round-trip "
                                    "succeeded in this process.")
            else:
                report["state"] = "failed"
                report["detail"] = "DPAPI round-trip returned different bytes."
        except Exception as exc:
            report["state"] = "failed"
            report["detail"] = f"DPAPI probe failed: {type(exc).__name__}"
        return report


def encrypt_bytes(master_key: bytes, plaintext: bytes) -> dict:
    """Encrypt with a fresh per-item data key wrapped by the master key."""
    data_key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, None)
    wrap_nonce = os.urandom(12)
    wrapped = AESGCM(master_key).encrypt(wrap_nonce, data_key, None)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"alg": "AES-256-GCM", "nonce": b64(nonce),
            "ciphertext": b64(ciphertext), "wrap_nonce": b64(wrap_nonce),
            "wrapped_key": b64(wrapped)}


def decrypt_bytes(master_key: bytes, payload: dict) -> bytes:
    b64d = base64.b64decode
    data_key = AESGCM(master_key).decrypt(
        b64d(payload["wrap_nonce"]), b64d(payload["wrapped_key"]), None)
    return AESGCM(data_key).decrypt(
        b64d(payload["nonce"]), b64d(payload["ciphertext"]), None)


#: Documented provider precedence for the document master key.
#:
#: 1. ``SCANER_MASTER_KEY_B64`` -- explicit, controlled alternative. Always
#:    wins, so an operator can override the machine store deliberately (for
#:    example after restoring a backup on a different PC).
#: 2. Windows DPAPI keystore -- the production default on Windows. Bound to
#:    the current user account; survives restarts.
#: 3. Synthetic development key file -- only when
#:    ``SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1`` and never in production.
PROVIDER_ORDER = ("environment", "os_keystore", "synthetic_dev")


def _workspace_has_encrypted_data(settings) -> bool:
    """True when this data directory already holds data a key must open.

    Used to refuse generating a *new* key over an existing workspace. A fresh
    key would not fail loudly: the application would start, present an empty
    workspace, and leave every existing document permanently unreadable.
    """
    from pathlib import Path as _P
    data_dir = _P(settings.data_dir)
    if not data_dir.exists():
        return False
    # The signal is stored ciphertext, not the presence of a database file: a
    # freshly migrated database is empty and needs no key to be meaningful,
    # whereas a single .enc object is unreadable without one.
    #
    # Limitation, stated rather than implied: encrypted *column* values (for
    # example profile field values) are not detected here, because reading
    # them would itself require the database key. A workspace holding only
    # such values and no vault object would not trip this guard.
    for area in ("vault", "quick-tools", "ocr", "scan-pending"):
        candidate = data_dir / area
        if candidate.exists() and any(candidate.rglob("*.enc")):
            return True
    return False


def resolve_master_key(settings, *, allow_create: bool | None = None
                       ) -> tuple[bytes, str]:
    """Resolve the master key and report which provider supplied it.

    Fails closed. When no provider can supply a key and the workspace already
    holds encrypted data, this raises rather than minting a replacement
    (F-SEC-002).
    """
    import base64 as _b64
    import os as _os
    import sys as _sys
    from pathlib import Path as _P

    has_data = _workspace_has_encrypted_data(settings)
    if allow_create is None:
        allow_create = not has_data

    # 1. Explicit environment key.
    raw = _os.environ.get("SCANER_MASTER_KEY_B64", "")
    if raw:
        try:
            key = _b64.b64decode(raw)
        except Exception as exc:
            raise RuntimeError(
                "SCANER_MASTER_KEY_B64 is not valid base64") from exc
        if len(key) != 32:
            raise RuntimeError("Master key must be 32 bytes")
        return key, "environment"

    # 2. Windows DPAPI.
    provider = OSKeystoreProvider()
    if provider.available():
        if provider.has_stored_key():
            try:
                return provider.master_key(), "os_keystore"
            except Exception as exc:
                # A present-but-unreadable key is a hard stop. Falling through
                # to generate a new one would orphan the existing vault.
                raise RuntimeError(
                    "A DPAPI-protected master key exists but could not be "
                    "unwrapped. This usually means the key was created by a "
                    "different Windows user or on a different machine. "
                    "Restore from backup using the recovery passphrase, or "
                    "supply SCANER_MASTER_KEY_B64 explicitly. Refusing to "
                    "generate a replacement key, which would make existing "
                    "documents permanently unreadable."
                ) from exc
        if settings.env == "production":
            if not allow_create:
                raise RuntimeError(
                    "No master key is available, but this workspace already "
                    "contains encrypted data. Refusing to generate a new key. "
                    "Supply SCANER_MASTER_KEY_B64 or restore from backup.")
            return provider.master_key(create=True), "os_keystore"

    # 3. Production has no remaining option.
    if settings.env == "production":
        raise RuntimeError(
            "SCANER_MASTER_KEY_B64 or a Windows DPAPI key store is required "
            "in production; no plaintext/key-file fallback.")

    if not settings.allow_plaintext_synthetic:
        raise RuntimeError(
            "No master key configured. For synthetic development only, set "
            "SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1 or SCANER_MASTER_KEY_B64.")

    # 4. Synthetic development key file.
    key_path = _P(settings.data_dir) / ".synthetic-dev-master-key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        key = _b64.b64decode(key_path.read_text().strip())
        if len(key) != 32:
            raise RuntimeError(
                "Synthetic development key file is corrupt (not 32 bytes). "
                "Refusing to replace it; existing documents would become "
                "unreadable.")
        return key, "synthetic_dev"
    if not allow_create:
        raise RuntimeError(
            "This workspace contains encrypted data but no key is available. "
            "Refusing to generate a new key, which would make existing "
            "documents permanently unreadable.")
    key = _os.urandom(32)
    key_path.write_text(_b64.b64encode(key).decode())
    try:
        key_path.chmod(0o600)
    except OSError:
        pass
    return key, "synthetic_dev"


def get_master_key(settings) -> bytes:
    """Resolve the document master key. See :data:`PROVIDER_ORDER`."""
    return resolve_master_key(settings)[0]


def key_management_status(settings, *, probe: bool = False) -> dict:
    """Measured report of key management, for diagnostics (F-EVID-001).

    Every field is observed. Nothing is inferred from the platform string.
    """
    import os as _os
    report = {
        "provider_order": list(PROVIDER_ORDER),
        "environment_key_present": bool(_os.environ.get("SCANER_MASTER_KEY_B64")),
        "workspace_has_encrypted_data": _workspace_has_encrypted_data(settings),
        "env": settings.env,
        "plaintext_synthetic_allowed": settings.allow_plaintext_synthetic,
        "db_key_configured": bool(settings.db_key),
    }
    provider = OSKeystoreProvider()
    report["os_keystore"] = provider.status(probe=probe)
    try:
        _, source = resolve_master_key(settings, allow_create=False)
        report["active_provider"] = source
        report["master_key_resolved"] = True
        report["state"] = "runtime_verified"
    except Exception as exc:
        report["active_provider"] = None
        report["master_key_resolved"] = False
        report["state"] = "failed"
        # Report the class, never the message: a message can quote a path or
        # key material (F-SEC-006).
        report["detail"] = type(exc).__name__
    return report
