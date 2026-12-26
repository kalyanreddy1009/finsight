"""Checks that prove a database snapshot is usable, always on a read-only connection."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.backup.errors import BackupError

# journal_lines.signed_amount_minor: positive is debit, negative is credit, so an entry sums to zero.
_UNBALANCED_SQL = (
    "SELECT COUNT(*) FROM (SELECT e.id FROM journal_entries e "
    "JOIN journal_lines l ON l.journal_entry_id = e.id WHERE e.status = 'POSTED' "
    "GROUP BY e.id HAVING SUM(l.signed_amount_minor) != 0)"
)


@dataclass(frozen=True)
class DatabaseFacts:
    schema_version: str
    posted_entries: int


@contextmanager
def open_read_only(path: Path) -> Iterator[sqlite3.Connection]:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
        yield conn


def schema_version(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    if row[0] is None:
        raise BackupError("SCHEMA_MISSING", "The database has no schema version. Run the migrations first.")
    return row[0]


def check_database(path: Path, expected_version: str) -> DatabaseFacts:
    """Integrity, foreign keys, balanced ledger and schema version; raises BackupError on any fault."""
    try:
        with open_read_only(path) as conn:
            if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
                raise BackupError("INTEGRITY_FAILED", "The database is damaged (integrity check failed).")
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise BackupError("FOREIGN_KEY_FAILED", "The database has records that point to nothing.")
            if (unbalanced := conn.execute(_UNBALANCED_SQL).fetchone()[0]) > 0:
                raise BackupError(
                    "LEDGER_UNBALANCED", f"{unbalanced} posted journal entries do not sum to zero."
                )
            if (version := schema_version(conn)) != expected_version:
                raise BackupError(
                    "SCHEMA_MISMATCH", f"Schema version is {version} but {expected_version} was expected."
                )
            posted = conn.execute("SELECT COUNT(*) FROM journal_entries WHERE status = 'POSTED'")
            return DatabaseFacts(version, posted.fetchone()[0])
    except sqlite3.Error as exc:
        raise BackupError("INTEGRITY_FAILED", "The database is damaged and cannot be read.") from exc
