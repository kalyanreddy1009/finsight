"""Verify a backup, or restore it into an empty folder. The live database is never touched."""

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.backup.archive import DATABASE_NAME, DOCS_NAME, KEY_NAME, extract_archive
from app.backup.canary import check_database
from app.backup.documents import DocumentCounts, check_documents
from app.backup.encryption import Decryptor
from app.backup.errors import BackupError, os_reason


@dataclass(frozen=True)
class VerifyResult:
    created_at: str
    schema_version: str
    posted_entries: int
    documents: DocumentCounts


def _read_key(content: Path) -> bytes | None:
    path = content / KEY_NAME
    if not path.is_file():
        return None
    try:
        return bytes.fromhex(path.read_text(encoding="ascii"))
    except ValueError:
        raise BackupError("BAD_KEY_FILE", "The key file inside the backup is damaged.") from None


def _decrypt(decryptor: Decryptor, file: Path, archive: Path) -> None:
    try:
        decryptor(file, archive)
    except BackupError:
        raise
    except Exception as exc:  # the adapter is injected; its message may quote key material
        raise BackupError(
            "DECRYPTION_FAILED", "The backup could not be decrypted. Check the identity file."
        ) from exc


def _check_content(content: Path, manifest: dict) -> VerifyResult:
    database = content / DATABASE_NAME
    facts = check_database(database, manifest["schema_version"])
    if facts.posted_entries != manifest["posted_entry_count"]:
        raise BackupError("COUNT_MISMATCH", "The database in the backup does not match its manifest.")
    docs = content / DOCS_NAME
    included = sum(1 for _ in docs.glob("*/*.bin"))
    documents = check_documents(database, docs, docs, _read_key(content), included)
    created = str(manifest.get("created_at"))
    return VerifyResult(created, facts.schema_version, facts.posted_entries, documents)


@contextmanager
def _checked(file: Path, decryptor: Decryptor, work_parent: Path | None) -> Iterator[tuple]:
    """Decrypt, extract and check in a private folder; yields (content folder, result)."""
    if not file.is_file():
        raise BackupError("BACKUP_NOT_FOUND", "That backup file does not exist.")
    work = Path(tempfile.mkdtemp(dir=work_parent, prefix=".finsight-restore-"))
    try:
        archive, content = work / "backup.tar", work / "content"
        _decrypt(decryptor, file, archive)
        content.mkdir()
        manifest = extract_archive(archive, content)
        archive.unlink()
        yield content, _check_content(content, manifest)
    finally:
        shutil.rmtree(work)


def verify_backup(file: Path, decryptor: Decryptor) -> VerifyResult:
    try:
        with _checked(Path(file), decryptor, None) as (_, result):
            return result
    except OSError as exc:
        raise BackupError("FILE_ERROR", f"A file operation failed: {os_reason(exc)}") from exc


def _move_into(content: Path, target: Path) -> None:
    """Move the checked files into place, database last; undo on failure."""
    moved: list[Path] = []
    try:
        for name in (DOCS_NAME, KEY_NAME, DATABASE_NAME):
            if (content / name).exists():
                (content / name).rename(target / name)
                moved.append(target / name)
    except OSError:
        for path in moved:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        raise


def restore_backup(file: Path, decryptor: Decryptor, target_dir: Path) -> VerifyResult:
    """Check the backup, then write finsight.db, docs/ and master.key into a missing or empty folder."""
    target = Path(target_dir)
    try:
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise BackupError("TARGET_NOT_EMPTY", "Restore needs a new or empty folder.")
        created = not target.exists()
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            # The work folder is inside the target: same disk, and plaintext goes nowhere else.
            with _checked(Path(file), decryptor, target) as (content, result):
                if (content / KEY_NAME).is_file():
                    (content / KEY_NAME).chmod(0o600)
                _move_into(content, target)
        except BaseException:
            if created and not any(target.iterdir()):
                target.rmdir()
            raise
    except OSError as exc:
        raise BackupError("FILE_ERROR", f"A file operation failed: {os_reason(exc)}") from exc
    return result
