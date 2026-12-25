"""Statements read from a scan: rows always need the owner's approval, and a scan never sets the layout."""

import uuid
from dataclasses import replace
from datetime import date

import pytest

from app.finance import chart
from app.ingestion.drift_guard import LayoutDriftError, verify_layout
from app.ingestion.pipeline import (
    check_statement_upload,
    get_review,
    store_parsed_statement,
    update_row,
)
from app.ingestion.statement_commit import StatementNotReconciledError, commit_statement
from tests.ingestion_fakes import InMemoryDocumentStore, add_merchant, make_account, make_statement, upi

MARCH = date(2026, 3, 10)
APRIL = date(2026, 4, 10)
MAY = date(2026, 5, 10)
SWIGGY_MARCH = upi("111111111111", "SWIGGY", "swiggy@ybl")
SWIGGY_APRIL = upi("222222222222", "SWIGGY", "swiggy@ybl")
NORMAL_ROWS = [
    (MARCH, SWIGGY_MARCH, 25_000, 0),
    (MARCH, "ATM CASH", 10_000, 0),
    (MARCH, "SALARY", 0, 500_000),
]
SCAN_ROWS = [(APRIL, SWIGGY_APRIL, 25_000, 0), (APRIL, "ATM CASH", 10_000, 0), (APRIL, "SALARY", 0, 500_000)]


@pytest.fixture
def account(conn):
    return make_account(conn)


@pytest.fixture
def store():
    return InMemoryDocumentStore()


@pytest.fixture
def food(conn):
    category_id = chart.create_category(conn, name="Food", category_type="EXPENSE")[0]
    add_merchant(conn, "Swiggy", category_id, vpas=["swiggy@ybl"])
    return category_id


def store_statement(conn, account, store, parsed, *, verify=verify_layout):
    upload = check_statement_upload(
        conn,
        account_id=account,
        filename="stmt.csv",
        content=f"csv-{uuid.uuid4()}".encode(),
        statement_kind="CSV",
    )
    return store_parsed_statement(conn, upload, parsed, document_store=store, verify_layout=verify)


def scanned(rows, **kwargs):
    return replace(make_statement(rows, **kwargs), from_scan=True)


def statuses(conn, statement_id):
    return [row["row_status"] for row in get_review(conn, statement_id).rows]


def approve_all_pending(conn, statement_id):
    for row in get_review(conn, statement_id).rows:
        if row["row_status"] == "PENDING_REVIEW":
            update_row(conn, row["id"], row_status="USER_APPROVED")


def test_scanned_rows_are_never_auto_approved(conn, account, store, food):
    normal = store_statement(conn, account, store, make_statement(NORMAL_ROWS))
    assert normal.auto_approved_count > 0
    assert normal.auto_approved_count == statuses(conn, normal.statement_id).count("AUTO_APPROVED")

    result = store_statement(conn, account, store, scanned(SCAN_ROWS, start=APRIL, end=APRIL))
    review = statuses(conn, result.statement_id)
    assert "AUTO_APPROVED" not in review
    assert review.count("PENDING_REVIEW") == len(SCAN_ROWS)
    assert result.auto_approved_count == 0
    assert result.pending_review_count == review.count("PENDING_REVIEW")


def test_commit_of_a_scan_waits_for_every_row_to_be_approved(conn, account, store, food):
    result = store_statement(conn, account, store, scanned(SCAN_ROWS, start=APRIL, end=APRIL))
    with pytest.raises(StatementNotReconciledError):
        commit_statement(conn, result.statement_id, idempotency_key="scan-pending")

    approve_all_pending(conn, result.statement_id)
    out = commit_statement(conn, result.statement_id, idempotency_key="scan-approved")
    assert (out.committed_count, out.skipped_count) == (len(SCAN_ROWS), 0)


def test_scanned_rows_that_repeat_committed_rows_stay_duplicates(conn, account, store, food):
    first = store_statement(conn, account, store, make_statement(NORMAL_ROWS))
    approve_all_pending(conn, first.statement_id)
    commit_statement(conn, first.statement_id, idempotency_key="first")

    result = store_statement(conn, account, store, scanned(NORMAL_ROWS))
    review = statuses(conn, result.statement_id)
    assert review == ["DUPLICATE"] * len(NORMAL_ROWS)
    assert result.duplicate_count == len(NORMAL_ROWS)
    assert result.auto_approved_count == 0


def test_scan_with_another_layout_is_stored_beside_an_approved_statement(conn, account, store, food):
    first = store_statement(conn, account, store, make_statement(NORMAL_ROWS))
    approve_all_pending(conn, first.statement_id)
    commit_statement(conn, first.statement_id, idempotency_key="normal-first")

    result = store_statement(conn, account, store, scanned(SCAN_ROWS, fingerprint="scan-layout"))
    assert result.statement_id
    assert get_review(conn, result.statement_id).statement["processing_status"] == "REVIEW_REQUIRED"


def test_committed_scan_does_not_change_the_known_layout(conn, account, store, food):
    normal = store_statement(conn, account, store, make_statement(NORMAL_ROWS))
    approve_all_pending(conn, normal.statement_id)
    commit_statement(conn, normal.statement_id, idempotency_key="normal")

    scan = store_statement(
        conn, account, store, scanned(SCAN_ROWS, fingerprint="scan-layout", start=APRIL, end=APRIL)
    )
    approve_all_pending(conn, scan.statement_id)
    commit_statement(conn, scan.statement_id, idempotency_key="scan")

    accepted = store_statement(conn, account, store, make_statement([], start=MAY, end=MAY))
    assert accepted.statement_id

    with pytest.raises(LayoutDriftError):
        store_statement(
            conn, account, store, make_statement([], fingerprint="changed-layout", start=MAY, end=MAY)
        )


def test_get_review_reports_whether_a_statement_was_read_from_a_scan(conn, account, store, food):
    normal = store_statement(conn, account, store, make_statement(NORMAL_ROWS))
    scan = store_statement(conn, account, store, scanned(SCAN_ROWS, start=APRIL, end=APRIL))

    assert get_review(conn, normal.statement_id).statement["read_from_scan"] is False
    assert get_review(conn, scan.statement_id).statement["read_from_scan"] is True
