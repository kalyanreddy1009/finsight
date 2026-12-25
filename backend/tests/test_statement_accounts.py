"""Finding or creating the bank account a statement belongs to, from the statement itself."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pipeline import (
    StatementRejectedError,
    check_statement_upload,
    store_parsed_statement,
)
from app.ingestion.statement_accounts import account_for_statement
from tests.ingestion_fakes import InMemoryDocumentStore, make_account, make_statement

NORMAL_ROWS = [
    (date(2026, 3, 5), "ATM CASH", 10_000, 0),
    (date(2026, 3, 9), "SALARY", 0, 500_000),
]


def _parsed(**changes):
    return replace(make_statement(NORMAL_ROWS), **changes)


def _set_account(conn: sqlite3.Connection, account_id: str, **columns) -> None:
    conn.execute(
        "UPDATE accounts SET institution = ?, account_number_masked = ?, is_active = ?, "
        "account_subtype = ? WHERE id = ?",
        (
            columns.get("institution"),
            columns.get("account_number_masked"),
            columns.get("is_active", 1),
            columns.get("account_subtype", "BANK_SAVINGS"),
            account_id,
        ),
    )


def _bank_account(conn: sqlite3.Connection, institution: str, masked: str, **columns) -> str:
    account_id = make_account(conn, name=f"{institution} {masked}")
    _set_account(conn, account_id, institution=institution, account_number_masked=masked, **columns)
    return account_id


def _account_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]


def test_missing_account_is_created_from_the_statement(conn: sqlite3.Connection) -> None:
    account_id, created = account_for_statement(conn, _parsed())

    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    assert created is True
    assert row["name"] == "Test Bank 1234"
    assert (row["account_class"], row["account_subtype"]) == ("ASSET", "BANK_SAVINGS")
    assert (row["institution"], row["account_number_masked"], row["is_liquid"]) == (
        "Test Bank",
        "XXXX1234",
        1,
    )
    assert (row["opening_balance_minor"], row["current_balance_minor"]) == (0, 0)


def test_scanned_statement_creates_account_without_a_number(conn: sqlite3.Connection) -> None:
    account_id, created = account_for_statement(conn, _parsed(from_scan=True))

    row = conn.execute("SELECT account_number_masked FROM accounts WHERE id = ?", (account_id,)).fetchone()
    assert created is True
    assert row["account_number_masked"] is None


def test_existing_active_account_is_found_ignoring_case_and_outer_spaces(conn: sqlite3.Connection) -> None:
    existing = _bank_account(conn, "  test BANK ", "XXXX1234")
    before = _account_count(conn)

    account_id, created = account_for_statement(conn, _parsed())

    assert (account_id, created) == (existing, False)
    assert _account_count(conn) == before


def test_account_with_another_number_or_bank_or_card_subtype_is_not_matched(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "Test Bank", "XXXX9999")
    _bank_account(conn, "Other Bank", "XXXX1234")
    card = _bank_account(conn, "Test Bank", "XXXX1234", account_subtype="CREDIT_CARD")

    account_id, created = account_for_statement(conn, _parsed())

    assert created is True
    assert account_id != card


def test_closed_matching_account_is_refused(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "Test Bank", "XXXX1234", is_active=0)

    with pytest.raises(
        StatementParseError, match="^ACCOUNT_INACTIVE: the account of this statement is closed"
    ):
        account_for_statement(conn, _parsed())


def test_two_active_matching_accounts_are_refused(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "Test Bank", "XXXX1234")
    _bank_account(conn, "Test Bank", "XXXX1234")

    with pytest.raises(StatementParseError, match="^ACCOUNT_NOT_RECOGNISED: more than one account"):
        account_for_statement(conn, _parsed())


@pytest.mark.parametrize(
    "changes", [{"institution": None}, {"institution": "  "}, {"account_number_masked": None}]
)
def test_statement_without_bank_or_number_is_refused(conn: sqlite3.Connection, changes) -> None:
    with pytest.raises(StatementParseError, match="^ACCOUNT_NOT_RECOGNISED: the statement does not show"):
        account_for_statement(conn, _parsed(**changes))


def test_store_without_account_keeps_the_account_when_the_statement_is_stored(
    conn: sqlite3.Connection,
) -> None:
    upload = check_statement_upload(
        conn, account_id=None, filename="stmt.pdf", content=b"%PDF-1.7 one", statement_kind="BANK_PDF"
    )

    result = store_parsed_statement(
        conn,
        upload,
        _parsed(),
        document_store=InMemoryDocumentStore(),
        verify_layout=lambda known, computed: None,
    )

    assert result.account_created is True
    assert conn.execute("SELECT name FROM accounts WHERE id = ?", (result.account_id,)).fetchone()[0] == (
        "Test Bank 1234"
    )


def test_store_without_account_rolls_back_the_account_when_layout_is_refused(
    conn: sqlite3.Connection,
) -> None:
    upload = check_statement_upload(
        conn, account_id=None, filename="stmt.pdf", content=b"%PDF-1.7 two", statement_kind="BANK_PDF"
    )

    def refuse(known: str | None, computed: str) -> None:
        raise ValueError("LAYOUT_DRIFT: refused in test")

    before = _account_count(conn)

    with pytest.raises(ValueError, match="LAYOUT_DRIFT"):
        store_parsed_statement(
            conn, upload, _parsed(), document_store=InMemoryDocumentStore(), verify_layout=refuse
        )

    assert _account_count(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM accounts WHERE name = 'Test Bank 1234'").fetchone()[0] == 0


def test_statement_with_a_different_number_is_refused_for_a_given_account(conn: sqlite3.Connection) -> None:
    account_id = _bank_account(conn, "Test Bank", "XXXX9999")
    upload = check_statement_upload(
        conn, account_id=account_id, filename="stmt.pdf", content=b"%PDF-1.7 three", statement_kind="BANK_PDF"
    )

    with pytest.raises(StatementRejectedError, match="ACCOUNT_NUMBER_MISMATCH.*ending in 1234"):
        store_parsed_statement(
            conn,
            upload,
            _parsed(),
            document_store=InMemoryDocumentStore(),
            verify_layout=lambda known, computed: None,
        )


def test_scanned_statement_skips_the_number_check_for_a_given_account(conn: sqlite3.Connection) -> None:
    account_id = _bank_account(conn, "Test Bank", "XXXX9999")
    upload = check_statement_upload(
        conn, account_id=account_id, filename="stmt.pdf", content=b"%PDF-1.7 four", statement_kind="BANK_PDF"
    )

    result = store_parsed_statement(
        conn,
        upload,
        _parsed(from_scan=True),
        document_store=InMemoryDocumentStore(),
        verify_layout=lambda known, computed: None,
    )

    assert (result.account_id, result.account_created) == (account_id, False)
