"""Command line: python -m app.backup create | verify | restore | status | keygen."""

import argparse
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from app.backup.documents import DocumentCounts
from app.backup.encryption import Encryption, age_encryption, generate_identity
from app.backup.errors import BackupError
from app.backup.folder import latest_backup
from app.backup.restore import restore_backup, verify_backup
from app.backup.service import Clock, create_backup, utc_now
from app.core.config import Settings, get_settings

EncryptionFactory = Callable[[str | None, Path | None], Encryption]
_USAGE = (
    "python -m app.backup create | verify <file> --identity <key file> | "
    "restore <file> <target> --identity <key file> | status | keygen <identity file>"
)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse would echo what was typed, which could be a pasted private key.
        raise BackupError("USAGE", f"The command was not understood. Usage: {self.usage}")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m app.backup", usage=_USAGE, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in ("create", "verify", "restore", "status", "keygen"):
        command = commands.add_parser(name, usage=_USAGE, allow_abbrev=False)
        if name in ("verify", "restore"):
            command.add_argument("file", type=Path)
            command.add_argument("--identity", type=Path, required=True, help="file with the private key")
        if name == "restore":
            command.add_argument("target", type=Path)
        if name == "keygen":
            command.add_argument("identity_file", type=Path)
    return parser


def _describe(documents: DocumentCounts) -> str:
    text = (
        f"Documents: {documents.included} included, {documents.missing} missing, "
        f"{documents.unreadable} unreadable."
    )
    if not documents.checked:
        text += " They were not opened because there is no master key."
    return text


def _keygen(path: Path, clock: Clock) -> int:
    public = generate_identity(path, clock())
    print(public)
    print("Keep the identity file somewhere away from this computer: without it no backup can be opened.")
    return 0


def _create(settings: Settings, factory: EncryptionFactory, clock: Clock) -> int:
    result = create_backup(settings, factory(settings.backup_recipient, None).encrypt, clock)
    print(f"Backup {result.name} was saved ({result.size_bytes} bytes).")
    print(_describe(result.documents))
    if not result.master_key_included:
        print("No master key is configured, so the backup does not contain one.")
    for problem in (*result.warnings, *result.retention_errors):
        print(problem)
    if result.copy_error is not None:
        print(f"The second copy failed. {result.copy_error}")
        return 1
    return 0


def _status(settings: Settings, clock: Clock) -> int:
    if not settings.backup_dir:
        raise BackupError("BACKUP_DIR_MISSING", "Set FINSIGHT_BACKUP_DIR to the folder for backups.")
    latest = latest_backup(settings, clock())
    if latest is None:
        print("There is no backup yet.")
    else:
        when = latest.created_at.strftime("%Y-%m-%d %H:%M")
        print(f"Latest backup: {latest.name}, {when} UTC, {latest.size_bytes} bytes.")
    return 0


def _check_or_restore(args: argparse.Namespace, factory: EncryptionFactory) -> int:
    if not args.identity.is_file():
        raise BackupError("IDENTITY_NOT_FOUND", "--identity must be the path of the private key file.")
    decryptor = factory(None, args.identity).decrypt
    if args.command == "verify":
        result = verify_backup(args.file, decryptor)
        print(f"The backup is good: {result.posted_entries} posted entries.")
    else:
        result = restore_backup(args.file, decryptor, args.target)
        print(f"The backup was restored: {result.posted_entries} posted entries.")
    print(_describe(result.documents))
    return 0


def main(
    argv: list[str] | None = None,
    settings: Settings | None = None,
    factory: EncryptionFactory = age_encryption,
    clock: Clock = utc_now,
) -> int:
    try:
        args = _parser().parse_args(argv)
        # keygen, verify and restore must work even when the app's settings are broken or absent.
        if args.command == "keygen":
            return _keygen(args.identity_file, clock)
        if args.command in ("verify", "restore"):
            return _check_or_restore(args, factory)
        settings = settings or get_settings()
        if args.command == "create":
            return _create(settings, factory, clock)
        return _status(settings, clock)
    except BackupError as exc:
        print(exc.message)
    except ValidationError as exc:
        names = ", ".join(str(error["loc"][0]) for error in exc.errors() if error["loc"])
        print(f"The settings are not valid. Check: {names}.")
    return 1
