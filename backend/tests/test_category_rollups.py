"""Monthly category rollups: the trigger keeps them current at posting; the insights endpoint reads them."""

import random
import shutil
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect, transaction
from app.finance import category_rollups, chart
from app.finance.ledger_service import LedgerService, SplitShareSpec
from app.ingestion.pipeline import get_review, update_row
from tests.api_helpers import API, ApiEnv, build_env, key
from tests.ingestion_fakes import (
    InMemoryDocumentStore,
    add_merchant,
    ingest,
    make_account,
    make_statement,
    upi,
)

DAY = date(2026, 11, 12)
STATEMENT_DAY = date(2026, 3, 10)
BAKERY = upi("222222222222", "BAKERY CORNER", "bakery@ybl")
EDITS = ("split_change", "refund", "reversal", "recategorize")
OPS = ("expense", "split", "refund_reversal", "transfer", "income", *EDITS)


@dataclass(frozen=True)
class World:
    svc: LedgerService
    conn: sqlite3.Connection
    bank: str
    other: str
    dining: str
    dining_ledger: str
    groceries: str
    salary: str


def build_world(conn: sqlite3.Connection) -> World:
    bank = chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")
    other = chart.create_account(conn, name="Bank B", account_class="ASSET", account_subtype="BANK_CURRENT")
    dining, dining_ledger = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    groceries = chart.create_category(conn, name="Groceries", category_type="EXPENSE")[0]
    salary = chart.create_category(conn, name="Salary", category_type="INCOME")[0]
    return World(LedgerService(conn), conn, bank, other, dining, dining_ledger, groceries, salary)


@pytest.fixture
def w(conn: sqlite3.Connection) -> World:
    return build_world(conn)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def expense(w: World, key_: str, amount: int = 50_000, category: str | None = None, day: date = DAY, **extra):
    return w.svc.record_expense(
        source_account_id=w.bank,
        category_id=category or w.dining,
        amount_minor=amount,
        tx_date=day,
        idempotency_key=key_,
        **extra,
    )


def refund(w: World, tx_id: str, amount: int, key_: str, day: date = DAY) -> str:
    return w.svc.record_refund(
        dest_account_id=w.bank,
        original_transaction_id=tx_id,
        amount_minor=amount,
        tx_date=day,
        idempotency_key=key_,
    )


def reverse(w: World, tx_id: str, key_: str, day: date = DAY) -> str:
    return w.svc.reverse_entry(journal_entry_id=entry_of(w.conn, tx_id), entry_date=day, idempotency_key=key_)


def entry_of(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def rollup(conn: sqlite3.Connection, year_month: str, category_id: str) -> tuple[int, ...] | None:
    """(gross, refund, reimbursement, net, tx_count) for one month and category, or None if no row."""
    row = conn.execute(
        "SELECT gross_debit_minor, refund_credit_minor, reimbursement_credit_minor, net_expense_minor, "
        "tx_count FROM monthly_category_rollups WHERE year_month = ? AND category_id = ?",
        (year_month, category_id),
    ).fetchone()
    return None if row is None else tuple(row)


def all_rollups(conn: sqlite3.Connection) -> list[tuple]:
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT year_month, category_id, gross_debit_minor, refund_credit_minor, "
            "reimbursement_credit_minor, net_expense_minor, tx_count FROM monthly_category_rollups"
        )
    ]


# ------------------------------------------------------------------ posting rules


def test_expense_counts_in_its_month_and_category(w: World) -> None:
    expense(w, "e1", 50_000)
    assert rollup(w.conn, "2026-11", w.dining) == (50_000, 0, 0, 50_000, 1)


def test_split_expense_counts_only_the_owners_share(w: World) -> None:
    specs = [SplitShareSpec("Asha", "asha@upi", 40_000), SplitShareSpec("Ravi", None, 40_000)]
    expense(w, "s1", 120_000, splits=specs)
    assert rollup(w.conn, "2026-11", w.dining) == (40_000, 0, 0, 40_000, 1)


def test_refund_is_a_refund_credit_that_nets_the_expense(w: World) -> None:
    tx = expense(w, "e1", 50_000)
    refund(w, tx, 20_000, "r1")
    assert rollup(w.conn, "2026-11", w.dining) == (50_000, 20_000, 0, 30_000, 2)


def test_reversing_an_expense_reduces_gross_and_net(w: World) -> None:
    tx = expense(w, "e1", 50_000)
    reverse(w, tx, "rev1")
    assert rollup(w.conn, "2026-11", w.dining) == (0, 0, 0, 0, 2)


def test_reversing_a_refund_restores_the_refund_amount(w: World) -> None:
    tx = expense(w, "e1", 50_000)
    refund_tx = refund(w, tx, 20_000, "r1")
    reverse(w, refund_tx, "rev-refund")
    assert rollup(w.conn, "2026-11", w.dining) == (50_000, 0, 0, 50_000, 3)


def test_recategorising_moves_the_amount_in_the_adjustment_month(w: World) -> None:
    tx = expense(w, "e1", 50_000)
    w.svc.recategorize(tx, w.groceries, "cat-1")
    adjustment_month = w.conn.execute(
        "SELECT substr(entry_date, 1, 7) FROM journal_entries WHERE idempotency_key = 'cat-1'"
    ).fetchone()[0]
    assert adjustment_month == "2026-11"
    assert rollup(w.conn, "2026-11", w.dining) == (0, 0, 0, 0, 2)
    assert rollup(w.conn, "2026-11", w.groceries) == (50_000, 0, 0, 50_000, 1)


def test_changing_splits_moves_only_the_share_change(w: World) -> None:
    tx = expense(w, "e1", 120_000)
    specs = [SplitShareSpec("Asha", None, 40_000), SplitShareSpec("Ravi", None, 40_000)]
    w.svc.replace_splits(tx, specs, "split-1")
    assert rollup(w.conn, "2026-11", w.dining) == (40_000, 0, 0, 40_000, 2)


def test_income_and_transfers_leave_the_table_alone(w: World) -> None:
    w.svc.record_income(
        dest_account_id=w.bank, category_id=w.salary, amount_minor=500_000, tx_date=DAY, idempotency_key="i1"
    )
    w.svc.record_transfer(
        from_account_id=w.bank, to_account_id=w.other, amount_minor=10_000, tx_date=DAY, idempotency_key="t1"
    )
    assert all_rollups(w.conn) == []


def test_month_boundaries_put_each_expense_in_its_own_month(w: World) -> None:
    expense(w, "a", 1_000, day=date(2026, 10, 31))
    expense(w, "b", 2_000, day=date(2026, 11, 1))
    expense(w, "c", 4_000, day=date(2026, 11, 30))
    assert rollup(w.conn, "2026-10", w.dining) == (1_000, 0, 0, 1_000, 1)
    assert rollup(w.conn, "2026-11", w.dining) == (6_000, 0, 0, 6_000, 2)


def test_draft_entry_does_not_count(w: World) -> None:
    w.conn.execute(
        "INSERT INTO journal_entries (id, entry_date, entry_type, idempotency_key) "
        "VALUES ('draft-1', ?, 'STANDARD', 'draft-1')",
        (DAY.isoformat(),),
    )
    w.conn.execute(
        "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor) VALUES "
        "('draft-line-1', 'draft-1', ?, 5000), ('draft-line-2', 'draft-1', ?, -5000)",
        (w.dining_ledger, w.bank),
    )
    assert all_rollups(w.conn) == []
    assert category_rollups.mismatches(w.conn) == ()


def test_failed_post_inside_a_transaction_leaves_nothing_behind(w: World) -> None:
    with pytest.raises(RuntimeError), transaction(w.conn):
        expense(w, "boom", 50_000)
        raise RuntimeError("late failure")
    assert all_rollups(w.conn) == []
    assert w.conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 0


def test_statement_commit_through_the_api_publishes_the_totals(env: ApiEnv) -> None:
    with env.db() as conn:
        account = make_account(conn)
        food = chart.create_category(conn, name="Bakery goods", category_type="EXPENSE")[0]
        add_merchant(conn, "Bakery Corner", food, vpas=["bakery@ybl"])
        parsed = make_statement([(STATEMENT_DAY, BAKERY, 25_000, 0)])
        result = ingest(conn, account, parsed, InMemoryDocumentStore())
        for row in get_review(conn, result.statement_id).rows:
            if row["row_status"] == "PENDING_REVIEW":
                update_row(conn, row["id"], row_status="USER_APPROVED")
    body = env.post(f"/statements/{result.statement_id}/commit", {}, **key())
    assert body["data"]["committed_count"] == 1
    with env.db() as conn:
        assert rollup(conn, "2026-03", food) == (25_000, 0, 0, 25_000, 1)


# ------------------------------------------------------------------ backfill


def post_varied_entries(w: World) -> None:
    split = expense(
        w,
        "split",
        120_000,
        w.groceries,
        splits=[SplitShareSpec("Asha", None, 40_000), SplitShareSpec("Ravi", None, 40_000)],
    )
    first = expense(w, "e1", 50_000)
    refund(w, first, 20_000, "r1")
    returned = refund(w, first, 5_000, "r2")
    reverse(w, returned, "rev-r2", date(2026, 12, 3))
    third = expense(w, "e3", 30_000)
    reverse(w, third, "rev3")
    fourth = expense(w, "e4", 70_000)
    w.svc.recategorize(fourth, w.groceries, "c4")
    w.svc.replace_splits(split, [SplitShareSpec("Ravi", None, 20_000)], "sp2")
    w.svc.record_income(
        dest_account_id=w.bank, category_id=w.salary, amount_minor=500_000, tx_date=DAY, idempotency_key="inc"
    )
    w.svc.record_transfer(
        from_account_id=w.bank, to_account_id=w.other, amount_minor=10_000, tx_date=DAY, idempotency_key="xf"
    )


def test_backfill_from_migration_0014_matches_a_fresh_calculation(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name < "0015":
            shutil.copy(path, migrations / path.name)
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, migrations)
    seed_system_accounts(conn)
    w = build_world(conn)
    post_varied_entries(w)
    assert all_rollups(conn) == []
    assert apply_migrations(conn, MIGRATIONS_DIR) == [
        "0015_category_rollups",
        "0016_scanned_statements",
        "0017_statement_account_numbers",
        "0018_statement_discard_event",
        "0019_unverified_statement_balances",
        "0020_investments",
    ]
    assert category_rollups.mismatches(conn) == ()
    assert rollup(conn, "2026-11", w.dining) == (50_000, 25_000, 0, 25_000, 7)
    assert rollup(conn, "2026-12", w.dining) == (0, -5_000, 0, 5_000, 1)
    assert rollup(conn, "2026-11", w.groceries) == (170_000, 0, 0, 170_000, 3)
    conn.close()


# ------------------------------------------------------------------ integrity


def test_verify_integrity_reports_a_hand_edited_rollup(w: World) -> None:
    expense(w, "e1", 50_000)
    assert w.svc.verify_integrity().is_clean
    w.conn.execute("UPDATE monthly_category_rollups SET net_expense_minor = 1")
    report = w.svc.verify_integrity()
    assert report.stale_category_rollups == (("2026-11", w.dining),)
    assert not report.is_clean


def test_verify_integrity_reports_a_missing_rollup(w: World) -> None:
    expense(w, "e1", 50_000)
    w.conn.execute("DELETE FROM monthly_category_rollups")
    assert w.svc.verify_integrity().stale_category_rollups == (("2026-11", w.dining),)


def test_verify_integrity_reports_an_extra_rollup(w: World) -> None:
    expense(w, "e1", 50_000)
    w.conn.execute(
        "INSERT INTO monthly_category_rollups (year_month, category_id, net_expense_minor, "
        "gross_debit_minor, tx_count) VALUES ('2026-09', ?, 1, 1, 1)",
        (w.groceries,),
    )
    assert w.svc.verify_integrity().stale_category_rollups == (("2026-09", w.groceries),)


# ------------------------------------------------------------------ randomised


def random_operation(
    w: World, rng: random.Random, index: int, expenses: list[str], refunds: list[str]
) -> tuple[str, bool]:
    """Attempt one random operation; return (kind, accepted). Ledger refusals are expected."""
    op = rng.choice(OPS)
    if (op in EDITS and not expenses) or (op == "refund_reversal" and not refunds):
        op = "expense"
    key_ = f"op-{index}"
    day = date(2026, 9, 1) + timedelta(days=rng.randrange(91))
    amount = rng.randint(1_000, 200_000)
    target = rng.choice(expenses) if expenses else ""
    try:
        if op == "expense":
            expenses.append(expense(w, key_, amount, rng.choice([w.dining, w.groceries]), day))
        elif op == "split":
            specs = [SplitShareSpec("Asha", None, rng.randint(1_000, amount // 2))]
            expenses.append(expense(w, key_, amount, rng.choice([w.dining, w.groceries]), day, splits=specs))
        elif op == "refund":
            refunds.append(refund(w, target, rng.randint(1, 5_000), key_, day))
        elif op == "refund_reversal":
            reverse(w, refunds.pop(), key_, day)
        elif op == "reversal":
            reverse(w, target, key_, day)
        elif op == "recategorize":
            w.svc.recategorize(target, rng.choice([w.dining, w.groceries]), key_)
        elif op == "split_change":
            w.svc.replace_splits(target, [SplitShareSpec("Ravi", None, rng.randint(1, 1_000))], key_)
        elif op == "transfer":
            w.svc.record_transfer(
                from_account_id=w.bank, to_account_id=w.other, amount_minor=amount, tx_date=day,
                idempotency_key=key_,
            )  # fmt: skip
        else:
            w.svc.record_income(
                dest_account_id=w.bank, category_id=w.salary, amount_minor=amount, tx_date=day,
                idempotency_key=key_,
            )  # fmt: skip
    except ValueError:
        return op, False
    return op, True


def test_two_hundred_random_operations_keep_the_table_exact(w: World) -> None:
    rng = random.Random(20261224)
    expenses: list[str] = []
    refunds: list[str] = []
    outcomes = [random_operation(w, rng, index, expenses, refunds) for index in range(200)]
    accepted = Counter(op for op, ok in outcomes if ok)
    assert set(accepted) == set(OPS)
    assert sum(accepted.values()) > 120
    assert category_rollups.mismatches(w.conn) == ()
    for _, _, gross, refund_credit, reimbursement, net, _ in all_rollups(w.conn):
        assert gross - refund_credit - reimbursement == net
    assert w.svc.verify_integrity().is_clean


# ------------------------------------------------------------------ endpoint


def get_categories(env: ApiEnv, months: str | None = None):  # noqa: ANN201
    suffix = "" if months is None else f"?months={months}"
    return env.client.get(f"{API}/insights/categories{suffix}")


def categories_data(env: ApiEnv, months: str | None = None) -> dict:
    response = get_categories(env, months)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_categories_requires_authentication(env: ApiEnv) -> None:
    assert env.anon.get(f"{API}/insights/categories").status_code == 401


@pytest.mark.parametrize(("months", "length"), [(None, 6), ("1", 1), ("6", 6), ("60", 60)])
def test_categories_month_counts(env: ApiEnv, months: str | None, length: int) -> None:
    assert len(categories_data(env, months)["months"]) == length


@pytest.mark.parametrize("months", ["0", "61", "text"])
def test_categories_rejects_out_of_range_months(env: ApiEnv, months: str) -> None:
    assert get_categories(env, months).status_code == 422


def test_categories_empty_ledger(env: ApiEnv) -> None:
    data = categories_data(env)
    assert data["months"] == ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    assert data["categories"] == []


def test_months_span_the_year_change(w: World) -> None:
    expense(w, "dec", 7_000, day=date(2026, 12, 20))
    data = category_rollups.monthly_totals(w.conn, date(2027, 1, 5), 3)
    assert data["months"] == ["2026-11", "2026-12", "2027-01"]
    assert data["categories"][0]["monthly_minor"] == [0, 7_000, 0]


def seed_spending(env: ApiEnv) -> dict[str, str]:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    ids = {"bank": account, "rent": env.category("Rent"), "food": env.category("Food")}
    ids["fun"] = env.category("Fun")
    env.expense(account, ids["rent"], 2_000_000, "2026-10-01")
    env.expense(account, ids["food"], 100_000, "2026-10-10")
    env.expense(account, ids["rent"], 2_000_000, "2026-11-01")
    env.expense(account, ids["food"], 300_000, "2026-11-05")
    env.expense(account, ids["fun"], 20_000, "2026-11-10")
    env.expense(account, env.category("Unused"), 1_000, "2026-05-01")
    return ids


def test_categories_are_sorted_and_line_up_with_the_months(env: ApiEnv) -> None:
    seed_spending(env)
    data = categories_data(env)
    names = [c["name"] for c in data["categories"]]
    assert names == ["Rent", "Food", "Fun"]
    rent = data["categories"][0]
    assert rent["total_minor"] == 4_000_000
    assert rent["monthly_minor"] == [0, 0, 0, 0, 2_000_000, 2_000_000]


def test_categories_net_per_month_equals_the_summary_expense_trend(env: ApiEnv) -> None:
    seed_spending(env)
    trend = env.client.get(f"{API}/insights/summary?months=6").json()["data"]["trend"]
    data = categories_data(env, "6")
    assert data["months"] == [row["year_month"] for row in trend]
    per_month = [sum(c["monthly_minor"][i] for c in data["categories"]) for i in range(6)]
    assert per_month == [row["expense_minor"] for row in trend]
