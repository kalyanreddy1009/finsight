"""The tar archive inside a backup: its manifest, and strict extraction."""

import hashlib
import json
import tarfile
from pathlib import Path
from typing import Any

from app.backup.documents import DOCUMENT_PATH_RE
from app.backup.errors import BackupError

FORMAT_VERSION = 1
DATABASE_NAME = "finsight.db"
KEY_NAME = "master.key"
MANIFEST_NAME = "manifest.json"
DOCS_NAME = "docs"
MAX_MEMBERS = 100_000
MAX_TOTAL_BYTES = 20 * 1024**3
MAX_MANIFEST_BYTES = 32 * 1024**2
_CHUNK_BYTES = 1024 * 1024


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _is_allowed_name(name: str) -> bool:
    if name in (DATABASE_NAME, KEY_NAME, MANIFEST_NAME):
        return True
    prefix = f"{DOCS_NAME}/"
    return name.startswith(prefix) and DOCUMENT_PATH_RE.fullmatch(name[len(prefix) :]) is not None


def _require_within_limits(source_dir: Path, names: list[str]) -> None:
    """Never write a backup that extraction would refuse."""
    sizes = [(source_dir / name).stat().st_size for name in names]
    if (
        len(names) > MAX_MEMBERS
        or sum(sizes) > MAX_TOTAL_BYTES
        or (source_dir / MANIFEST_NAME).stat().st_size > MAX_MANIFEST_BYTES
    ):
        raise BackupError("BACKUP_TOO_LARGE", "The data is larger than a backup can hold.")


def write_archive(source_dir: Path, archive: Path, details: dict[str, Any]) -> None:
    """Write manifest.json (details plus a hash of every member) and tar it with the members."""
    members = sorted(
        path.relative_to(source_dir).as_posix() for path in source_dir.rglob("*") if path.is_file()
    )
    listing = {
        name: {"sha256": file_sha256(source_dir / name), "size": (source_dir / name).stat().st_size}
        for name in members
    }
    manifest = {"format_version": FORMAT_VERSION, **details, "members": listing}
    (source_dir / MANIFEST_NAME).write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
    _require_within_limits(source_dir, [MANIFEST_NAME, *members])
    with tarfile.open(archive, "w") as tar:
        for name in [MANIFEST_NAME, *members]:
            tar.add(source_dir / name, arcname=name, recursive=False)


def _read_headers(tar: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    """Refuse anything but plain files with expected names, within the count and size limits."""
    found: dict[str, tarfile.TarInfo] = {}
    total = 0
    for member in tar:
        total += member.size
        if not member.isreg() or not _is_allowed_name(member.name) or member.name in found:
            raise BackupError("UNSAFE_ARCHIVE", "The backup contains an entry that is not allowed.")
        found[member.name] = member
        if len(found) > MAX_MEMBERS or total > MAX_TOTAL_BYTES:
            raise BackupError("UNSAFE_ARCHIVE", "The backup is larger than the allowed limits.")
    return found


def _read_manifest(tar: tarfile.TarFile, headers: dict[str, tarfile.TarInfo]) -> dict[str, Any]:
    header = headers.get(MANIFEST_NAME)
    if header is None or header.size > MAX_MANIFEST_BYTES:
        raise BackupError("BAD_MANIFEST", "The backup has no usable manifest.")
    try:
        manifest = json.loads(tar.extractfile(header).read())
        valid = (
            manifest["format_version"] == FORMAT_VERSION
            and isinstance(manifest["schema_version"], str)
            and isinstance(manifest["posted_entry_count"], int)
            and all(isinstance(entry["sha256"], str) for entry in manifest["members"].values())
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BackupError("BAD_MANIFEST", "The backup manifest cannot be read.") from exc
    if not valid:
        raise BackupError("BAD_MANIFEST", "The backup manifest is not in a supported format.")
    return manifest


def _extract_member(tar: tarfile.TarFile, header: tarfile.TarInfo, target: Path) -> str:
    """Write one member to a new file and return the SHA-256 of what was written."""
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tar.extractfile(header) as source, target.open("xb") as output:
        while chunk := source.read(_CHUNK_BYTES):
            digest.update(chunk)
            output.write(chunk)
    return digest.hexdigest()


def extract_archive(archive: Path, target_dir: Path) -> dict[str, Any]:
    """Extract into an empty private folder; every member must match the manifest. Returns it."""
    try:
        with tarfile.open(archive, "r:") as tar:
            headers = _read_headers(tar)
            manifest = _read_manifest(tar, headers)
            listed = manifest["members"]
            if set(headers) != {*listed, MANIFEST_NAME} or DATABASE_NAME not in listed:
                raise BackupError("UNSAFE_ARCHIVE", "The backup contents do not match its manifest.")
            for name, expected in listed.items():
                digest = _extract_member(tar, headers[name], target_dir / name)
                if digest != expected["sha256"] or headers[name].size != expected.get("size"):
                    raise BackupError("HASH_MISMATCH", "A file in the backup is damaged or was changed.")
    except tarfile.TarError as exc:
        raise BackupError("BAD_ARCHIVE", "The backup file is damaged and cannot be opened.") from exc
    return manifest
