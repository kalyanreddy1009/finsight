import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.database import seed
from app.finance.ledger_service import LedgerService
from tests.api_helpers import API, ApiEnv, build_env


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def spend(
    env: ApiEnv,
    account_id: str,
    category_id: str,
    amount_minor: int,
    day: str,
    description: str,
    *,
    merchant_id: str | None = None,
) -> None:
    with env.db() as conn:
        LedgerService(conn).record_expense(
            source_account_id=account_id,
            category_id=category_id,
            amount_minor=amount_minor,
            tx_date=date.fromisoformat(day),
            idempotency_key=str(uuid.uuid4()),
            description=description,
            clean_description=description,
            merchant_id=merchant_id,
        )


def set_review_status(env: ApiEnv, description: str, status: str) -> None:
    with env.db() as conn:
        conn.execute("UPDATE transactions SET review_status = ? WHERE description = ?", (status, description))


def insert_merchant(env: ApiEnv, name: str) -> str:
    merchant_id = str(uuid.uuid4())
    with env.db() as conn:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id


def review(env: ApiEnv, query: str = "") -> Any:
    response = env.client.get(f"{API}/merchants/review{query}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def post_alias(env: ApiEnv, key: str, name: str) -> Any:
    return env.client.post(
        f"{API}/merchants/aliases", json={"descriptor_key": key, "merchant_name": name}
    )


def merchant_of(env: ApiEnv, description: str) -> str | None:
    row = env.sql("SELECT merchant_id FROM transactions WHERE description = ?", (description,))[0]
    return row["merchant_id"]


def journal_line_snapshot(env: ApiEnv) -> list[tuple[Any, ...]]:
    rows = env.sql(
        "SELECT id, journal_entry_id, account_id, signed_amount_minor FROM journal_lines ORDER BY id"
    )
    return [tuple(r) for r in rows]


@pytest.fixture
def bank_and_food(env: ApiEnv) -> tuple[str, str]:
    return env.account("Bank"), env.category("Food")


# ----------------------------------------------------------------- auth


def test_merchant_routes_require_authentication(env: ApiEnv):
    body = {"descriptor_key": "RANDOM CAFE", "merchant_name": "Random Cafe"}
    assert env.anon.get(f"{API}/merchants").status_code == 401
    assert env.anon.get(f"{API}/merchants/review").status_code == 401
    assert env.anon.post(f"{API}/merchants/aliases", json=body).status_code == 401


# ---------------------------------------------------------- merchant list


def test_merchant_list_is_sorted_by_name_with_counts(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    with env.db() as conn:
        seed.seed_merchant_library(conn)
    swiggy = next(m for m in env.client.get(f"{API}/merchants").json()["data"] if m["name"] == "Swiggy")
    spend(env, account, food, 25_000, "2026-11-03", "SWIGGY ORDER", merchant_id=swiggy["id"])

    data = env.client.get(f"{API}/merchants").json()["data"]
    names = [m["name"] for m in data]
    assert names == sorted(names, key=str.lower)
    swiggy = next(m for m in data if m["name"] == "Swiggy")
    assert swiggy["alias_count"] == 3
    assert swiggy["transaction_count"] == 1
    assert set(swiggy) == {"id", "name", "alias_count", "transaction_count"}


# ----------------------------------------------------------------- review


def test_review_groups_by_descriptor_key_sorted_by_total(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234")
    spend(env, account, food, 25_000, "2026-11-10", "RANDOM CAFE 1234")
    spend(env, account, food, 90_000, "2026-11-05", "LOCAL MART")

    rows = review(env)
    assert [r["descriptor_key"] for r in rows] == ["LOCAL MART", "RANDOM CAFE"]
    assert rows[1] == {
        "descriptor_key": "RANDOM CAFE",
        "sample_description": "RANDOM CAFE 1234",
        "transaction_count": 2,
        "total_minor": 35_000,
        "last_seen": "2026-11-10",
        "suggestion": None,
    }


def test_review_ignores_superseded_merchant_linked_income_and_empty_keys(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "OLD SHOP")
    set_review_status(env, "OLD SHOP", "SUPERSEDED")
    merchant = insert_merchant(env, "Linked Shop")
    spend(env, account, food, 10_000, "2026-11-01", "LINKED SHOP", merchant_id=merchant)
    spend(env, account, food, 10_000, "2026-11-01", "UPI POS 12345")
    salary = env.category("Salary", "INCOME")
    env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": salary,
            "amount_minor": 500_000,
            "transaction_date": "2026-11-01",
            "description": "ACME PAYROLL",
        }
    )
    assert review(env) == []


def test_review_limit_defaults_to_fifty_and_is_bounded(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    for index in range(3):
        spend(env, account, food, 1_000 * (index + 1), "2026-11-01", f"SHOP NUMBER{chr(65 + index)} ZQ")
    assert len(review(env, "?limit=2")) == 2
    assert len(review(env, "?limit=1")) == 1
    assert len(review(env)) == 3
    for bad in ("?limit=0", "?limit=201", "?limit=abc"):
        assert env.client.get(f"{API}/merchants/review{bad}").status_code == 422


def test_review_suggests_a_close_merchant_name(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    with env.db() as conn:
        seed.seed_merchant_library(conn)
    spend(env, account, food, 40_000, "2026-11-02", "SWIGGYS")
    spend(env, account, food, 40_000, "2026-11-03", "QWERTY LOCAL")

    rows = {r["descriptor_key"]: r for r in review(env)}
    assert rows["SWIGGYS"]["suggestion"] == {
        "merchant_id": env.sql("SELECT id FROM merchants WHERE canonical_name = 'Swiggy'")[0]["id"],
        "merchant_name": "Swiggy",
        "confidence_pct": 92,
    }
    assert rows["QWERTY LOCAL"]["suggestion"] is None


def test_review_suggests_library_alias_contained_in_noisy_key_at_97(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    with env.db() as conn:
        seed.seed_merchant_library(conn)
    spend(env, account, food, 40_000, "2026-11-02", "BUNDL TECHNOLOGIES ORDER 98765")

    rows = review(env)

    swiggy = env.sql("SELECT id FROM merchants WHERE canonical_name = 'Swiggy'")[0]["id"]
    assert rows[0]["descriptor_key"] == "BUNDL TECHNOLOGIES ORDER"
    assert rows[0]["suggestion"] == {"merchant_id": swiggy, "merchant_name": "Swiggy", "confidence_pct": 97}


# ------------------------------------------------------------ alias POST


def test_alias_post_creates_merchant_and_backfills_unlinked_rows(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234")
    spend(env, account, food, 20_000, "2026-11-02", "RANDOM CAFE 9999")
    spend(env, account, food, 30_000, "2026-11-03", "OTHER THING")
    lines_before = journal_line_snapshot(env)

    response = post_alias(env, "RANDOM CAFE", "Random Cafe")

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["merchant_name"] == "Random Cafe"
    assert data["updated_transactions"] == 2
    assert merchant_of(env, "RANDOM CAFE 1234") == data["merchant_id"]
    assert merchant_of(env, "OTHER THING") is None
    assert journal_line_snapshot(env) == lines_before
    assert [r["descriptor_key"] for r in review(env)] == ["OTHER THING"]


def test_alias_post_is_idempotent_for_the_same_merchant(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234")
    first = post_alias(env, "RANDOM CAFE", "Random Cafe").json()["data"]

    again = post_alias(env, "RANDOM CAFE", "random cafe")

    assert again.status_code == 200, again.text
    assert again.json()["data"] == {**first, "updated_transactions": 0}
    count = env.sql("SELECT COUNT(*) AS n FROM merchant_aliases WHERE descriptor_key = 'RANDOM CAFE'")
    assert count[0]["n"] == 1


def test_alias_post_conflicts_when_key_belongs_to_another_merchant(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234")
    post_alias(env, "RANDOM CAFE", "Random Cafe")

    response = post_alias(env, "RANDOM CAFE", "Other Shop")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALIAS_EXISTS"
    assert env.sql("SELECT id FROM merchants WHERE canonical_name = 'Other Shop'") == []


@pytest.mark.parametrize("key", ["random cafe", "RANDOM  CAFE", "PAYU*RANDOM", " RANDOM CAFE", "", "X" * 121])
def test_alias_post_rejects_keys_that_are_not_normalised(env: ApiEnv, key: str):
    response = post_alias(env, key, "Random Cafe")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("name", ["", "   ", "N" * 81])
def test_alias_post_rejects_blank_or_long_merchant_names(env: ApiEnv, name: str):
    assert post_alias(env, "RANDOM CAFE", name).status_code == 422


def test_alias_post_never_touches_rows_that_already_have_a_merchant(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    other = insert_merchant(env, "Other Shop")
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234", merchant_id=other)
    spend(env, account, food, 20_000, "2026-11-02", "RANDOM CAFE 9999")

    data = post_alias(env, "RANDOM CAFE", "Random Cafe").json()["data"]

    assert data["updated_transactions"] == 1
    assert merchant_of(env, "RANDOM CAFE 1234") == other
    assert merchant_of(env, "RANDOM CAFE 9999") == data["merchant_id"]


def test_alias_post_repoints_a_library_alias_to_the_user_merchant(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    with env.db() as conn:
        seed.seed_merchant_library(conn)
    spend(env, account, food, 10_000, "2026-11-01", "BUNDL TECHNOLOGIES 1234")

    response = post_alias(env, "BUNDL TECHNOLOGIES", "Bundl Foods")

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    row = env.sql(
        "SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = 'BUNDL TECHNOLOGIES'"
    )[0]
    assert (row["merchant_id"], row["source"]) == (data["merchant_id"], "USER")
    assert merchant_of(env, "BUNDL TECHNOLOGIES 1234") == data["merchant_id"]


def test_alias_post_backfills_only_counted_expense_debits(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "RANDOM CAFE 1234")
    salary = env.category("Salary", "INCOME")
    env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": salary,
            "amount_minor": 5_000,
            "transaction_date": "2026-11-02",
            "description": "RANDOM CAFE 77",
        }
    )

    data = post_alias(env, "RANDOM CAFE", "Random Cafe").json()["data"]

    assert data["updated_transactions"] == 1
    assert merchant_of(env, "RANDOM CAFE 77") is None


def test_seeding_leaves_journal_lines_unchanged(env: ApiEnv, bank_and_food):
    account, food = bank_and_food
    spend(env, account, food, 10_000, "2026-11-01", "SWIGGY ORDER")
    before = journal_line_snapshot(env)
    with env.db() as conn:
        seed.seed_merchant_library(conn)
    assert before
    assert journal_line_snapshot(env) == before
