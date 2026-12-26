"""Finding or creating the bank account a statement belongs to, from the statement itself."""

import sqlite3
import uuid
from dataclasses import replace
from datetime import date

import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pipeline import (
    StatementRejectedError,
    check_statement_upload,
    store_parsed_statement,
    update_row,
)
from app.ingestion.statement_accounts import BANK_BY_PARSER, account_for_statement
from app.ingestion.statement_commit import StatementAccountConflictError, commit_statement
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

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE: this statement may belong"):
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


def _hdfc(**changes):
    return _parsed(institution="HDFC Bank", **changes)


def _store(conn: sqlite3.Connection, parsed, account_id: str | None = None, kind: str = "BANK_PDF"):
    content = f"%PDF-1.7 {uuid.uuid4()}".encode()
    upload = check_statement_upload(
        conn, account_id=account_id, filename="stmt.pdf", content=content, statement_kind=kind
    )
    return store_parsed_statement(
        conn, upload, parsed, document_store=InMemoryDocumentStore(), verify_layout=lambda k, c: None
    )


def _approve_all(conn: sqlite3.Connection, statement_id: str) -> None:
    rows = conn.execute(
        "SELECT id FROM statement_rows WHERE statement_id = ? AND row_status = 'PENDING_REVIEW'",
        (statement_id,),
    ).fetchall()
    for row in rows:
        update_row(conn, row["id"], row_status="USER_APPROVED")


def _number(conn: sqlite3.Connection, account_id: str) -> str | None:
    return conn.execute("SELECT account_number_masked FROM accounts WHERE id = ?", (account_id,)).fetchone()[
        0
    ]


@pytest.mark.parametrize("institution", ["HDFC", "hdfc bank", "", None])
def test_hand_added_account_without_number_at_the_same_bank_is_chosen_not_duplicated(
    conn: sqlite3.Connection, institution: str | None
) -> None:
    _bank_account(conn, institution, None)
    before = _account_count(conn)

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE: this statement may belong"):
        account_for_statement(conn, _parsed(institution="HDFC Bank"))

    assert _account_count(conn) == before


def test_hand_added_account_of_unknown_text_asks_the_user(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "Kotak", None)

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())


@pytest.mark.parametrize(
    ("bank", "spelling"),
    [
        ("HDFC Bank", "HDFCBank"),
        ("HDFC Bank", "HDFC_Bank"),
        ("ICICI Bank", "I.C.I.C.I. Bank"),
        ("Axis Bank", "AXIS BANK"),
        ("State Bank of India", "S.B.I."),
        ("State Bank of India", "SBIN"),
        ("State Bank of India", "State  Bank of India"),
        ("State Bank of India", "statebank"),
    ],
)
def test_spellings_of_each_supported_bank_are_the_same_bank(
    conn: sqlite3.Connection, bank: str, spelling: str
) -> None:
    existing = _bank_account(conn, spelling, "XXXX1234")

    account_id, created = account_for_statement(conn, _parsed(institution=bank))

    assert (account_id, created) == (existing, False)


@pytest.mark.parametrize(
    ("bank", "other"),
    [
        ("HDFC Bank", "ICICI"),
        ("ICICI Bank", "Axis Bank"),
        ("Axis Bank", "SBI"),
        ("State Bank of India", "HDFC"),
        ("HDFC Bank", "ICICIBank"),
        ("HDFC Bank", "Axis_Bank"),
        ("HDFC Bank", "StateBank of India"),
    ],
)
def test_account_naming_another_supported_bank_does_not_block_a_new_account(
    conn: sqlite3.Connection, bank: str, other: str
) -> None:
    _bank_account(conn, other, None)

    account_id, created = account_for_statement(conn, _parsed(institution=bank))

    assert created is True
    assert account_id


def test_unsure_account_with_the_number_asks_the_user(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "Kotak", "XXXX1234")

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())


def test_closed_numberless_account_of_the_bank_asks_the_user(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "HDFC Bank", None, is_active=0)

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())


def test_numberless_account_given_a_number_another_account_holds_is_refused_at_upload(
    conn: sqlite3.Connection,
) -> None:
    _bank_account(conn, "HDFC Bank", "XXXX1234")
    target = _bank_account(conn, "HDFC Bank", None)
    accounts_before = _account_count(conn)

    with pytest.raises(
        StatementRejectedError, match="ACCOUNT_NUMBER_MISMATCH: the statement belongs to another"
    ):
        _store(conn, _hdfc(), account_id=target)

    assert _account_count(conn) == accounts_before
    assert conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0] == 0


def test_closed_account_does_not_keep_its_number_from_the_right_account(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "HDFC Bank", "XXXX1234", is_active=0)
    right = _bank_account(conn, "HDFC Bank", None)
    result = _store(conn, _committable(), account_id=right)
    _approve_all(conn, result.statement_id)

    commit_statement(conn, result.statement_id, idempotency_key="commit-right")

    assert _number(conn, right) == "XXXX1234"
    assert account_for_statement(conn, _hdfc()) == (right, False)


@pytest.mark.parametrize("institution", ["Savings bill account", "Praxis", "My salary bank"])
def test_text_that_only_contains_another_banks_letters_asks_the_user(
    conn: sqlite3.Connection, institution: str
) -> None:
    _bank_account(conn, institution, None)

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())


def test_same_number_at_another_supported_bank_is_allowed_for_a_numberless_account(
    conn: sqlite3.Connection,
) -> None:
    _bank_account(conn, "ICICI Bank", "XXXX1234")
    target = _bank_account(conn, "HDFC Bank", None)

    result = _store(conn, _hdfc(), account_id=target)

    assert result.account_id == target


def test_second_numberless_account_cannot_take_a_number_another_account_holds(
    conn: sqlite3.Connection,
) -> None:
    first = _bank_account(conn, "HDFC Bank", None)
    second = _bank_account(conn, "HDFC Bank", None)
    committed = _store(conn, _committable(), account_id=first)
    refused = _store(conn, _committable(), account_id=second)
    _approve_all(conn, committed.statement_id)
    _approve_all(conn, refused.statement_id)
    commit_statement(conn, committed.statement_id, idempotency_key="commit-first")
    balance = conn.execute("SELECT current_balance_minor FROM accounts WHERE id = ?", (second,)).fetchone()[0]

    with pytest.raises(
        StatementAccountConflictError, match="Another account of this bank already ends in 1234"
    ):
        commit_statement(conn, refused.statement_id, idempotency_key="commit-second")

    assert _number(conn, second) is None
    assert (
        conn.execute("SELECT current_balance_minor FROM accounts WHERE id = ?", (second,)).fetchone()[0]
        == balance
    )
    status = conn.execute("SELECT processing_status FROM statements WHERE id = ?", (refused.statement_id,))
    assert status.fetchone()[0] == "REVIEW_REQUIRED"


def test_every_bank_parser_has_its_bank() -> None:
    names = {parser.name for parser in BANK_PDF_PARSERS} - {"pdf_unknown"}

    assert names == set(BANK_BY_PARSER)


def _committable(**changes):
    return replace(_hdfc(**changes), parser_name="hdfc_pdf")


def test_account_text_naming_the_bank_with_a_number_matches_the_statement(conn: sqlite3.Connection) -> None:
    existing = _bank_account(conn, "HDFC", "XXXX1234")

    account_id, created = account_for_statement(conn, _parsed(institution="HDFC Bank"))

    assert (account_id, created) == (existing, False)


def test_two_numbered_matches_ask_the_user_to_choose(conn: sqlite3.Connection) -> None:
    _bank_account(conn, "HDFC Bank", "XXXX1234")
    _bank_account(conn, "HDFC", "XXXX1234")

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE: this statement may belong"):
        account_for_statement(conn, _parsed(institution="HDFC Bank"))


def test_scan_then_scan_without_an_account_asks_the_user(conn: sqlite3.Connection) -> None:
    _store(conn, _hdfc(from_scan=True))

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc(from_scan=True))


def test_scan_created_account_then_text_pdf_without_an_account_asks_the_user(
    conn: sqlite3.Connection,
) -> None:
    _store(conn, _hdfc(from_scan=True))

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())


def test_choosing_a_hand_added_account_and_committing_gives_it_the_number(conn: sqlite3.Connection) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)
    result = _store(conn, _hdfc(), account_id=hand_added)
    _approve_all(conn, result.statement_id)
    commit_statement(conn, result.statement_id, idempotency_key="commit-1")

    assert _number(conn, hand_added) == "XXXX1234"
    reused, created = account_for_statement(conn, _hdfc())
    assert (reused, created) == (hand_added, False)


def test_upload_without_commit_leaves_the_number_empty(conn: sqlite3.Connection) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)

    _store(conn, _hdfc(), account_id=hand_added)

    assert _number(conn, hand_added) is None


def test_committed_scan_leaves_the_number_empty(conn: sqlite3.Connection) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)
    result = _store(conn, _hdfc(from_scan=True), account_id=hand_added)
    _approve_all(conn, result.statement_id)
    commit_statement(conn, result.statement_id, idempotency_key="commit-2")

    assert _number(conn, hand_added) is None


def test_committed_csv_statement_leaves_the_number_empty(conn: sqlite3.Connection) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)
    result = _store(conn, replace(_hdfc(), account_number_masked=None), account_id=hand_added, kind="CSV")
    _approve_all(conn, result.statement_id)
    commit_statement(conn, result.statement_id, idempotency_key="commit-3")

    assert _number(conn, hand_added) is None


def test_card_account_is_never_given_a_number(conn: sqlite3.Connection) -> None:
    card = _bank_account(conn, "HDFC Bank", None, account_subtype="CREDIT_CARD")
    result = _store(conn, _hdfc(), account_id=card, kind="CSV")
    _approve_all(conn, result.statement_id)
    commit_statement(conn, result.statement_id, idempotency_key="commit-4")

    assert _number(conn, card) is None


def test_second_number_on_a_numberless_account_refuses_the_commit_and_changes_nothing(
    conn: sqlite3.Connection,
) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)
    first = _store(conn, _hdfc(), account_id=hand_added)
    other = _store(conn, _hdfc(account_number_masked="XXXX9999"), account_id=hand_added)
    _approve_all(conn, first.statement_id)
    _approve_all(conn, other.statement_id)
    commit_statement(conn, first.statement_id, idempotency_key="commit-5")
    balance = conn.execute(
        "SELECT current_balance_minor FROM accounts WHERE id = ?", (hand_added,)
    ).fetchone()[0]

    with pytest.raises(StatementAccountConflictError, match="already has a number ending in 1234"):
        commit_statement(conn, other.statement_id, idempotency_key="commit-6")

    assert _number(conn, hand_added) == "XXXX1234"
    assert (
        conn.execute("SELECT current_balance_minor FROM accounts WHERE id = ?", (hand_added,)).fetchone()[0]
        == balance
    )
    status = conn.execute(
        "SELECT processing_status FROM statements WHERE id = ?", (other.statement_id,)
    ).fetchone()
    assert status[0] == "REVIEW_REQUIRED"


def test_hand_added_account_with_a_committed_csv_is_not_duplicated_by_the_next_pdf(
    conn: sqlite3.Connection,
) -> None:
    hand_added = _bank_account(conn, "HDFC Bank", None)
    csv = _store(conn, replace(_hdfc(), account_number_masked=None), account_id=hand_added, kind="CSV")
    _approve_all(conn, csv.statement_id)
    commit_statement(conn, csv.statement_id, idempotency_key="commit-7")
    total = conn.execute("SELECT SUM(current_balance_minor) FROM accounts").fetchone()[0]
    before = _account_count(conn)

    with pytest.raises(StatementParseError, match="^ACCOUNT_CHOOSE"):
        account_for_statement(conn, _hdfc())

    assert _account_count(conn) == before
    assert conn.execute("SELECT SUM(current_balance_minor) FROM accounts").fetchone()[0] == total
