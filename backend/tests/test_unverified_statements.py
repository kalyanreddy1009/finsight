from dataclasses import replace
from datetime import date

import pytest

from app.database.migrate import MIGRATIONS_DIR
from app.finance.ledger_service import LedgerService
from app.ingestion.pipeline import get_review, update_row
from app.ingestion.statement_commit import commit_statement
from tests.ingestion_fakes import InMemoryDocumentStore, ingest, make_account, make_statement

D = date(2026, 3, 10)
MIGRATION = MIGRATIONS_DIR / "0019_unverified_statement_balances.sql"


@pytest.fixture
def account(conn):
    return make_account(conn)


@pytest.fixture
def store():
    return InMemoryDocumentStore()


def _without_closing_balance(parsed):
    """Drops the stated balance of the last row, as a CSV with a blank final balance cell does."""
    rows = parsed.rows[:-1] + (replace(parsed.rows[-1], stated_running_balance_minor=None),)
    return replace(parsed, rows=rows, closing_is_stated=False)


def _ingest(conn, account, store, parsed, content):
    return ingest(conn, account, parsed, store, content=content)


def test_statement_without_stated_closing_balance_is_unverified(conn, account, store):
    parsed = _without_closing_balance(make_statement([(D, "SALARY", 0, 500_000)]))
    result = _ingest(conn, account, store, parsed, b"unverified")

    review = get_review(conn, result.statement_id)

    assert review.statement["balance_source"] == "UNVERIFIED"
    assert review.statement["balance_note"] == (
        "This file does not state its closing balance, so FinSight could not check that every row is present."
    )


def test_statement_with_stated_closing_balance_is_statement(conn, account, store):
    parsed = make_statement([(D, "SALARY", 0, 500_000)])
    result = _ingest(conn, account, store, parsed, b"stated")

    review = get_review(conn, result.statement_id)

    assert review.statement["balance_source"] == "STATEMENT"
    assert review.statement["balance_note"] is None


def test_unverified_statement_commits_without_a_reconciled_snapshot(conn, account, store):
    parsed = _without_closing_balance(make_statement([(D, "SALARY", 0, 500_000)]))
    result = _ingest(conn, account, store, parsed, b"commit-unverified")
    for row in get_review(conn, result.statement_id).rows:
        if row["row_status"] == "PENDING_REVIEW":
            update_row(conn, row["id"], row_status="USER_APPROVED")

    outcome = commit_statement(conn, result.statement_id, idempotency_key="k-unverified")

    assert outcome.committed_count == 1
    assert outcome.snapshot_written is False
    assert conn.execute("SELECT COUNT(*) FROM account_balance_snapshots").fetchone()[0] == 0
    assert LedgerService(conn).verify_integrity().is_clean


def test_migration_marks_only_old_csv_statements_with_blank_last_balance(conn, account, store):
    blank = _without_closing_balance(make_statement([(D, "SALARY", 0, 500_000)]))
    stated = make_statement([(D, "RENT", 20_000, 0)], opening=600_000)
    old_blank = _ingest(conn, account, store, blank, b"old-blank").statement_id
    old_stated = _ingest(conn, account, store, stated, b"old-stated").statement_id
    old_pdf = _ingest(conn, account, store, blank, b"old-pdf").statement_id
    for statement_id in (old_blank, old_stated, old_pdf):
        conn.execute("UPDATE statements SET balance_source = 'STATEMENT' WHERE id = ?", (statement_id,))
    conn.execute("UPDATE statements SET statement_kind = 'BANK_PDF' WHERE id = ?", (old_pdf,))
    conn.commit()

    conn.executescript(MIGRATION.read_text(encoding="utf-8"))

    sources = dict(conn.execute("SELECT id, balance_source FROM statements").fetchall())
    assert sources == {old_blank: "UNVERIFIED", old_stated: "STATEMENT", old_pdf: "STATEMENT"}
