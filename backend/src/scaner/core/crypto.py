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


class OSKeystoreProvider:
    def master_key(self) -> bytes:
        raise NotImplementedError(
            "OS key-store provider is a packaging-phase implementation "
            "(DPAPI/Secret Service/Keychain); not available in PH-04.01."
        )

    def status(self) -> dict:
        return {"provider": "os_keystore", "os_keystore": True,
                "implemented": False}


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


def get_master_key(settings) -> bytes:
    """Resolve the document master key.

    Production requires SCANER_MASTER_KEY_B64 (or a future OS key-store
    provider). Synthetic development may use a generated key file inside
    the data directory; that mode is unavailable in production.
    """
    import base64 as _b64
    import os as _os
    from pathlib import Path as _Path

    raw = _os.environ.get("SCANER_MASTER_KEY_B64", "")
    if raw:
        key = _b64.b64decode(raw)
        if len(key) != 32:
            raise RuntimeError("Master key must be 32 bytes")
        return key
    if settings.env == "production":
        raise RuntimeError(
            "SCANER_MASTER_KEY_B64 (or OS key-store provider) is required "
            "in production; no plaintext/key-file fallback.")
    if not settings.allow_plaintext_synthetic:
        raise RuntimeError(
            "No master key configured. For synthetic development only, set "
            "SCANER_ALLOW_PLAINTEXT_SYNTHETIC=1 or SCANER_MASTER_KEY_B64.")
    key_path = _Path(settings.data_dir) / ".synthetic-dev-master-key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        return _b64.b64decode(key_path.read_text().strip())
    key = _os.urandom(32)
    key_path.write_text(_b64.b64encode(key).decode())
    try:
        key_path.chmod(0o600)
    except OSError:
        pass
    return key
