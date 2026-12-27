"""Credit-card statements: outstanding-based reconciliation and the 1-bank + 2-card month."""

from dataclasses import replace

import pytest

from app.database import seed
from app.finance.ledger_service import LedgerService
from app.ingestion.pipeline import StatementRejectedError, get_review, update_row
from app.ingestion.statement_commit import StatementNotReconciledError
from tests.ingestion_fakes import InMemoryDocumentStore, make_statement
from tests.test_transfer_matching import (
    assert_clean,
    balance,
    card_stage,
    commit,
    day,
    entry_count,
    make_acct,
    rows_of,
    stage,
    totals,
)

RUPEE = 100


@pytest.fixture
def store():
    return InMemoryDocumentStore()


@pytest.fixture
def card(conn):
    return make_acct(conn, "Card", "CREDIT_CARD", "XXXX1111")


def test_ledger_stores_what_a_card_owes_as_a_negative_balance(conn, card):
    """Pins the liability sign convention the reconciliation relies on."""
    ledger = LedgerService(conn)
    ledger.record_opening_balance(
        account_id=card, amount_minor=-50_000, entry_date=day(1), idempotency_key="open"
    )
    assert ledger.account_balance(card) == -50_000  # owes 500.00
    ledger.record_expense(
        source_account_id=card, category_id=seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID,
        amount_minor=20_000, tx_date=day(2), idempotency_key="buy",
    )  # fmt: skip
    assert ledger.account_balance(card) == -70_000  # a purchase deepens the debt
    other = make_acct(conn, "Bank")
    ledger.record_opening_balance(
        account_id=other, amount_minor=100_000, entry_date=day(1), idempotency_key="o2"
    )
    ledger.record_transfer(
        from_account_id=other, to_account_id=card, amount_minor=30_000, tx_date=day(3), idempotency_key="pay"
    )  # fmt: skip
    assert ledger.account_balance(card) == -40_000  # a payment shrinks it


def test_card_statement_reconciles_against_supplied_outstanding(conn, store, card):
    rows = [(day(3), "AMAZON", 20_000, 0), (day(9), "NEFT CR REFUND ABC", 0, 3_000)]
    result = card_stage(conn, store, card, rows, owed_open=50_000, owed_close=67_000)
    assert result.reconciliation_diff_minor == 0 and result.mismatch_count == 0
    review = get_review(conn, result.statement_id)
    assert review.statement["balance_source"] == "USER_SUPPLIED"
    assert (review.statement["opening_balance_minor"], review.statement["closing_balance_minor"]) == (
        -50_000, -67_000,
    )  # fmt: skip
    assert all(r["balance_verified"] == 1 for r in review.rows)  # verified through the statement total
    commit(conn, result.statement_id)
    assert balance(conn, card) == -67_000
    snap = conn.execute(
        "SELECT balance_minor, source FROM account_balance_snapshots WHERE account_id=?", (card,)
    )
    assert tuple(snap.fetchone()) == (-67_000, "STATEMENT_RECONCILED")
    assert_clean(conn)


def test_card_statement_that_does_not_reconcile_cannot_be_committed(conn, store, card):
    rows = [(day(3), "AMAZON", 20_000, 0)]
    result = card_stage(conn, store, card, rows, owed_open=50_000, owed_close=75_000)  # should be 70,000
    assert result.reconciliation_diff_minor == 5_000
    assert rows_of(conn, result.statement_id)[0]["row_status"] == "PENDING_REVIEW"
    with pytest.raises(StatementNotReconciledError):
        commit(conn, result.statement_id)


def test_supplied_outstanding_replaces_the_csv_balance_column(conn, store, card):
    # The CSV balance column is in the owed-is-positive convention; supplied amounts win.
    parsed = make_statement([(day(3), "AMAZON", 20_000, 0)], opening=50_000)
    outstanding = {"opening_outstanding_minor": 50_000, "closing_outstanding_minor": 70_000}
    result = stage(conn, store, card, [], parsed=parsed, **outstanding)
    assert result.reconciliation_diff_minor == 0


def test_card_statement_without_balances_is_marked_unverified_but_commits(conn, store, card):
    parsed = make_statement([(day(3), "AMAZON", 20_000, 0)], opening=0)
    bare = replace(
        parsed,
        rows=tuple(replace(r, stated_running_balance_minor=None) for r in parsed.rows),
        closing_is_stated=False,
    )
    result = stage(conn, store, card, [], parsed=bare)
    review = get_review(conn, result.statement_id)
    assert review.statement["balance_source"] == "UNVERIFIED"
    assert "does not state its closing balance" in review.statement["balance_note"]
    assert commit(conn, result.statement_id).committed_count == 1


def test_outstanding_amounts_are_only_accepted_for_credit_cards_and_must_be_non_negative(conn, store, card):
    bank = make_acct(conn, "Bank")
    with pytest.raises(StatementRejectedError, match="OUTSTANDING_NOT_APPLICABLE"):
        stage(conn, store, bank, [(day(3), "X", 100, 0)], closing_outstanding_minor=100)
    with pytest.raises(StatementRejectedError, match="INVALID_OUTSTANDING"):
        stage(conn, store, card, [(day(3), "X", 100, 0)], opening_outstanding_minor=-1)
    with pytest.raises(StatementRejectedError, match="INVALID_OUTSTANDING"):
        stage(conn, store, card, [(day(3), "X", 100, 0)], opening_outstanding_minor=True)


def test_month_with_one_bank_and_two_cards_counts_spending_and_income_once(conn, store):
    bank = make_acct(conn, "Bank", masked="XXXX9001")
    card_a = make_acct(conn, "Card A", "CREDIT_CARD", "XXXX1111")
    card_b = make_acct(conn, "Card B", "CREDIT_CARD", "XXXX2222")
    bank_rows = [
        (day(1), "NEFT CR ACME SALARY", 0, 80_000 * RUPEE),
        (day(3), "UPI RENT LANDLORD", 20_000 * RUPEE, 0),
        (day(5), "CC PAYMENT 1111", 30_000 * RUPEE, 0),
        (day(6), "CREDIT CARD PAYMENT 2222", 12_000 * RUPEE, 0),
        (day(9), "ATM CASH", 5_000 * RUPEE, 0),
    ]
    s_bank = stage(conn, store, bank, bank_rows, opening=100_000 * RUPEE)
    payments = rows_of(conn, s_bank.statement_id)[2:4]
    # Two tracked cards and no counterpart yet: only suggestions, so the user picks each card.
    assert [r["transfer_status"] for r in payments] == ["SUGGESTED", "SUGGESTED"]
    for row, target in zip(payments, (card_a, card_b), strict=True):
        update_row(conn, row["id"], transfer_account_id=target)
    commit(conn, s_bank.statement_id)

    rows_a = [
        (day(2), "AMAZON PURCHASE", 18_000 * RUPEE, 0),
        (day(4), "SWIGGY ORDER", 4_000 * RUPEE, 0),
        (day(7), "PAYMENT RECEIVED THANK YOU", 0, 30_000 * RUPEE),
    ]
    s_a = card_stage(conn, store, card_a, rows_a, owed_open=10_000 * RUPEE, owed_close=2_000 * RUPEE)
    rows_b = [(day(3), "FLIPKART", 15_000 * RUPEE, 0), (day(6), "PAYMENT RECEIVED", 0, 12_000 * RUPEE)]
    s_b = card_stage(conn, store, card_b, rows_b, owed_open=0, owed_close=3_000 * RUPEE)
    for statement in (s_a, s_b):
        statuses = [r["transfer_status"] for r in rows_of(conn, statement.statement_id)]
        assert statuses.count("AUTO") == 1 and statuses.count("NONE") == len(statuses) - 1
        commit(conn, statement.statement_id)

    assert entry_count(conn, "CARD_SETTLEMENT") == 2
    # Expenses: rent + cash + the three card purchases. Income: salary. Card payments count nowhere.
    assert totals(conn) == ((20_000 + 5_000 + 18_000 + 4_000 + 15_000) * RUPEE, 80_000 * RUPEE)
    assert balance(conn, bank) == 113_000 * RUPEE
    assert (balance(conn, card_a), balance(conn, card_b)) == (-2_000 * RUPEE, -3_000 * RUPEE)
    assert_clean(conn)


# ------------------------------------------------------------------- API


def test_api_upload_accepts_outstanding_and_row_update_takes_transfer_fields(tmp_path):
    from tests.api_helpers import API, build_env

    env = build_env(tmp_path, master_key="ab" * 32, docs_dir=str(tmp_path / "docs"))
    bank_id = env.account("Bank")
    card_id = env.account("Card", "CREDIT_CARD")
    csv = b"date,description,debit,credit\n05/03/2026,NEFT OUT,500.00,\n"
    bank_up = env.client.post(
        f"{API}/statements/upload",
        data={"account_id": bank_id, "statement_kind": "CSV"},
        files={"file": ("bank.csv", csv, "text/csv")},
    )
    assert bank_up.status_code == 201, bank_up.text
    bad = env.client.post(
        f"{API}/statements/upload",
        data={"account_id": bank_id, "statement_kind": "CSV", "closing_outstanding_minor": "100"},
        files={"file": ("bank2.csv", csv + b"\n", "text/csv")},
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "OUTSTANDING_NOT_APPLICABLE"
    card_csv = b"date,description,debit,credit\n05/03/2026,AMAZON,200.00,\n"
    up = env.client.post(
        f"{API}/statements/upload",
        data={
            "account_id": card_id, "statement_kind": "CSV",
            "opening_outstanding_minor": "1000", "closing_outstanding_minor": "21000",
        },
        files={"file": ("card.csv", card_csv, "text/csv")},
    )  # fmt: skip
    assert up.status_code == 201, up.text
    assert up.json()["data"]["reconciliation_diff_minor"] == 0
    review = env.client.get(f"{API}/statements/{up.json()['data']['statement_id']}/review").json()["data"]
    assert review["statement"]["balance_source"] == "USER_SUPPLIED"
    row = review["rows"][0]
    assert row["transfer_status"] == "NONE" and row["transfer_reasons"] == []
    bank_review = env.client.get(f"{API}/statements/{bank_up.json()['data']['statement_id']}/review").json()
    bank_row = bank_review["data"]["rows"][0]
    patched = env.client.patch(
        f"{API}/statements/rows/{bank_row['id']}", json={"transfer_account_id": card_id}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["transfer_status"] == "CONFIRMED"
    rejected = env.client.patch(f"{API}/statements/rows/{row['id']}", json={"transfer_decision": "ACCEPT"})
    assert rejected.status_code == 422
    env.assert_ledger_clean()
