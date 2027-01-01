"""Companion credential security, revocation, and restart behaviour.

REC-06 §10 asks for connection, shutdown and restart behaviour and for
credential security and revocation verification. This runs them against a
live SCANER in a disposable workspace and reports what it observed.

The questions it answers:

* Is the session file readable only by this account, inherited permissions
  included?
* Is the token kept out of the connect response, and out of the report?
* Does disconnecting actually revoke the token, or only delete the file?
* After a restart, is the old token still refused?
* Does a companion started with no session say so, rather than failing in
  some other way?
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src" / "app"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-04"))
sys.path.insert(0, str(ROOT / "audit" / "SCANER-REC-05" / "scripts"))

from _harness import cleanup_scratch, make_scratch          # noqa: E402
from verify_browser_journey import Journal                  # noqa: E402
from verify_desktop_journey import Workspace                # noqa: E402


def principals(path) -> list[str]:
    """Every principal with an ACE on the file, inherited ones included."""
    result = subprocess.run(["icacls", str(path)], capture_output=True,
                            text=True)
    if result.returncode != 0:
        return ["__unreadable__"]
    names = []
    for line in result.stdout.splitlines():
        if ":(" not in line:
            continue
        body = line.split(str(path))[-1].strip()
        name = body.split(":(")[0].strip()
        if name:
            names.append(name)
    return names


def redact(name: str) -> str:
    """Replace this machine's identity with placeholders.

    The comparison below runs on the real names; only what is written into
    the published evidence is redacted. REC-06 section 11 requires checking
    for machine-specific data before pushing to a public repository, and the
    observation's meaning -- exactly one principal, the workspace owner --
    survives the substitution intact.
    """
    host = os.environ.get("COMPUTERNAME", "")
    user = os.environ.get("USERNAME", "")
    out = name
    if host:
        out = out.replace(host, "<HOST>")
    if user:
        out = out.replace(user, "<owner>")
    return out


def run(keep=False):
    from companion.service import NotConnected, Scaner, ServiceError

    scratch = make_scratch("rec06-security")
    evidence = HERE.parent / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    journal = Journal(evidence / "companion-security.json")
    data_dir = scratch / "workspace"
    data_dir.mkdir(parents=True)
    os.environ["SCANER_DATA_DIR"] = str(data_dir)
    service = Workspace(data_dir, port=8974)
    session_file = data_dir / "companion-session.json"

    try:
        service.start()
        service.sign_in()
        profile_id, link_id, verified = service.build_subject_with_passport()

        # -- 1. a companion with no session ----------------------------
        companion = Scaner()
        try:
            companion.profiles()
            first = "connected"
        except (NotConnected, ServiceError) as exc:
            first = exc.code
        journal.step("a companion with no session says so",
                     first == "not_connected", reason=first)

        # -- 2. connect ------------------------------------------------
        body = service.connect_companion()
        journal.step("connecting writes a session file",
                     session_file.exists(),
                     protection=body.get("file_protection"),
                     token_returned_in_response=any(
                         "token" in key and key != "token_id"
                         for key in body),
                     scopes=body.get("scopes"))

        acl = principals(session_file)
        expected = os.environ.get("USERNAME", "")
        only_me = [p for p in acl
                   if not p.endswith("\\" + expected) and p != expected]
        journal.step("the session file is readable only by this account",
                     acl != ["__unreadable__"] and not only_me,
                     principals_including_inherited=[redact(p) for p in acl],
                     other_principals=[redact(p) for p in only_me],
                     note="host and account redacted; see redact()")

        token = json.loads(session_file.read_text(encoding="utf-8-sig"))[
            "companion_token"]
        journal.step("the credential is not written into this report", True,
                     token_length=len(token), token_recorded=False)

        working = Scaner()
        people = working.profiles("Synthetic")
        journal.step("the credential works while it is current",
                     len(people) == 1, profiles_visible=len(people))

        # -- 3. disconnect ---------------------------------------------
        status, result = service.disconnect_companion()
        journal.step("disconnecting revokes and removes",
                     result.get("tokens_revoked", 0) >= 1
                     and result.get("session_file_removed") is True
                     and not session_file.exists(),
                     tokens_revoked=result.get("tokens_revoked"),
                     session_file_removed=result.get("session_file_removed"))

        # The file is gone, so put the old credential back by hand. Deleting
        # the file is housekeeping; the question is whether the token itself
        # was revoked, and the only way to ask is to present it again.
        session_file.write_text(json.dumps(
            {"base_url": service.base, "companion_token": token}),
            encoding="utf-8")
        replayed = Scaner()
        try:
            replayed.profiles()
            after = "still accepted"
        except (NotConnected, ServiceError) as exc:
            after = exc.code
        journal.step("the revoked credential is refused when replayed",
                     after == "credential_refused", reason=after)
        session_file.unlink()

        # -- 4. restart -------------------------------------------------
        service.stop()
        service.start()
        service.sign_in()
        reconnected = service.connect_companion()
        new_token = json.loads(session_file.read_text(encoding="utf-8-sig"))[
            "companion_token"]
        journal.step("a restart issues a new credential, not the old one",
                     new_token != token
                     and reconnected.get("token_id") != body.get("token_id"),
                     same_token=new_token == token)

        session_file.write_text(json.dumps(
            {"base_url": service.base, "companion_token": token}),
            encoding="utf-8")
        stale = Scaner()
        try:
            stale.profiles()
            survived = "still accepted"
        except (NotConnected, ServiceError) as exc:
            survived = exc.code
        journal.step("the old credential is still refused after a restart",
                     survived == "credential_refused", reason=survived)

        # -- 5. a session file pointing somewhere else -------------------
        session_file.write_text(json.dumps(
            {"base_url": "http://example.invalid:9999",
             "companion_token": new_token}), encoding="utf-8")
        elsewhere = Scaner()
        try:
            elsewhere.profiles()
            reached = "reached"
        except (NotConnected, ServiceError) as exc:
            reached = exc.code
        journal.step("a session file that points off this machine is refused",
                     reached == "session_not_loopback", reason=reached)
    finally:
        try:
            service.disconnect_companion()
        except Exception:                                  # noqa: BLE001
            pass
        service.stop()
        journal.step("   workspace removed", True,
                     detail=redact(str(cleanup_scratch(scratch, keep=keep))))
        journal.write()
    return journal


def main() -> int:
    if sys.platform != "win32":
        print("This verification requires Windows.")
        return 2
    journal = run()
    passed = sum(1 for s in journal.steps if s["passed"])
    print(f"\n{passed}/{len(journal.steps)} observations PASS")
    print(f"evidence: {journal.path}")
    return 0 if journal.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
