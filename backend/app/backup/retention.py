"""Which old backups may be pruned. Keeping too many is safe; deleting a good one is not."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from app.backup.errors import os_reason
from app.backup.folder import list_backups
from app.database.session import connect

_WORSE = (
    "Old backups were kept: this backup holds less than an earlier one (fewer entries, more missing or "
    "unreadable documents, or no master key). Check the database, documents folder and master key. "
    "Once you have checked, move the older backups to another folder."
)
_UNKNOWN = (
    "Old backups were kept: some were not recorded by this database. Move or delete them by hand if they "
    "are no longer needed."
)


@dataclass(frozen=True)
class Quality:
    posted_entries: int
    missing: int
    unreadable: int
    # None for audit rows written before this was recorded.
    master_key_included: bool | None

    def is_worse_than(self, other: "Quality") -> bool:
        return (
            self.posted_entries < other.posted_entries
            or self.missing > other.missing
            or self.unreadable > other.unreadable
            or (other.master_key_included is True and not self.master_key_included)
        )


def _quality(metadata_json: str) -> Quality | None:
    try:
        data = json.loads(metadata_json)
        documents = data["documents"]
        return Quality(
            int(data["posted_entries"]),
            int(documents["missing"]),
            int(documents["unreadable"]),
            data.get("master_key_included"),
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None  # an unusable row counts as no row, which keeps the backup


def _recorded(database: Path) -> dict[str, Quality]:
    with closing(connect(database)) as conn:
        rows = conn.execute(
            "SELECT target_object_id, metadata_json FROM audit_events "
            "WHERE event_type = 'BACKUP_CREATED' AND target_object_type = 'backup'"
        ).fetchall()
    return {name: quality for name, text in rows if (quality := _quality(text)) is not None}


def deletable(folder: Path, keep: int, current: str) -> list[Path]:
    """Backups beyond the newest `keep`, counting only those stamped up to `current`; never `current`."""
    ranked = [path for path in list_backups(folder) if path.name <= current]
    return [path for path in ranked[keep:] if path.name != current]


def _later_notes(present: set[str], current: str) -> list[str]:
    later = sorted(name for name in present if name > current)
    if not later:
        return []
    return [f"Backups dated after this one were left alone, so check the clock: {', '.join(later)}"]


def _delete(paths: list[Path]) -> list[str]:
    problems = []
    for path in paths:
        try:
            path.unlink()
        except OSError as exc:
            problems.append(f"Old backup {path.name} could not be removed: {os_reason(exc)}")
    return problems


def apply_retention(
    folders: list[Path], keep: int, current: str, quality: Quality, database: Path
) -> tuple[str, ...]:
    """Prune every folder, or none if the new backup is worse or an old one is unrecorded."""
    try:
        present = {path.name for folder in folders for path in list_backups(folder)}
        doomed = [path for folder in folders for path in deletable(folder, keep, current)]
        recorded = _recorded(database)
    except OSError as exc:
        return (f"Old backups were kept because they could not be listed: {os_reason(exc)}",)
    except sqlite3.Error:
        return ("Old backups were kept because the audit log could not be read.",)
    notes = _later_notes(present, current)
    others = present - {current}
    if any(quality.is_worse_than(recorded[name]) for name in others if name in recorded):
        return (*notes, _WORSE)
    if any(path.name not in recorded for path in doomed):
        return (*notes, _UNKNOWN)
    return (*notes, *_delete(doomed))
