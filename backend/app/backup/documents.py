"""Copies the encrypted statement documents and proves that the referenced ones can be opened."""

import re
from dataclasses import dataclass
from pathlib import Path

from app.backup.canary import open_read_only
from app.backup.errors import BackupError
from app.ingestion.document_store import KEY_BYTES, DocumentStore, DocumentStoreError

DOCUMENT_PATH_RE = re.compile(r"(?P<shard>[0-9a-f]{2})/(?P=shard)[0-9a-f]{62}\.bin")


@dataclass(frozen=True)
class DocumentCounts:
    included: int
    referenced: int
    missing: int
    unreadable: int
    # False when there was no master key, so no document could be opened to prove it.
    checked: bool


def copy_documents(docs_dir: Path, target_dir: Path) -> int:
    """Copy every stored document as it is (still encrypted); returns how many were copied.

    A source file that cannot be read is skipped; check_documents then counts it if it is referenced.
    """
    copied = 0
    for source in sorted(docs_dir.glob("*/*.bin")):
        relative = source.relative_to(docs_dir).as_posix()
        if not DOCUMENT_PATH_RE.fullmatch(relative) or source.is_symlink():
            continue
        try:
            content = source.read_bytes()
        except OSError:
            continue
        target = target_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        copied += 1
    return copied


def require_documents_folder(database: Path, docs_dir: Path) -> None:
    """Refuse when the database refers to documents but their folder is not there at all."""
    if docs_dir.is_dir():
        return
    with open_read_only(database) as conn:
        if conn.execute("SELECT 1 FROM statements LIMIT 1").fetchone() is not None:
            raise BackupError(
                "DOCS_DIR_MISSING", "The documents folder was not found. Check FINSIGHT_DOCS_DIR."
            )


def check_documents(
    database: Path, copied_dir: Path, source_dir: Path, master_key: bytes | None, included: int
) -> DocumentCounts:
    """Count the documents the database refers to that are absent or cannot be opened."""
    with open_read_only(database) as conn:
        rows = conn.execute("SELECT storage_path, file_hash_sha256 FROM statements").fetchall()
    usable_key = master_key is not None and len(master_key) == KEY_BYTES
    store = DocumentStore(copied_dir, master_key) if usable_key else None
    missing = unreadable = 0
    for relative, sha256_hex in rows:
        if not (copied_dir / relative).is_file():
            if (source_dir / relative).exists():
                unreadable += 1
            else:
                missing += 1
        elif store is not None:
            try:
                store.load(relative, sha256_hex)
            except (DocumentStoreError, ValueError):
                unreadable += 1
    return DocumentCounts(included, len(rows), missing, unreadable, store is not None)
