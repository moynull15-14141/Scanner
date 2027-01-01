"""Certificates for the mobile capture service (REC-07 section 6.2).

Section 6.2 requires secure HTTPS transport with valid certificate trust
verification, and forbids disabling TLS validation or telling anyone to
click through a browser warning. On a local network there is no public CA
that will issue for 192.168.x.x, so the only way to have both real TLS and
real validation is to be our own authority: SCANER generates a workspace CA
once, issues a short-lived leaf for the address the operator chose, and the
phone is asked to trust *the CA* before anything is transferred.

That is a real trust decision by a person, which is the point. The
alternative the brief rules out -- a self-signed leaf plus "tap Advanced,
then Proceed" -- trains an operator to dismiss exactly the warning that
would otherwise tell them someone is intercepting their passport scans.

The CA private key never leaves the workspace data directory, which is
owner-only (the same ACL check REC-06 built for the companion credential).
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from scaner.core.errors import ApiError

#: The CA is long-lived because re-trusting it on every phone is friction
#: that pushes people towards ignoring warnings; the leaf is short-lived
#: because it is the thing actually exposed on a network.
CA_DAYS = 825
LEAF_DAYS = 14

CA_CERT_NAME = "capture-ca.crt"
CA_KEY_NAME = "capture-ca.key"
LEAF_CERT_NAME = "capture.crt"
LEAF_KEY_NAME = "capture.key"
MANIFEST_NAME = "capture-tls.json"


def _dir(data_dir: Path) -> Path:
    path = Path(data_dir) / "capture-tls"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_private(path: Path, key) -> None:
    """Write a private key, owner-only, never world-readable."""
    path.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()))
    _restrict(path)


def _restrict(path: Path) -> None:
    """Restrict a file to its owner, and verify rather than assume.

    The same rule REC-06 applied to the companion credential: if owner-only
    cannot be established, the caller is told, because a key whose
    permissions are unknown is not a key to serve TLS with.
    """
    import os
    import subprocess
    import sys

    if sys.platform != "win32":
        os.chmod(path, 0o600)
        return "posix_mode_0600"
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "")
    principal = f"{domain}\\{user}" if domain else user
    subprocess.run(["icacls", str(path), "/inheritance:r"],
                   capture_output=True, text=True)
    subprocess.run(["icacls", str(path), "/grant:r", f"{principal}:F"],
                   capture_output=True, text=True)
    result = subprocess.run(["icacls", str(path)], capture_output=True,
                            text=True)
    if result.returncode != 0:
        return "unrestricted_acl_unreadable"
    names = []
    for line in result.stdout.splitlines():
        if ":(" not in line:
            continue
        body = line.split(str(path))[-1].strip()
        name = body.split(":(")[0].strip()
        if name:
            names.append(name)
    if not names:
        return "unrestricted_no_principals"
    others = [n for n in names
              if not n.endswith("\\" + user) and n != user]
    if others:
        return "unrestricted_other_principals"
    return "acl_owner_only"


def ensure_ca(data_dir: Path) -> tuple[Path, Path, str]:
    """Return (cert path, key path, protection state), creating if absent."""
    folder = _dir(data_dir)
    cert_path = folder / CA_CERT_NAME
    key_path = folder / CA_KEY_NAME
    if cert_path.exists() and key_path.exists():
        return cert_path, key_path, _restrict(key_path)

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "SCANER Capture Authority"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SCANER (local)"),
    ])
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0),
                           critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=False, content_commitment=False,
                key_encipherment=False, data_encipherment=False,
                key_agreement=False, key_cert_sign=True, crl_sign=True,
                encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(
                key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))

    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    _write_private(key_path, key)
    return cert_path, key_path, _restrict(key_path)


def issue_leaf(data_dir: Path, host: str) -> dict:
    """Issue a short-lived server certificate for one address.

    ``host`` is either an IP address or a DNS name. An IP goes in the SAN as
    an IP address, not as a DNS name: a certificate whose SAN says
    ``DNS:192.168.0.107`` is rejected by every modern client, which is the
    kind of detail that ends with somebody disabling verification.
    """
    folder = _dir(data_dir)
    ca_cert_path, ca_key_path, protection = ensure_ca(data_dir)
    if not protection.startswith("acl_owner_only") and \
            protection != "posix_mode_0600":
        raise ApiError(500, "mobile.tls_key_not_protected",
                       "The capture authority's private key could not be "
                       "restricted to this account, so HTTPS was not "
                       "started.")

    ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())
    ca_key = serialization.load_pem_private_key(
        ca_key_path.read_bytes(), password=None)

    try:
        alt: x509.GeneralName = x509.IPAddress(ipaddress.ip_address(host))
        kind = "ip"
    except ValueError:
        alt = x509.DNSName(host)
        kind = "dns"

    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, host)]))
            .issuer_name(ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=LEAF_DAYS))
            .add_extension(x509.SubjectAlternativeName([alt]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None),
                           critical=True)
            .add_extension(x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.KeyUsage(
                digital_signature=True, content_commitment=False,
                key_encipherment=False, data_encipherment=False,
                key_agreement=True, key_cert_sign=False, crl_sign=False,
                encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.AuthorityKeyIdentifier
                           .from_issuer_public_key(ca_cert.public_key()),
                           critical=False)
            .sign(ca_key, hashes.SHA256()))

    cert_path = folder / LEAF_CERT_NAME
    key_path = folder / LEAF_KEY_NAME
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    _write_private(key_path, key)

    manifest = {
        "host": host, "san_kind": kind,
        "ca_certificate": str(ca_cert_path),
        "ca_fingerprint_sha256": ca_cert.fingerprint(
            hashes.SHA256()).hex(),
        "leaf_certificate": str(cert_path),
        "leaf_fingerprint_sha256": cert.fingerprint(hashes.SHA256()).hex(),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "key_protection": protection,
    }
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2),
                                        encoding="utf-8")
    return dict(manifest, certfile=str(cert_path), keyfile=str(key_path))


def ca_pem(data_dir: Path) -> bytes:
    """The CA certificate, for the operator to install on the phone."""
    cert_path, _key, _protection = ensure_ca(data_dir)
    return cert_path.read_bytes()
