"""Refunds recorded from the app, and the month a reversal counts in."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.finance import chart
from app.finance.ledger_service import LedgerService
from app.ingestion.pipeline import get_review, update_row
from app.ingestion.statement_commit import commit_statement
from tests.api_helpers import API, PASSWORD, ApiEnv, build_env, key
from tests.ingestion_fakes import InMemoryDocumentStore, ingest, make_account, make_statement

DAY = "2026-11-12"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def bank(env: ApiEnv) -> str:
    return env.account("HDFC", opening_balance_minor=1_000_000, opening_date="2026-09-01")


def refund_body(account: str, original: str, amount: int, day: str = DAY, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "refund", "account_id": account, "original_transaction_id": original,
        "amount_minor": amount, "transaction_date": day, **extra,
    }  # fmt: skip


def summary(env: ApiEnv, transaction_id: str) -> tuple[int, int]:
    data = env.client.get(f"{API}/transactions/{transaction_id}/refunds").json()["data"]
    assert set(data) == {"refunded_minor", "refundable_minor"}
    return data["refunded_minor"], data["refundable_minor"]


def spent_in(env: ApiEnv, month: str) -> int:
    first = f"{month}-01"
    rows = env.sql(
        "SELECT COALESCE(SUM(l.signed_amount_minor), 0) AS s FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
        "WHERE a.account_class = 'EXPENSE' AND e.status = 'POSTED' "
        "AND e.entry_date >= ? AND e.entry_date < date(?, '+1 month')",
        (first, first),
    )
    return rows[0]["s"]


def test_the_summary_follows_partial_refunds_and_their_reversal(env: ApiEnv, bank: str) -> None:
    bought = env.expense(bank, env.category("Shoes"), 50_000, DAY)
    assert summary(env, bought["id"]) == (0, 50_000)
    refund = env.transaction(refund_body(bank, bought["id"], 20_000))
    assert summary(env, bought["id"]) == (20_000, 30_000)
    env.client.post(f"{API}/transactions/{refund['id']}/reverse", headers=key()).raise_for_status()
    assert summary(env, bought["id"]) == (0, 50_000)


def test_only_your_share_of_a_split_expense_can_be_refunded(env: ApiEnv, bank: str) -> None:
    splits = [{"counterparty_name": "Asha", "owed_amount_minor": 30_000}]
    dinner = env.expense(bank, env.category("Dining"), 90_000, DAY, splits=splits)
    assert summary(env, dinner["id"]) == (0, 60_000)


def test_income_refunds_and_reversed_expenses_cannot_be_refunded(env: ApiEnv, bank: str) -> None:
    income = env.transaction(
        {"kind": "income", "account_id": bank, "category_id": env.category("Salary", "INCOME"),
         "amount_minor": 1_000, "transaction_date": DAY}
    )  # fmt: skip
    bought = env.expense(bank, env.category("Shoes"), 50_000, DAY)
    refund = env.transaction(refund_body(bank, bought["id"], 50_000))
    assert summary(env, income["id"]) == (0, 0)
    assert summary(env, refund["id"]) == (0, 0)
    assert summary(env, bought["id"]) == (50_000, 0)
    other = env.expense(bank, env.category("Books"), 5_000, DAY)
    env.client.post(f"{API}/transactions/{other['id']}/reverse", headers=key()).raise_for_status()
    assert summary(env, other["id"]) == (0, 0)


def test_the_summary_of_an_unknown_transaction_is_not_found_and_needs_sign_in(env: ApiEnv) -> None:
    assert env.client.get(f"{API}/transactions/missing/refunds").status_code == 404
    assert env.anon.get(f"{API}/transactions/missing/refunds").status_code == 401


def test_a_refund_cannot_be_dated_before_the_purchase(env: ApiEnv, bank: str) -> None:
    bought = env.expense(bank, env.category("Shoes"), 50_000, DAY)
    body = refund_body(bank, bought["id"], 1_000, "2026-11-11")
    response = env.client.post(f"{API}/transactions", json=body, headers=key())
    assert response.status_code == 422
    assert "before the purchase" in response.json()["error"]["message"]
    assert summary(env, bought["id"]) == (0, 50_000)


def test_a_reversal_leaves_the_month_of_the_mistake_and_not_this_month(env: ApiEnv, bank: str) -> None:
    category = env.category("Shoes")
    mistake = env.expense(bank, category, 70_000, "2026-09-15")
    env.expense(bank, category, 10_000, DAY)
    reversal = env.client.post(f"{API}/transactions/{mistake['id']}/reverse", headers=key()).json()["data"]
    assert reversal["transaction_date"] == "2026-09-15"
    assert (spent_in(env, "2026-09"), spent_in(env, "2026-11")) == (0, 10_000)


def test_a_reversal_retried_on_a_later_day_is_the_same_reversal(env: ApiEnv, bank: str) -> None:
    mistake = env.expense(bank, env.category("Shoes"), 70_000, "2026-09-15")
    headers, path = key(), f"{API}/transactions/{mistake['id']}/reverse"
    first = env.client.post(path, headers=headers).json()["data"]
    env.clock.advance(days=1)
    login = env.client.post(f"{API}/auth/login", json={"password": PASSWORD, "device_name": "Next day"})
    headers["Authorization"] = f"Bearer {login.json()['data']['access_token']}"
    with env.db() as conn:
        assert LedgerService(conn).reversal_date(mistake["id"]) == date(2026, 9, 15)
    again = env.client.post(path, headers=headers)
    assert again.status_code == 201
    assert again.json()["data"]["id"] == first["id"]


@pytest.mark.parametrize("provisional", [True, False])
def test_the_statement_confirms_a_provisional_refund_instead_of_counting_it_twice(conn, provisional) -> None:
    account, store = make_account(conn), InMemoryDocumentStore()
    ledger = LedgerService(conn)
    shoes = chart.create_category(conn, name="Shoes", category_type="EXPENSE")[0]
    bought = ledger.record_expense(
        source_account_id=account, category_id=shoes, amount_minor=40_000,
        tx_date=date(2026, 3, 2), idempotency_key="bought", splits=[],
    )  # fmt: skip
    refund = ledger.record_refund(
        dest_account_id=account, original_transaction_id=bought, amount_minor=40_000,
        tx_date=date(2026, 3, 10), idempotency_key="refund", is_provisional=provisional,
    )  # fmt: skip
    parsed = make_statement([(date(2026, 3, 11), "SHOE SHOP CREDIT", 0, 40_000)])
    staged = ingest(conn, account, parsed, store, content=b"refund")
    row = get_review(conn, staged.statement_id).rows[0]
    assert row["provisional_match_transaction_id"] == (refund if provisional else None)
    if not provisional:
        return
    if row["row_status"] == "PENDING_REVIEW":
        update_row(conn, row["id"], row_status="USER_APPROVED")
    commit_statement(conn, staged.statement_id, idempotency_key="commit")
    credits = conn.execute("SELECT id FROM transactions WHERE direction = 'CREDIT' AND amount_minor = 40000")
    assert [credit["id"] for credit in credits] == [refund]
    kept = conn.execute(
        "SELECT transaction_type, linked_transaction_id, review_status FROM transactions WHERE id = ?",
        (refund,),
    ).fetchone()
    assert (kept["transaction_type"], kept["linked_transaction_id"]) == ("REFUND", bought)
    assert kept["review_status"] != "PROVISIONAL"
    assert ledger.verify_integrity().is_clean


def commit_rows(conn, account: str, rows: list[tuple], opening: int = 100_000) -> None:
    parsed = make_statement(rows, opening=opening)
    staged = ingest(conn, account, parsed, InMemoryDocumentStore(), content=repr(rows).encode())
    for row in get_review(conn, staged.statement_id).rows:
        if row["row_status"] == "PENDING_REVIEW":
            update_row(conn, row["id"], row_status="USER_APPROVED")
    commit_statement(conn, staged.statement_id, idempotency_key="commit")


@pytest.mark.parametrize("stored_by_an_older_version", [False, True])
def test_a_reversed_provisional_expense_does_not_change_the_next_opening_balance(
    conn, stored_by_an_older_version: bool
) -> None:
    account, ledger = make_account(conn), LedgerService(conn)
    shoes = chart.create_category(conn, name="Shoes", category_type="EXPENSE")[0]
    mistake = ledger.record_expense(
        source_account_id=account, category_id=shoes, amount_minor=40_000,
        tx_date=date(2026, 2, 20), idempotency_key="mistake", is_provisional=True,
    )  # fmt: skip
    entry = conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (mistake,)).fetchone()[0]
    ledger.reverse_entry(
        journal_entry_id=entry, entry_date=ledger.reversal_date(mistake), idempotency_key="undo"
    )
    if stored_by_an_older_version:
        conn.execute("UPDATE journal_entries SET is_provisional = 0 WHERE idempotency_key = 'undo'")
    commit_rows(conn, account, [(date(2026, 3, 11), "X SHOP", 1_000, 0)])
    assert ledger.account_balance(account) == 99_000
    assert ledger.verify_integrity().is_clean


def test_a_reversal_cancels_the_failed_payment_and_leaves_another_recorded_refund_alone(conn) -> None:
    account, ledger = make_account(conn), LedgerService(conn)
    shoes = chart.create_category(conn, name="Shoes", category_type="EXPENSE")[0]
    bought = ledger.record_expense(
        source_account_id=account, category_id=shoes, amount_minor=40_000,
        tx_date=date(2026, 3, 10), idempotency_key="bought", is_provisional=True,
    )  # fmt: skip
    refund = ledger.record_refund(
        dest_account_id=account, original_transaction_id=bought, amount_minor=40_000,
        tx_date=date(2026, 3, 11), idempotency_key="refund", is_provisional=True,
    )  # fmt: skip
    rows = [
        (date(2026, 3, 10), "UPI SHOE SHOP", 40_000, 0),
        (date(2026, 3, 11), "UPI OTHER STORE", 40_000, 0),
        (date(2026, 3, 11), "UPI REVERSAL OTHER STORE", 0, 40_000),
    ]
    commit_rows(conn, account, rows)
    status = dict(conn.execute("SELECT id, review_status FROM transactions").fetchall())
    assert status[refund] == "PROVISIONAL"
    assert status[bought] != "SUPERSEDED"
    failed = conn.execute(
        "SELECT review_status FROM transactions WHERE direction = 'DEBIT' AND amount_minor = 40000 "
        "AND description = 'UPI OTHER STORE'"
    ).fetchall()
    assert [row["review_status"] for row in failed] == ["SUPERSEDED"]
    assert ledger.verify_integrity().is_clean


def test_a_credit_the_bank_calls_a_reversal_confirms_the_recorded_refund(conn) -> None:
    account, ledger = make_account(conn), LedgerService(conn)
    shoes = chart.create_category(conn, name="Shoes", category_type="EXPENSE")[0]
    bought = ledger.record_expense(
        source_account_id=account, category_id=shoes, amount_minor=40_000,
        tx_date=date(2026, 3, 10), idempotency_key="bought", is_provisional=True,
    )  # fmt: skip
    refund = ledger.record_refund(
        dest_account_id=account, original_transaction_id=bought, amount_minor=40_000,
        tx_date=date(2026, 3, 11), idempotency_key="refund", is_provisional=True,
    )  # fmt: skip
    rows = [
        (date(2026, 3, 10), "UPI SHOE SHOP", 40_000, 0),
        (date(2026, 3, 11), "UPI REVERSAL SHOE SHOP", 0, 40_000),
    ]
    commit_rows(conn, account, rows)
    assert ledger.account_balance(account) == 100_000
    credits = conn.execute(
        "SELECT id, review_status FROM transactions WHERE direction = 'CREDIT' AND amount_minor = 40000"
    ).fetchall()
    assert [credit["id"] for credit in credits] == [refund]
    assert credits[0]["review_status"] != "PROVISIONAL"
    assert ledger.verify_integrity().is_clean
