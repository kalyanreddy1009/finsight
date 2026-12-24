import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from app.database import seed
from app.finance.ledger_service import LedgerService, SplitShareSpec
from app.ingestion.rule_categorizer import categorize
from tests.api_helpers import API, ApiEnv, build_env
from tests.ingestion_fakes import add_merchant

DAY = "2026-11-12"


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
