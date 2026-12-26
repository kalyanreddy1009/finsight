"""create_backup: snapshot, canary, archive, encrypt, record, then apply retention."""

import json
import logging
import shutil
import sqlite3
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from app.backup.archive import DATABASE_NAME, DOCS_NAME, KEY_NAME, file_sha256, write_archive
from app.backup.canary import DatabaseFacts, check_database, schema_version
from app.backup.documents import (
    DocumentCounts,
    check_documents,
    copy_documents,
    require_documents_folder,
)
from app.backup.encryption import Encryptor
from app.backup.errors import BackupError, os_reason
from app.backup.folder import backup_name, copy_verified, publish, remove_stale_partials
from app.backup.lock import backup_lock
from app.backup.retention import Quality, apply_retention
from app.core.config import Settings
from app.database.session import connect, transaction
from app.ingestion.document_store import KEY_BYTES

Clock = Callable[[], datetime]
_log = logging.getLogger(__name__)
_STAGING_WARNING = (
    "A temporary folder with unencrypted backup data could not be removed. It is beside the database; "
    "delete it by hand."
)
_NOTES_WARNING = "The notes about this backup could not be recorded, so they will be gone after a restart."


@dataclass(frozen=True)
class BackupResult:
    name: str
    size_bytes: int
    sha256: str
    posted_entries: int
    documents: DocumentCounts
    master_key_included: bool
    # None when no second folder is configured or the copy succeeded.
    copy_error: str | None
    retention_errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class RecordedRun:
    """What the audit log says about the last backup, made by any process."""

    name: str
    second_copy_failed: bool
    missing_documents: int
    notes: tuple[str, ...]


def utc_now() -> datetime:
    return datetime.now(UTC)


def backup_dir_missing() -> BackupError:
    return BackupError("BACKUP_DIR_MISSING", "Set FINSIGHT_BACKUP_DIR to the folder for backups.")


def _dir_not_found() -> BackupError:
    return BackupError(
        "BACKUP_DIR_NOT_FOUND", "The backup folder does not exist. Create it or connect the disk."
    )


def _holds_database(folder: str, database: Path) -> bool:
    """Falls back to comparing the paths as written when the disk cannot be asked."""
    try:
        resolved = Path(folder).resolve()
    except (OSError, RuntimeError):
        resolved = Path(folder).absolute()
    return database.parent.is_relative_to(resolved)


def _database_path(settings: Settings) -> Path:
    if settings.db_driver == "sqlcipher":
        raise BackupError("SQLCIPHER_NOT_SUPPORTED", "Backups do not support SQLCipher databases yet.")
    if not settings.backup_dir:
        raise backup_dir_missing()
    database = Path(settings.db_path).resolve()
    if not database.is_file():
        raise BackupError("DATABASE_MISSING", "The database file was not found. Check FINSIGHT_DB_PATH.")
    for folder in (settings.backup_dir, settings.backup_copy_dir):
        if folder and _holds_database(folder, database):
            raise BackupError(
                "BACKUP_DIR_UNSAFE", "A backup folder must not contain the database. Choose another one."
            )
    try:
        found = Path(settings.backup_dir).is_dir()
    except OSError:
        raise _dir_not_found() from None
    if not found:
        raise _dir_not_found()
    return database


def _master_key(settings: Settings) -> bytes | None:
    if settings.master_key is None or not settings.master_key.get_secret_value():
        return None
    try:
        key = bytes.fromhex(settings.master_key.get_secret_value())
    except ValueError:
        key = b""
    if len(key) != KEY_BYTES:
        # Not chained: the parsing error could quote part of the key.
        raise BackupError("MASTER_KEY_INVALID", "FINSIGHT_MASTER_KEY must be 64 hex characters.")
    return key


def _remove_staging(folder: Path, warnings: list[str]) -> None:
    """Best effort: a stuck folder must not fail a saved backup, hide an error or block later runs."""
    try:
        shutil.rmtree(folder)
    except OSError as exc:
        _log.warning("%s (%s)", _STAGING_WARNING, os_reason(exc))
        warnings.append(_STAGING_WARNING)


@contextmanager
def _staging(database: Path, warnings: list[str]) -> Iterator[Path]:
    """A private folder beside the database, removed afterwards. Call only while holding the lock."""
    prefix = f".{database.name}.backup-staging-"
    for leftover in database.parent.iterdir():  # from a run that was killed
        if leftover.name.startswith(prefix) and leftover.is_dir() and not leftover.is_symlink():
            _remove_staging(leftover, warnings)
    staging = Path(tempfile.mkdtemp(dir=database.parent, prefix=prefix))
    try:
        yield staging
    finally:
        _remove_staging(staging, warnings)


def snapshot_database(database: Path, target: Path) -> str:
    """VACUUM INTO a consistent copy (WAL included); returns the live schema version."""
    with closing(connect(database)) as conn:
        conn.execute("VACUUM INTO ?", (str(target),))
        return schema_version(conn)


def _build_archive(
    settings: Settings, database: Path, staging: Path, created: datetime
) -> tuple[Path, DatabaseFacts, DocumentCounts]:
    master_key = _master_key(settings)
    content = staging / "content"
    content.mkdir()
    snapshot = content / DATABASE_NAME
    live_version = snapshot_database(database, snapshot)
    docs_dir = Path(settings.docs_dir)
    included = copy_documents(docs_dir, content / DOCS_NAME)
    facts = check_database(snapshot, live_version)
    require_documents_folder(snapshot, docs_dir)
    documents = check_documents(snapshot, content / DOCS_NAME, docs_dir, master_key, included)
    if master_key is not None:
        (content / KEY_NAME).write_text(master_key.hex(), encoding="ascii")
    details = {
        "created_at": created.astimezone(UTC).isoformat(),
        "schema_version": facts.schema_version,
        "posted_entry_count": facts.posted_entries,
        "documents": asdict(documents),
    }
    archive = staging / "backup.tar"
    write_archive(content, archive, details)
    return archive, facts, documents


def _encrypt(encryptor: Encryptor, archive: Path, target: Path) -> None:
    try:
        encryptor(archive, target)
    except BackupError:
        raise
    except Exception:  # the adapter is injected; its message may quote key material
        raise BackupError("ENCRYPTION_FAILED", "Encryption failed, so no backup was saved.") from None


def _second_copy(settings: Settings, backup: Path, digest: str) -> str | None:
    if not settings.backup_copy_dir:
        return None
    try:
        copy_verified(backup, Path(settings.backup_copy_dir), digest)
    except BackupError as exc:
        return exc.message
    except OSError as exc:
        return f"The second copy could not be written: {os_reason(exc)}"
    return None


def _record(database: Path, result: BackupResult) -> None:
    metadata = {
        "name": result.name,
        "size_bytes": result.size_bytes,
        "sha256": result.sha256,
        "posted_entries": result.posted_entries,
        "documents": asdict(result.documents),
        "master_key_included": result.master_key_included,
        "second_copy_failed": result.copy_error is not None,
    }
    try:
        with closing(connect(database)) as conn, transaction(conn):
            conn.execute(
                "INSERT INTO audit_events (id, event_type, target_object_type, target_object_id, "
                "metadata_json) VALUES (?, 'BACKUP_CREATED', 'backup', ?, ?)",
                (str(uuid.uuid4()), result.name, json.dumps(metadata, sort_keys=True)),
            )
    except sqlite3.Error as exc:
        raise BackupError(
            "AUDIT_FAILED", f"{result.name} was saved but could not be recorded in the audit log."
        ) from exc


def _record_notes(database: Path, name: str, notes: tuple[str, ...]) -> tuple[str, ...]:
    """Keep the notes for the status after a restart. The backup is saved, so failing only warns."""
    if not notes:
        return ()
    try:
        with closing(connect(database)) as conn, transaction(conn):
            conn.execute(
                "INSERT INTO audit_events (id, event_type, target_object_type, target_object_id, "
                "metadata_json) VALUES (?, 'BACKUP_CREATED', 'backup_notes', ?, ?)",
                (str(uuid.uuid4()), name, json.dumps({"notes": list(notes)})),
            )
    except sqlite3.Error:
        _log.warning(_NOTES_WARNING)
        return (_NOTES_WARNING,)
    return ()


def _read_last_run(conn: sqlite3.Connection) -> RecordedRun | None:
    row = conn.execute(
        "SELECT target_object_id, metadata_json FROM audit_events WHERE event_type = 'BACKUP_CREATED' "
        "AND target_object_type = 'backup' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    noted = conn.execute(
        "SELECT metadata_json FROM audit_events WHERE event_type = 'BACKUP_CREATED' "
        "AND target_object_type = 'backup_notes' AND target_object_id = ? ORDER BY rowid DESC LIMIT 1",
        (row[0],),
    ).fetchone()
    data = json.loads(row[1])
    notes = () if noted is None else tuple(str(note) for note in json.loads(noted[0])["notes"])
    return RecordedRun(row[0], bool(data["second_copy_failed"]), int(data["documents"]["missing"]), notes)


def last_recorded_run(settings: Settings) -> RecordedRun | None:
    """None when there is no usable row or the database cannot be read."""
    database = Path(settings.db_path)
    try:
        # Connecting to a missing file would create an empty database.
        if settings.db_driver == "sqlcipher" or not database.is_file():
            return None
        with closing(connect(database)) as conn:
            return _read_last_run(conn)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        _log.warning("The last backup could not be read from the audit log (%s).", type(exc).__name__)
        return None


def _retain(settings: Settings, database: Path, result: BackupResult) -> tuple[str, ...]:
    folders = [Path(settings.backup_dir)]
    if settings.backup_copy_dir and result.copy_error is None:
        folders.append(Path(settings.backup_copy_dir))
    quality = Quality(
        result.posted_entries,
        result.documents.missing,
        result.documents.unreadable,
        result.master_key_included,
    )
    return apply_retention(folders, settings.backup_keep, result.name, quality, database)


def _run(settings: Settings, database: Path, encryptor: Encryptor, created: datetime) -> BackupResult:
    warnings: list[str] = []
    for folder in (settings.backup_dir, settings.backup_copy_dir):
        if folder:
            warnings.extend(remove_stale_partials(Path(folder), created))
    with _staging(database, warnings) as staging:
        archive, facts, documents = _build_archive(settings, database, staging, created)
        backup = publish(
            Path(settings.backup_dir),
            backup_name(created),
            lambda target: _encrypt(encryptor, archive, target),
        )
    digest = file_sha256(backup)
    result = BackupResult(
        name=backup.name,
        size_bytes=backup.stat().st_size,
        sha256=digest,
        posted_entries=facts.posted_entries,
        documents=documents,
        master_key_included=_master_key(settings) is not None,
        copy_error=_second_copy(settings, backup, digest),
    )
    _record(database, result)
    problems = _retain(settings, database, result)
    unrecorded = _record_notes(database, result.name, (*warnings, *problems))
    return replace(result, retention_errors=problems, warnings=(*warnings, *unrecorded))


def create_backup(settings: Settings, encryptor: Encryptor, clock: Clock = utc_now) -> BackupResult:
    """Write one proven, encrypted backup. Raises BackupError and writes none if any check fails."""
    database = _database_path(settings)
    try:
        with backup_lock(database.with_name(f"{database.name}.backup.lock")):
            return _run(settings, database, encryptor, clock())
    except OSError as exc:
        raise BackupError("FILE_ERROR", f"A file operation failed: {os_reason(exc)}") from None
    except sqlite3.Error as exc:
        raise BackupError("DATABASE_ERROR", "The database could not be read. It may be damaged.") from exc
