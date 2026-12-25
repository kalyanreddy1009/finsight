"""Discarding an uploaded statement that was never committed, so its file can be uploaded again."""

import json
import logging
import sqlite3
import uuid

from app.database.session import transaction
from app.ingestion.document_store import DocumentStore, DocumentStoreError
from app.ingestion.pipeline import StatementNotFoundError

_log = logging.getLogger("finsight.ingestion")
_DISCARDABLE_STATUSES = ("REVIEW_REQUIRED", "FAILED")
_NOT_DISCARDABLE = "Only a statement that has not been committed can be discarded."


class StatementNotDiscardableError(Exception):
    """The statement was committed, or ledger entries or transactions came from it."""


def discard_statement(conn: sqlite3.Connection, statement_id: str, *, document_store: DocumentStore) -> None:
    """Deletes an uncommitted statement and its stored file; the account it used is kept."""
    with transaction(conn):
        stmt = conn.execute(
            "SELECT processing_status, storage_path, statement_kind, (SELECT COUNT(*) FROM statement_rows r "
            "WHERE r.statement_id = s.id) AS row_count FROM statements s WHERE id = ?",
            (statement_id,),
        ).fetchone()
        if stmt is None:
            raise StatementNotFoundError("Unknown statement.")
        if stmt["processing_status"] not in _DISCARDABLE_STATUSES or _has_ledger_entries(conn, statement_id):
            raise StatementNotDiscardableError(_NOT_DISCARDABLE)
        storage_path = stmt["storage_path"]
        conn.execute("DELETE FROM statements WHERE id = ?", (statement_id,))
        _audit(conn, statement_id, {"rows": stmt["row_count"], "kind": stmt["statement_kind"]})
    # The database no longer refers to the file, so a failure here leaves only an orphaned file.
    try:
        document_store.delete(storage_path)
    except (DocumentStoreError, ValueError):
        _log.warning("Could not remove the file of discarded statement %s", statement_id)


def _audit(conn: sqlite3.Connection, statement_id: str, metadata: dict[str, str | int]) -> None:
    conn.execute(
        "INSERT INTO audit_events (id, event_type, target_object_type, target_object_id, metadata_json) "
        "VALUES (?, 'STATEMENT_DISCARDED', 'statement', ?, ?)",
        (str(uuid.uuid4()), statement_id, json.dumps(metadata, sort_keys=True)),
    )


def _has_ledger_entries(conn: sqlite3.Connection, statement_id: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM transactions WHERE statement_id = ? "
            "UNION ALL SELECT 1 FROM journal_entries WHERE source_statement_id = ? "
            "UNION ALL SELECT 1 FROM statement_rows WHERE statement_id = ? "
            "AND committed_transaction_id IS NOT NULL LIMIT 1",
            (statement_id, statement_id, statement_id),
        ).fetchone()
        is not None
    )
