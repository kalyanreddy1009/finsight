"""Backup folders: file names, durable publishing, retention and status."""

import os
import re
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.backup.archive import file_sha256
from app.backup.errors import BackupError, os_reason
from app.core.config import Settings

NAME_RE = re.compile(r"finsight-(\d{8}T\d{6}Z)\.tar\.age")
_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"
# Exactly the temporary names publish() makes.
_PARTIAL_RE = re.compile(rf"\.{NAME_RE.pattern}\.[0-9a-f]{{32}}\.partial")
_PARTIAL_MAX_AGE = timedelta(days=1)
# A file dated further ahead than this was made while the clock was wrong, so it does not count.
CLOCK_TOLERANCE = timedelta(minutes=5)


@dataclass(frozen=True)
class BackupInfo:
    name: str
    created_at: datetime
    size_bytes: int


def backup_name(moment: datetime) -> str:
    return f"finsight-{moment.astimezone(UTC).strftime(_STAMP_FORMAT)}.tar.age"


def _sync(path: Path) -> None:
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _sync_directory(directory: Path) -> None:
    if os.name == "nt":  # Windows cannot open a directory to flush it.
        return
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish(folder: Path, name: str, write: Callable[[Path], None]) -> Path:
    """Have write() fill a temporary file, flush it, then give it its final name atomically."""
    if not folder.is_dir():  # never create it: an unplugged disk would silently become a local folder
        raise BackupError(
            "BACKUP_DIR_NOT_FOUND", "The backup folder does not exist. Create it or connect the disk."
        )
    target = folder / name
    if target.exists():
        raise BackupError("BACKUP_EXISTS", f"{name} already exists. Wait a second and try again.")
    temporary = folder / f".{name}.{uuid.uuid4().hex}.partial"
    try:
        write(temporary)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise BackupError("ENCRYPTION_FAILED", "Encryption produced no data, so nothing was saved.")
        _sync(temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    _sync_directory(folder)
    return target


def copy_verified(source: Path, folder: Path, sha256_hex: str) -> None:
    """Publish a copy of an encrypted backup in a second folder, comparing SHA-256 first."""

    def write(temporary: Path) -> None:
        shutil.copyfile(source, temporary)
        if file_sha256(temporary) != sha256_hex:
            raise BackupError("COPY_MISMATCH", "The second copy does not match the first.")

    publish(folder, source.name, write)


def list_backups(folder: Path) -> list[Path]:
    """Real backup files only, newest first. Anything else in the folder is ignored."""
    found = [
        path
        for path in folder.iterdir()
        if NAME_RE.fullmatch(path.name) and path.is_file() and not path.is_symlink()
    ]
    return sorted(found, key=lambda path: path.name, reverse=True)


def remove_stale_partials(folder: Path, now: datetime) -> tuple[str, ...]:
    """Remove our own day-old temporary files left by killed runs. Call only while holding the lock."""
    try:
        if not folder.is_dir():
            return ()
        for path in folder.iterdir():
            if not _PARTIAL_RE.fullmatch(path.name) or path.is_symlink() or not path.is_file():
                continue
            if now.timestamp() - path.stat().st_mtime > _PARTIAL_MAX_AGE.total_seconds():
                path.unlink()
    except OSError as exc:
        return (f"Old temporary backup files could not be removed: {os_reason(exc)}",)
    return ()


def latest_backup(settings: Settings, now: datetime | None = None) -> BackupInfo | None:
    """The newest backup in backup_dir, or None. Stamps well after `now` are ignored."""
    latest_allowed = (now or datetime.now(UTC)) + CLOCK_TOLERANCE
    if not settings.backup_dir or not Path(settings.backup_dir).is_dir():
        return None
    try:
        for path in list_backups(Path(settings.backup_dir)):
            stamp = NAME_RE.fullmatch(path.name).group(1)
            try:
                created = datetime.strptime(stamp, _STAMP_FORMAT).replace(tzinfo=UTC)
            except ValueError:  # digits that are not a real date: not one of our files
                continue
            if created > latest_allowed:
                continue
            return BackupInfo(path.name, created, path.stat().st_size)
    except OSError as exc:
        reason = os_reason(exc)
        raise BackupError("FOLDER_UNREADABLE", f"The backup folder cannot be read: {reason}") from None
    return None
