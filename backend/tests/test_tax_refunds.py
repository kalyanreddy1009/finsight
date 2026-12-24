import csv
import io
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.finance import chart, plan_queries
from app.finance.ledger_service import LedgerService, SplitShareSpec
from tests.api_helpers import API, ApiEnv, build_env

YEAR_START = date(2026, 1, 1)
YEAR_END = date(2026, 12, 31)
EXPENSE_DAY = date(2026, 7, 1)
PREMIUM = 100_000


@pytest.fixture
def ledger(conn: sqlite3.Connection) -> LedgerService:
    return LedgerService(conn)


@pytest.fixture
def bank(conn: sqlite3.Connection) -> str:
    return chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")


@pytest.fixture
def premium(conn: sqlite3.Connection, ledger: LedgerService, bank: str) -> str:
    category_id, _ = chart.create_category(
        conn, name="Insurance", category_type="EXPENSE", default_tax_section="80D"
    )
    return ledger.record_expense(
        source_account_id=bank,
        category_id=category_id,
        amount_minor=PREMIUM,
        tx_date=EXPENSE_DAY,
        idempotency_key="premium",
        description="Health plan",
    )


def refund(ledger: LedgerService, bank: str, original: str, amount: int, day: date, key: str) -> str:
    return ledger.record_refund(
        dest_account_id=bank,
        original_transaction_id=original,
        amount_minor=amount,
        tx_date=day,
        idempotency_key=key,
    )


def entry_of(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def totals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return plan_queries.tax_section_totals(conn, YEAR_START, YEAR_END)


def items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return plan_queries.tax_items(conn, YEAR_START, YEAR_END)


def test_partial_refund_reduces_the_section_total_and_the_item(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    refund(ledger, bank, premium, 30_000, date(2026, 7, 10), "r1")
    assert totals(conn) == [{"tax_section": "80D", "total_minor": 70_000, "transaction_count": 1}]
    assert [item["amount_minor"] for item in items(conn)] == [70_000]


def test_two_partial_refunds_add_up(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    refund(ledger, bank, premium, 30_000, date(2026, 7, 10), "r1")
    refund(ledger, bank, premium, 20_000, date(2026, 8, 10), "r2")
    assert totals(conn) == [{"tax_section": "80D", "total_minor": 50_000, "transaction_count": 1}]
    assert [item["amount_minor"] for item in items(conn)] == [50_000]


def test_full_refund_removes_the_row_the_count_and_the_section(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    refund(ledger, bank, premium, PREMIUM, date(2026, 7, 10), "r1")
    assert totals(conn) == []
    assert items(conn) == []


def test_reversed_refund_counts_the_full_amount_again(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    refund_tx = refund(ledger, bank, premium, 30_000, date(2026, 7, 10), "r1")
    ledger.reverse_entry(
        journal_entry_id=entry_of(conn, refund_tx), entry_date=date(2026, 7, 11), idempotency_key="rr"
    )
    assert totals(conn) == [{"tax_section": "80D", "total_minor": PREMIUM, "transaction_count": 1}]
    assert [item["amount_minor"] for item in items(conn)] == [PREMIUM]


def test_refund_dated_in_the_next_year_still_reduces_the_original_year(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    refund(ledger, bank, premium, 30_000, date(2027, 4, 5), "r1")
    assert totals(conn) == [{"tax_section": "80D", "total_minor": 70_000, "transaction_count": 1}]
    assert [item["amount_minor"] for item in items(conn)] == [70_000]


def test_refund_of_a_split_expense_reduces_only_the_user_share(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    category = conn.execute("SELECT category_id FROM transactions WHERE id = ?", (premium,)).fetchone()[0]
    split = ledger.record_expense(
        source_account_id=bank,
        category_id=category,
        amount_minor=50_000,
        tx_date=EXPENSE_DAY,
        idempotency_key="split",
        splits=[SplitShareSpec("Asha", None, 20_000)],
    )
    refund(ledger, bank, split, 10_000, date(2026, 7, 10), "r1")
    assert totals(conn) == [{"tax_section": "80D", "total_minor": 120_000, "transaction_count": 2}]
    assert sorted(item["amount_minor"] for item in items(conn)) == [20_000, PREMIUM]


def test_provisional_refund_reduces_the_total(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    ledger.record_refund(
        dest_account_id=bank,
        original_transaction_id=premium,
        amount_minor=30_000,
        tx_date=date(2026, 7, 10),
        idempotency_key="r1",
        is_provisional=True,
    )
    assert totals(conn) == [{"tax_section": "80D", "total_minor": 70_000, "transaction_count": 1}]


def test_refund_lookup_uses_the_linked_transaction_index(conn: sqlite3.Connection) -> None:
    for sql in (plan_queries._TAX_TOTALS_SQL, plan_queries._TAX_ITEMS_SQL):
        plan = " | ".join(r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", ("2026-01-01",) * 2))
        assert "idx_transactions_linked" in plan
        assert "SCAN r" not in plan


def test_totals_equal_the_sum_of_the_items(
    conn: sqlite3.Connection, ledger: LedgerService, bank: str, premium: str
) -> None:
    other, _ = chart.create_category(
        conn, name="Tuition", category_type="EXPENSE", default_tax_section="80C"
    )
    ledger.record_expense(
        source_account_id=bank,
        category_id=other,
        amount_minor=40_000,
        tx_date=EXPENSE_DAY,
        idempotency_key="fees",
    )
    refund(ledger, bank, premium, 30_000, date(2026, 7, 10), "r1")
    section_totals = {row["tax_section"]: row for row in totals(conn)}
    item_rows = items(conn)
    assert sum(row["total_minor"] for row in section_totals.values()) == sum(
        item["amount_minor"] for item in item_rows
    )
    for section, row in section_totals.items():
        in_section = [item for item in item_rows if item["tax_section"] == section]
        assert row["transaction_count"] == len(in_section)
        assert row["total_minor"] == sum(item["amount_minor"] for item in in_section)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def test_csv_export_shows_the_net_amount_after_a_refund(env: ApiEnv) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    insurance = env.post(
        "/categories", {"name": "Insurance", "category_type": "EXPENSE", "default_tax_section": "80D"}
    )["data"]["id"]
    premium = env.expense(account, insurance, PREMIUM, "2026-07-01")
    env.transaction(
        {
            "kind": "refund",
            "account_id": account,
            "original_transaction_id": premium["id"],
            "amount_minor": 30_000,
            "transaction_date": "2026-07-10",
        }
    )
    response = env.client.get(f"{API}/tax/summary/2026/export")
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.text.removeprefix("\ufeff"))))
    assert ["Grand total", "", "", "", "700.00"] in rows
