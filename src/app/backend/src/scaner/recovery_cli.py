"""Administrator-facing backup recovery operations.

    python -m scaner.recovery_cli <command> [options]

Why this exists
---------------
REC-03 proved key recovery by calling ``backup.recover_keys()`` from a script.
That demonstrates the mechanism but not the *operation*: an administrator who
has lost a machine cannot call a Python function, and the restored application
cannot expose an HTTP endpoint for it because it will not start until the key
is already available. Recovery therefore has to happen before startup, from a
command the owner can actually run. This is that command.

The REC-04 entry gate also requires that recovery work in a fresh environment
with no access to the original workspace or DPAPI profile. ``provision-keys``
is what makes that true: it takes the keys out of the archive using the
recovery passphrase alone and installs them into the *restored* directory's own
DPAPI store, so the restored application starts with no key in its environment,
protected by the new machine's account rather than the lost one.

Commands
--------
``inspect``         What an archive holds. Filenames only with the passphrase.
``verify``         Recompute every hash; with ``--deep`` also decrypt.
``restore``        Preview, then (with ``--confirm``) restore to an empty dir.
``provision-keys`` Install the recovered keys into a restored directory.

No command touches the active workspace, and nothing is ever printed that
would disclose key material.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _fail(message: str) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    return 1


def _passphrase(args) -> str:
    """Read the passphrase without putting it in a command line.

    A passphrase passed as an argument is visible to every other process on
    the machine through the process list and is kept in the shell history, so
    the default is an interactive prompt and the environment variable is the
    documented non-interactive alternative.
    """
    if args.passphrase_env:
        value = os.environ.get(args.passphrase_env)
        if not value:
            raise SystemExit(_fail(
                f"environment variable {args.passphrase_env} is empty"))
        return value
    import getpass
    return getpass.getpass("Recovery passphrase: ")


def _report(payload: dict) -> int:
    print(json.dumps(payload, indent=2, default=str))
    return 0


def cmd_inspect(args) -> int:
    from scaner.modules.admin import backup

    return _report(backup.inspect_backup(
        Path(args.archive),
        passphrase=_passphrase(args) if args.with_contents else None))


def cmd_verify(args) -> int:
    from scaner.modules.admin import backup

    master_key = None
    db = None
    workspace_id = None
    if args.deep:
        # Deep verification compares decrypted plaintext against the hashes
        # the authoritative database records, so it needs both.
        from scaner.core.config import settings
        from scaner.core.crypto import get_master_key
        from scaner.db.session import SessionLocal
        master_key = get_master_key(settings)
        db = SessionLocal()
        workspace_id = args.workspace_id
        if not workspace_id:
            return _fail("--deep needs --workspace-id to know which records "
                         "are authoritative")
    try:
        report = backup.verify_backup(
            Path(args.archive), passphrase=_passphrase(args),
            db=db, workspace_id=workspace_id, master_key=master_key)
    finally:
        if db is not None:
            db.close()
    _report(report)
    # Exit non-zero when the archive is not trustworthy, so this is usable
    # from a scheduled check rather than only read by a human.
    return 0 if report["verified"] else 2


def cmd_restore(args) -> int:
    from scaner.core.config import settings
    from scaner.modules.admin import backup

    target = Path(args.target_dir)
    try:
        result = backup.restore_backup(
            Path(args.archive), target_dir=target,
            passphrase=_passphrase(args),
            active_data_dir=settings.data_dir,
            confirm=args.confirm,
            allow_incomplete=args.allow_incomplete)
    except backup.BackupError as exc:
        return _fail(f"[{exc.code}] {exc.message}")
    _report(result)
    if not args.confirm:
        print("\nPreview only; nothing was written. Re-run with --confirm to "
              "restore, then run `provision-keys` against the same target.",
              file=sys.stderr)
    return 0


def cmd_provision_keys(args) -> int:
    """Install an archive's recovered keys into a restored data directory.

    This is the step that makes a restored workspace usable on a machine that
    never had the original DPAPI profile.
    """
    from scaner.modules.admin import backup

    target = Path(args.target_dir).resolve()
    if not target.exists():
        return _fail(f"no such directory: {target}")
    if not (target / "scaner.db").exists():
        return _fail(f"{target} does not look like a restored workspace "
                     "(no scaner.db); restore first")

    try:
        keys = backup.recover_keys(Path(args.archive), _passphrase(args))
    except backup.BackupError as exc:
        return _fail(f"[{exc.code}] {exc.message}")

    # The keystore writes relative to the resolved data directory, so point it
    # at the restored one for the duration of this call only.
    previous = os.environ.get("SCANER_DATA_DIR")
    os.environ["SCANER_DATA_DIR"] = str(target)
    try:
        from scaner.core.crypto import OSKeystoreProvider
        provider = OSKeystoreProvider()
        if not provider.available():
            return _fail("the DPAPI keystore needs Windows; on other "
                         "platforms supply the keys through the environment")
        if not args.overwrite:
            for present, what in ((provider.has_stored_key(), "master key"),
                                  (provider.has_stored_db_key(), "database key")):
                if present:
                    return _fail(
                        f"{target} already has a stored {what}. Overwriting a "
                        "key can make existing ciphertext unreadable, so pass "
                        "--overwrite only if that is what you intend.")
        written = [provider.store_master_key(keys["master_key"])]
        if keys.get("db_key"):
            written.append(provider.store_db_key(keys["db_key"]))
    finally:
        if previous is None:
            os.environ.pop("SCANER_DATA_DIR", None)
        else:
            os.environ["SCANER_DATA_DIR"] = previous

    return _report({
        "target_dir": str(target),
        "master_key_installed": True,
        "database_key_installed": bool(keys.get("db_key")),
        # Paths, never values.
        "key_files": [os.path.basename(p) for p in written],
        "protection": "Windows DPAPI, current user account",
        "next_steps": [
            f"Set SCANER_DATA_DIR={target}",
            "Start the application; no key needs to be in the environment",
        ],
        "note": "Key material was installed into the restored directory's "
                "DPAPI store and was not written to the console, a log or an "
                "environment variable.",
    })


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scaner.recovery_cli",
        description=__doc__.split("Commands")[0].strip(),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--archive", required=True, help="path to the backup")
        p.add_argument("--passphrase-env", metavar="VAR",
                       help="read the recovery passphrase from this "
                            "environment variable instead of prompting. Never "
                            "pass a passphrase as an argument: arguments are "
                            "visible in the process list.")
        return p

    p = common(sub.add_parser("inspect", help="summarise an archive"))
    p.add_argument("--with-contents", action="store_true",
                   help="open the sealed metadata to list filenames "
                        "(requires the passphrase)")
    p.set_defaults(func=cmd_inspect)

    p = common(sub.add_parser("verify", help="verify an archive"))
    p.add_argument("--deep", action="store_true",
                   help="decrypt every object and compare its plaintext hash "
                        "with the database")
    p.add_argument("--workspace-id", help="required with --deep")
    p.set_defaults(func=cmd_verify)

    p = common(sub.add_parser("restore", help="restore into an empty dir"))
    p.add_argument("--target-dir", required=True)
    p.add_argument("--confirm", action="store_true",
                   help="actually write; without it this previews only")
    p.add_argument("--allow-incomplete", action="store_true",
                   help="restore an archive known to be missing objects")
    p.set_defaults(func=cmd_restore)

    p = common(sub.add_parser(
        "provision-keys",
        help="install recovered keys into a restored directory's DPAPI store"))
    p.add_argument("--target-dir", required=True)
    p.add_argument("--overwrite", action="store_true")
    p.set_defaults(func=cmd_provision_keys)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
