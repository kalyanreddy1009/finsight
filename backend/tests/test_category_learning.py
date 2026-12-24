import shutil
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from app.database import seed
from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect
from app.finance import chart
from app.finance.ledger_service import LedgerService, SplitShareSpec
from app.ingestion.pipeline import get_review, get_statement_row, update_row
from app.ingestion.rule_categorizer import categorize
from app.ingestion.statement_commit import commit_statement
from tests.api_helpers import API, ApiEnv, build_env, key
from tests.ingestion_fakes import (
    InMemoryDocumentStore,
    add_merchant,
    ingest,
    make_account,
    make_statement,
    upi,
)

DAY = "2026-11-12"
D = date(2026, 3, 10)
KESTREL_VPA = "kestrel@ybl"
KESTREL_DR = upi("222222222222", "KESTREL FOODS", KESTREL_VPA)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def world(env: ApiEnv) -> dict[str, str]:
    return {
        "bank": env.account("HDFC", opening_balance_minor=1_000_000, opening_date="2026-11-01"),
        "dining": env.category("Dining"),
        "travel": env.category("Travel"),
        "groceries": env.category("Groceries"),
        "salary": env.category("Salary", "INCOME"),
        "bonus": env.category("Bonus", "INCOME"),
    }


def insert_merchant(env: ApiEnv, name: str, default_category_id: str | None = None) -> str:
    with env.db() as conn:
        return add_merchant(conn, name, default_category_id, aliases=[name.upper()])


def default_of(env: ApiEnv, merchant_id: str) -> str | None:
    rows = env.sql("SELECT default_category_id FROM merchants WHERE id = ?", (merchant_id,))
    return rows[0][0]


def spend(
    env: ApiEnv,
    account_id: str,
    category_id: str,
    description: str,
    *,
    merchant_id: str | None = None,
    amount_minor: int = 10_000,
    splits: list[SplitShareSpec] | None = None,
) -> str:
    with env.db() as conn:
        LedgerService(conn).record_expense(
            source_account_id=account_id,
            category_id=category_id,
            amount_minor=amount_minor,
            tx_date=date.fromisoformat(DAY),
            idempotency_key=str(uuid.uuid4()),
            description=description,
            clean_description=description,
            merchant_id=merchant_id,
            splits=splits,
        )
    return tx_id(env, description)


def tx_id(env: ApiEnv, description: str) -> str:
    return env.sql("SELECT id FROM transactions WHERE description = ?", (description,))[0][0]


def correct(env: ApiEnv, transaction_id: str, category_id: str) -> None:
    version = env.client.get(f"{API}/transactions/{transaction_id}").json()["data"]["version"]
    response = env.client.patch(
        f"{API}/transactions/{transaction_id}",
        json={"category_id": category_id},
        headers={"If-Match": str(version)},
    )
    assert response.status_code == 200, response.text


# ------------------------------------------------------- no default / uncategorised


def test_merchant_without_default_learns_from_first_correction(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    assert default_of(env, merchant) is None
    correct(env, tx, world["dining"])
    assert default_of(env, merchant) == world["dining"]


def test_merchant_with_uncategorised_default_learns_from_first_correction(
    env: ApiEnv, world: dict[str, str]
) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID)
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    assert default_of(env, merchant) == world["dining"]


def test_correcting_to_uncategorised_learns_nothing(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["dining"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    correct(env, tx, seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID)
    assert default_of(env, merchant) is None


def test_setting_the_category_it_already_has_learns_nothing(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["dining"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    assert default_of(env, merchant) is None


# ------------------------------------------------------- merchant with a default


def test_default_switches_only_after_two_corrections_on_different_transactions(
    env: ApiEnv, world: dict[str, str]
) -> None:
    merchant = insert_merchant(env, "Harbor Mart", world["groceries"])
    first = spend(env, world["bank"], world["groceries"], "HARBOR MART 1", merchant_id=merchant)
    second = spend(env, world["bank"], world["groceries"], "HARBOR MART 2", merchant_id=merchant)
    correct(env, first, world["dining"])
    assert default_of(env, merchant) == world["groceries"]
    correct(env, second, world["dining"])
    assert default_of(env, merchant) == world["dining"]


def test_two_corrections_of_the_same_transaction_count_once(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Harbor Mart", world["groceries"])
    tx = spend(env, world["bank"], world["groceries"], "HARBOR MART 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    correct(env, tx, world["travel"])
    correct(env, tx, world["dining"])
    assert default_of(env, merchant) == world["groceries"]


def test_corrections_to_two_different_categories_do_not_switch(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Harbor Mart", world["groceries"])
    first = spend(env, world["bank"], world["groceries"], "HARBOR MART 1", merchant_id=merchant)
    second = spend(env, world["bank"], world["groceries"], "HARBOR MART 2", merchant_id=merchant)
    correct(env, first, world["dining"])
    correct(env, second, world["travel"])
    assert default_of(env, merchant) == world["groceries"]


def test_old_corrections_do_not_let_one_new_correction_switch(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Harbor Mart", world["groceries"])
    txs = [
        spend(env, world["bank"], world["groceries"], f"HARBOR MART {n}", merchant_id=merchant)
        for n in range(5)
    ]
    correct(env, txs[0], world["dining"])
    correct(env, txs[1], world["dining"])
    assert default_of(env, merchant) == world["dining"]
    correct(env, txs[2], world["travel"])
    correct(env, txs[3], world["travel"])
    assert default_of(env, merchant) == world["travel"]
    correct(env, txs[4], world["dining"])
    assert default_of(env, merchant) == world["travel"]


def test_fully_split_expense_counts_as_a_correction(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Harbor Mart", world["groceries"])
    first = spend(env, world["bank"], world["groceries"], "HARBOR MART 1", merchant_id=merchant)
    split_all = spend(
        env,
        world["bank"],
        world["groceries"],
        "HARBOR MART 2",
        merchant_id=merchant,
        splits=[SplitShareSpec("Asha", None, 10_000)],
    )
    correct(env, first, world["dining"])
    correct(env, split_all, world["dining"])
    assert default_of(env, merchant) == world["dining"]


# ------------------------------------------------------- rows that never learn


def test_income_learns_nothing(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Acme")
    with env.db() as conn:
        LedgerService(conn).record_income(
            dest_account_id=world["bank"],
            category_id=world["salary"],
            amount_minor=10_000,
            tx_date=date.fromisoformat(DAY),
            idempotency_key=str(uuid.uuid4()),
            description="ACME PAY",
            clean_description="ACME PAY",
            merchant_id=merchant,
        )
    tx = tx_id(env, "ACME PAY")
    correct(env, tx, world["bonus"])
    assert default_of(env, merchant) is None


def test_expense_without_merchant_learns_nothing(env: ApiEnv, world: dict[str, str]) -> None:
    tx = spend(env, world["bank"], world["groceries"], "CASH SHOP")
    correct(env, tx, world["dining"])
    count = env.sql("SELECT COUNT(*) FROM merchants WHERE default_category_id IS NOT NULL")[0][0]
    assert count == 0


# ------------------------------------------------------- failure and end to end


def test_failed_patch_rolls_back_the_learned_default(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    response = env.client.patch(
        f"{API}/transactions/{tx}",
        json={
            "category_id": world["dining"],
            "splits": [{"counterparty_name": "A", "owed_amount_minor": 99_999}],
        },
        headers={"If-Match": "1"},
    )
    assert response.status_code == 422, response.text
    assert default_of(env, merchant) is None


def test_learned_category_applies_to_new_statement_rows(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS ORDER 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    with env.db() as conn:
        match = categorize(
            conn, clean_description="KESTREL FOODS ORDER 2", extracted_vpa=None, direction="DEBIT"
        )
    assert (match.merchant_id, match.category_id) == (merchant, world["dining"])


def count_log(env: ApiEnv) -> int:
    return env.sql("SELECT COUNT(*) FROM category_corrections")[0][0]


def split_edit(env: ApiEnv, transaction_id: str) -> None:
    version = env.client.get(f"{API}/transactions/{transaction_id}").json()["data"]["version"]
    response = env.client.patch(
        f"{API}/transactions/{transaction_id}",
        json={"splits": [{"counterparty_name": "Asha", "owed_amount_minor": 3_000}]},
        headers={"If-Match": str(version)},
    )
    assert response.status_code == 200, response.text


# ------------------------------------------------------- undo of a mis-tap


def test_mis_tap_is_undone_by_correcting_back(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    assert default_of(env, merchant) == world["dining"]
    correct(env, tx, world["groceries"])
    assert default_of(env, merchant) == world["groceries"]


def test_mis_tap_to_uncategorised_clears_the_default(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    correct(env, tx, world["dining"])
    correct(env, tx, seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID)
    assert default_of(env, merchant) is None


def test_undo_does_not_apply_when_another_live_correction_exists(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    first = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    second = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 2", merchant_id=merchant)
    correct(env, first, world["dining"])
    correct(env, second, world["dining"])
    correct(env, first, world["groceries"])
    assert default_of(env, merchant) == world["dining"]


def test_undo_does_not_apply_to_a_default_this_correction_did_not_teach(
    env: ApiEnv, world: dict[str, str]
) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", world["dining"])
    tx = spend(env, world["bank"], world["dining"], "KESTREL FOODS 1", merchant_id=merchant)
    correct(env, tx, world["groceries"])
    assert default_of(env, merchant) == world["dining"]


def test_reversed_correction_does_not_count_toward_a_switch(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", world["groceries"])
    first = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    second = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 2", merchant_id=merchant)
    correct(env, first, world["dining"])
    reversed_ = env.client.post(f"{API}/transactions/{first}/reverse", headers=key())
    assert reversed_.status_code in (200, 201), reversed_.text
    correct(env, second, world["dining"])
    assert default_of(env, merchant) == world["groceries"]


def test_older_correction_made_newest_again_switches_the_shop(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", world["groceries"])
    a = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    b = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 2", merchant_id=merchant)
    c = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 3", merchant_id=merchant)
    correct(env, a, world["dining"])
    correct(env, b, world["travel"])
    correct(env, a, world["travel"])
    correct(env, a, world["dining"])
    correct(env, c, world["dining"])
    assert default_of(env, merchant) == world["dining"]


def test_split_edit_does_not_change_a_corrections_rank(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", world["groceries"])
    a = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    b = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 2", merchant_id=merchant)
    c = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 3", merchant_id=merchant)
    correct(env, a, world["dining"])
    correct(env, b, world["travel"])
    split_edit(env, a)
    correct(env, c, world["dining"])
    assert default_of(env, merchant) == world["groceries"]


def test_fully_split_correction_between_two_dining_corrections_does_not_switch(
    env: ApiEnv, world: dict[str, str]
) -> None:
    merchant = insert_merchant(env, "Kestrel Foods", world["groceries"])
    a = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    b = spend(
        env, world["bank"], world["groceries"], "KESTREL FOODS 2", merchant_id=merchant,
        splits=[SplitShareSpec("Asha", None, 10_000)],
    )  # fmt: skip
    c = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 3", merchant_id=merchant)
    correct(env, a, world["dining"])
    correct(env, b, world["travel"])
    correct(env, c, world["dining"])
    assert default_of(env, merchant) == world["groceries"]


def test_stale_version_conflict_teaches_nothing(env: ApiEnv, world: dict[str, str]) -> None:
    merchant = insert_merchant(env, "Kestrel Foods")
    tx = spend(env, world["bank"], world["groceries"], "KESTREL FOODS 1", merchant_id=merchant)
    response = env.client.patch(
        f"{API}/transactions/{tx}", json={"category_id": world["dining"]}, headers={"If-Match": "99"}
    )
    assert response.status_code == 409, response.text
    assert default_of(env, merchant) is None
    assert count_log(env) == 0


# ------------------------------------------------------- statement review


def only_row(conn, statement_id: str) -> dict:
    rows = get_review(conn, statement_id).rows
    assert len(rows) == 1
    return rows[0]


def stmt_default(conn, merchant_id: str) -> str | None:
    return conn.execute("SELECT default_category_id FROM merchants WHERE id = ?", (merchant_id,)).fetchone()[
        0
    ]


def stage(conn, account: str, store: InMemoryDocumentStore, rows) -> str:
    return ingest(conn, account, make_statement(rows), store).statement_id


def approve_pending(conn, statement_id: str) -> None:
    for row in get_review(conn, statement_id).rows:
        if row["row_status"] == "PENDING_REVIEW":
            update_row(conn, row["id"], row_status="USER_APPROVED")


@pytest.fixture
def cats(conn) -> dict[str, str]:
    return {
        name: chart.create_category(conn, name=name, category_type="EXPENSE")[0]
        for name in ("Dining", "Groceries", "Travel")
    }


@pytest.fixture
def account(conn) -> str:
    return make_account(conn)


@pytest.fixture
def store() -> InMemoryDocumentStore:
    return InMemoryDocumentStore()


def test_changed_statement_row_teaches_the_shop_at_commit_only(conn, account, store, cats) -> None:
    merchant = add_merchant(conn, "Kestrel Foods", None, vpas=[KESTREL_VPA])
    statement_id = stage(conn, account, store, [(D, KESTREL_DR, 25_000, 0)])
    update_row(conn, only_row(conn, statement_id)["id"], suggested_category_id=cats["Dining"])
    assert stmt_default(conn, merchant) is None
    approve_pending(conn, statement_id)
    commit_statement(conn, statement_id, idempotency_key="k")
    assert stmt_default(conn, merchant) == cats["Dining"]


def test_unchanged_statement_row_teaches_nothing(conn, account, store, cats) -> None:
    merchant = add_merchant(conn, "Kestrel Foods", None, vpas=[KESTREL_VPA])
    statement_id = stage(conn, account, store, [(D, KESTREL_DR, 25_000, 0)])
    approve_pending(conn, statement_id)
    commit_statement(conn, statement_id, idempotency_key="k")
    assert stmt_default(conn, merchant) is None


def test_two_changed_rows_of_one_shop_switch_a_preset_default(conn, account, store, cats) -> None:
    merchant = add_merchant(conn, "Kestrel Foods", cats["Groceries"], vpas=[KESTREL_VPA])
    statement_id = stage(
        conn, account, store, [(D, KESTREL_DR, 25_000, 0), (date(2026, 3, 11), KESTREL_DR, 30_000, 0)]
    )
    for row in get_review(conn, statement_id).rows:
        update_row(conn, row["id"], suggested_category_id=cats["Dining"])
    approve_pending(conn, statement_id)
    commit_statement(conn, statement_id, idempotency_key="k")
    assert stmt_default(conn, merchant) == cats["Dining"]


def test_changed_row_that_upgrades_a_provisional_teaches_nothing(conn, account, store, cats) -> None:
    merchant = add_merchant(conn, "Kestrel Foods", None, vpas=[KESTREL_VPA])
    provisional = LedgerService(conn).record_expense(
        source_account_id=account, category_id=cats["Groceries"], amount_minor=25_000, tx_date=D,
        idempotency_key="quick", is_provisional=True, merchant_id=merchant,
    )  # fmt: skip
    statement_id = stage(conn, account, store, [(D, KESTREL_DR, 25_000, 0)])
    row = only_row(conn, statement_id)
    assert row["provisional_match_transaction_id"] == provisional
    update_row(conn, row["id"], suggested_category_id=cats["Dining"])
    approve_pending(conn, statement_id)
    commit_statement(conn, statement_id, idempotency_key="k")
    assert stmt_default(conn, merchant) is None


def test_rejected_changed_row_teaches_nothing(conn, account, store, cats) -> None:
    merchant = add_merchant(conn, "Kestrel Foods", None, vpas=[KESTREL_VPA])
    statement_id = stage(conn, account, store, [(D, KESTREL_DR, 25_000, 0)])
    row = only_row(conn, statement_id)
    update_row(conn, row["id"], suggested_category_id=cats["Dining"])
    update_row(conn, row["id"], row_status="REJECTED")
    approve_pending(conn, statement_id)
    commit_statement(conn, statement_id, idempotency_key="k")
    assert stmt_default(conn, merchant) is None


def test_review_responses_do_not_expose_category_corrected(conn, account, store, cats) -> None:
    add_merchant(conn, "Kestrel Foods", None, vpas=[KESTREL_VPA])
    statement_id = stage(conn, account, store, [(D, KESTREL_DR, 25_000, 0)])
    row_id = only_row(conn, statement_id)["id"]
    update_row(conn, row_id, suggested_category_id=cats["Dining"])
    assert (
        conn.execute("SELECT category_corrected FROM statement_rows WHERE id = ?", (row_id,)).fetchone()[0]
        == 1
    )
    assert "category_corrected" not in only_row(conn, statement_id)
    assert "category_corrected" not in get_statement_row(conn, row_id)


# ------------------------------------------------------- migration 0012


def _copy_migrations(target: Path, up_to: str) -> None:
    target.mkdir(exist_ok=True)
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= up_to:
            shutil.copy(path, target / path.name)


def test_migration_0012_backfills_the_log_in_correction_order(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _copy_migrations(migrations, "0011")
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, migrations)
    seed.seed_system_accounts(conn)
    bank = chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")
    dining, _ = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    groceries, _ = chart.create_category(conn, name="Groceries", category_type="EXPENSE")
    merchant = add_merchant(conn, "Kestrel Foods", groceries)
    ledger = LedgerService(conn)
    first, second = (
        ledger.record_expense(
            source_account_id=bank,
            category_id=dining,
            amount_minor=1_000,
            tx_date=D,
            idempotency_key=f"e{n}",
            description=f"KESTREL {n}",
            clean_description=f"KESTREL {n}",
            merchant_id=merchant,
        )  # fmt: skip
        for n in (1, 2)
    )
    ledger.recategorize(first, groceries, f"recategorize:{first}:1")
    ledger.recategorize(second, groceries, f"recategorize:{second}:1")

    _copy_migrations(tmp_path / "migrations", "0012")
    assert apply_migrations(conn, tmp_path / "migrations") == ["0012_category_corrections"]

    log = conn.execute(
        "SELECT transaction_id, taught_default FROM category_corrections ORDER BY id"
    ).fetchall()
    assert [(row[0], row[1]) for row in log] == [(first, 0), (second, 0)]
    assert (
        conn.execute("SELECT default_category_id FROM merchants WHERE id = ?", (merchant,)).fetchone()[0]
        == groceries
    )
    conn.close()
