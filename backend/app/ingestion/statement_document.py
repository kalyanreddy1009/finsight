"""The original file behind a statement: where it is stored, and which transaction came from it."""

import sqlite3
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.ingestion.pdf_protocol import RowSpot

_DOCUMENT_SQL = (
    "SELECT storage_path, file_hash_sha256, statement_kind, statement_start_date, statement_end_date "
    "FROM statements WHERE id = ?"
)
_PRINTED_ROW_SQL = (
    "SELECT s.storage_path, s.file_hash_sha256, s.statement_kind, s.account_id, "
    "e.page_number, e.row_index, e.actual_running_balance_minor "
    "FROM import_errors e JOIN statements s ON s.id = e.statement_id "
    "WHERE e.id = ? AND s.id = ?"
)
_SOURCE_SQL = (
    "SELECT s.id, s.original_filename, s.statement_start_date, s.statement_end_date "
    "FROM transactions t "
    "JOIN journal_entries e ON e.id = t.journal_entry_id "
    "LEFT JOIN statements s ON s.id = e.source_statement_id "
    "WHERE t.id = ?"
)


@dataclass(frozen=True)
class StatementDocument:
    storage_path: str
    sha256_hex: str
    media_type: str
    # Built from the stored dates only. The user's file name never goes into a response header.
    download_name: str


class NoPrintedRowError(Exception):
    """The import error has no printed row to draw: not a bank PDF, or the row is not known."""


@dataclass(frozen=True)
class PrintedRow:
    storage_path: str
    sha256_hex: str
    account_id: str | None
    spot: RowSpot


def find_printed_row(conn: sqlite3.Connection, statement_id: str, error_id: str) -> PrintedRow | None:
    """The printed row of an import error of this statement; None when there is no such error."""
    row = conn.execute(_PRINTED_ROW_SQL, (error_id, statement_id)).fetchone()
    if row is None:
        return None
    if row["statement_kind"] != "BANK_PDF":
        raise NoPrintedRowError()
    if row["page_number"] is None or row["row_index"] is None or row["actual_running_balance_minor"] is None:
        raise NoPrintedRowError()
    spot = RowSpot(row["row_index"], row["page_number"], row["actual_running_balance_minor"])
    return PrintedRow(row["storage_path"], row["file_hash_sha256"], row["account_id"], spot)


def find_document(conn: sqlite3.Connection, statement_id: str) -> StatementDocument | None:
    """None when there is no such statement."""
    row = conn.execute(_DOCUMENT_SQL, (statement_id,)).fetchone()
    if row is None:
        return None
    is_csv = row["statement_kind"] == "CSV"
    start = date.fromisoformat(str(row["statement_start_date"])).isoformat()
    end = date.fromisoformat(str(row["statement_end_date"])).isoformat()
    return StatementDocument(
        storage_path=row["storage_path"],
        sha256_hex=row["file_hash_sha256"],
        media_type="text/csv; charset=utf-8" if is_csv else "application/pdf",
        download_name=f"statement-{start}-{end}.{'csv' if is_csv else 'pdf'}",
    )


def source_of_transaction(
    conn: sqlite3.Connection, transaction_id: str
) -> tuple[bool, dict[str, Any] | None]:
    """Whether the transaction exists, and the statement its journal entry came from, if any."""
    row = conn.execute(_SOURCE_SQL, (transaction_id,)).fetchone()
    if row is None:
        return False, None
    return True, None if row["id"] is None else dict(row)
