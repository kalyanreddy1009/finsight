"""Month-end net worth history: ledger sums per month, current point shared with the dashboard."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.finance import net_worth
from tests.api_helpers import API, ApiEnv, build_env, key

# Fake clock "today" is 2026-11-12.
TODAY = "2026-11-12"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def cats(env: ApiEnv) -> dict[str, str]:
    return {"salary": env.category("Salary", "INCOME"), "food": env.category("Food")}


def history(env: ApiEnv, months: int | None = None) -> dict[str, Any]:
    suffix = "" if months is None else f"?months={months}"
    response = env.client.get(f"{API}/net-worth/history{suffix}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def by_month(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {point["month"]: point for point in data["points"]}


def net_by_month(env: ApiEnv, months: int | None = None) -> dict[str, int]:
    return {month: point["net_worth_minor"] for month, point in by_month(history(env, months)).items()}


def dashboard_net_worth(env: ApiEnv) -> int:
    response = env.client.get(f"{API}/dashboard/summary")
    assert response.status_code == 200, response.text
    return response.json()["data"]["net_worth_minor"]


def bank(env: ApiEnv, opening: int = 1_000_000, day: str = "2025-01-01") -> str:
    return env.account("Bank", opening_balance_minor=opening, opening_date=day)


def income(env: ApiEnv, account: str, cats: dict[str, str], amount: int, day: str) -> None:
    env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": cats["salary"],
            "amount_minor": amount,
            "transaction_date": day,
        }
    )


def transfer(env: ApiEnv, source: str, target: str, amount: int, day: str) -> None:
    env.transaction(
        {
            "kind": "transfer",
            "from_account_id": source,
            "to_account_id": target,
            "amount_minor": amount,
            "transaction_date": day,
        }
    )


def close_account(env: ApiEnv, account_id: str) -> None:
    accounts = env.client.get(f"{API}/accounts").json()["data"]
    version = next(a["version"] for a in accounts if a["id"] == account_id)
    response = env.client.patch(
        f"{API}/accounts/{account_id}", json={"is_active": False}, headers={"If-Match": str(version)}
    )
    assert response.status_code == 200, response.text


def reverse(env: ApiEnv, transaction_id: str) -> None:
    env.post(f"/transactions/{transaction_id}/reverse", {}, **key())


def assert_contiguous(points: list[dict[str, Any]]) -> None:
    indexes = [int(p["month"][:4]) * 12 + int(p["month"][5:]) for p in points]
    assert all(later - earlier == 1 for earlier, later in zip(indexes, indexes[1:], strict=False))


def build_mixed_ledger(env: ApiEnv, cats: dict[str, str]) -> None:
    cash = env.account("Wallet", "WALLET")
    card = env.account("Card", "CREDIT_CARD")
    main = bank(env)
    income(env, main, cats, 500_000, "2026-09-05")
    env.expense(card, cats["food"], 200_000, "2026-10-06")
    transfer(env, main, card, 150_000, "2026-10-10")
    transfer(env, main, cash, 100_000, "2026-11-01")
    spent = env.expense(main, cats["food"], 30_000, "2026-11-03")
    reverse(env, spent["id"])
    env.expense(main, cats["food"], 10_000, "2026-12-02")  # future-dated: not in any past month


def test_opening_balance_only(env: ApiEnv) -> None:
    bank(env, 1_000_000, "2026-01-01")
    points = by_month(history(env, 3))
    assert list(points) == ["2026-09", "2026-10", "2026-11"]
    assert points["2026-09"] == {
        "month": "2026-09",
        "date": "2026-09-30",
        "assets_minor": 1_000_000,
        "liabilities_minor": 0,
        "net_worth_minor": 1_000_000,
    }
    assert points["2026-11"]["date"] == TODAY


def test_income_expense_and_card_spending(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env)
    card = env.account("Card", "CREDIT_CARD", opening_balance_minor=50_000, opening_date="2025-01-01")
    income(env, main, cats, 500_000, "2026-10-05")
    env.expense(main, cats["food"], 30_000, "2026-10-08")
    env.expense(card, cats["food"], 200_000, "2026-10-06")
    points = by_month(history(env, 3))
    assert points["2026-09"]["assets_minor"] == 1_000_000
    assert points["2026-09"]["liabilities_minor"] == -50_000  # card opening balance owed is negative
    assert points["2026-10"]["assets_minor"] == 1_470_000
    assert points["2026-10"]["liabilities_minor"] == -250_000
    assert points["2026-10"]["net_worth_minor"] == 1_220_000
    assert points["2026-11"]["net_worth_minor"] == 1_220_000


def test_transfer_between_own_accounts_keeps_the_total(env: ApiEnv) -> None:
    main = bank(env)
    cash = env.account("Wallet", "WALLET")
    transfer(env, main, cash, 100_000, "2026-10-10")
    points = by_month(history(env, 2))
    assert points["2026-10"]["assets_minor"] == 1_000_000
    assert points["2026-10"]["net_worth_minor"] == points["2026-11"]["net_worth_minor"] == 1_000_000


def test_entry_on_last_day_belongs_to_that_month_and_first_day_to_the_next(
    env: ApiEnv, cats: dict[str, str]
) -> None:
    main = bank(env)
    income(env, main, cats, 100_000, "2026-10-31")
    income(env, main, cats, 200_000, "2026-11-01")
    points = by_month(history(env, 3))
    assert points["2026-09"]["net_worth_minor"] == 1_000_000
    assert points["2026-10"]["net_worth_minor"] == 1_100_000
    assert points["2026-10"]["date"] == "2026-10-31"
    assert points["2026-11"]["net_worth_minor"] == 1_300_000


def test_month_without_entries_repeats_the_previous_balance(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env)
    income(env, main, cats, 100_000, "2026-08-15")
    nets = net_by_month(env, 4)
    assert nets == {
        "2026-08": 1_100_000,
        "2026-09": 1_100_000,
        "2026-10": 1_100_000,
        "2026-11": 1_100_000,
    }


@pytest.mark.parametrize(
    ("body", "october"), [({}, 1_000_000), ({"transaction_date": "2026-11-12"}, 950_000)]
)
def test_reversed_transaction_is_removed_from_its_own_month_unless_a_date_is_given(
    env: ApiEnv, cats: dict[str, str], body: dict[str, str], october: int
) -> None:
    main = bank(env)
    spent = env.expense(main, cats["food"], 50_000, "2026-10-05")
    assert net_by_month(env, 2)["2026-10"] == 950_000
    env.post(f"/transactions/{spent['id']}/reverse", body, **key())
    nets = net_by_month(env, 2)
    assert nets["2026-10"] == october
    assert nets["2026-11"] == 1_000_000


def test_late_recorded_entry_changes_its_earlier_month(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env)
    before = net_by_month(env, 3)
    env.expense(main, cats["food"], 40_000, "2026-10-05")
    after = net_by_month(env, 3)
    assert before == {"2026-09": 1_000_000, "2026-10": 1_000_000, "2026-11": 1_000_000}
    assert after == {"2026-09": 1_000_000, "2026-10": 960_000, "2026-11": 960_000}


def test_draft_entries_are_not_counted(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env)
    with env.db() as conn:
        salary_ledger = conn.execute(
            "SELECT ledger_account_id FROM categories WHERE id = ?", (cats["salary"],)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO journal_entries (id, entry_date, entry_type, status, idempotency_key) "
            "VALUES ('draft-1', '2026-10-10', 'STANDARD', 'DRAFT', 'draft-1')"
        )
        conn.executemany(
            "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor) "
            "VALUES (?, 'draft-1', ?, ?)",
            [("draft-line-1", main, 40_000), ("draft-line-2", salary_ledger, -40_000)],
        )
    assert net_by_month(env, 2) == {"2026-10": 1_000_000, "2026-11": 1_000_000}


def test_closed_account_still_counts_in_past_months(env: ApiEnv, cats: dict[str, str]) -> None:
    bank(env)
    wallet = env.account("Old wallet", "WALLET", opening_balance_minor=300_000, opening_date="2025-01-01")
    env.expense(wallet, cats["food"], 300_000, "2026-10-10")
    close_account(env, wallet)
    nets = net_by_month(env, 3)
    assert nets == {"2026-09": 1_300_000, "2026-10": 1_000_000, "2026-11": 1_000_000}


def test_future_dated_entries_do_not_appear_in_past_months(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env)
    income(env, main, cats, 500_000, "2026-12-01")
    points = by_month(history(env, 2))
    assert points["2026-10"]["net_worth_minor"] == 1_000_000
    assert points["2026-11"]["net_worth_minor"] == dashboard_net_worth(env)


def test_last_point_equals_the_dashboard_net_worth(env: ApiEnv, cats: dict[str, str]) -> None:
    build_mixed_ledger(env, cats)
    last = history(env, 12)["points"][-1]
    assert last["month"] == "2026-11"
    assert last["date"] == TODAY
    assert last["net_worth_minor"] == dashboard_net_worth(env)


def test_assets_and_liabilities_add_up_to_net_worth_in_every_point(env: ApiEnv, cats: dict[str, str]) -> None:
    build_mixed_ledger(env, cats)
    points = history(env, 12)["points"]
    assert len(points) == 12
    for point in points:
        assert point["assets_minor"] + point["liabilities_minor"] == point["net_worth_minor"]
        assert point["liabilities_minor"] <= 0
        assert all(isinstance(point[name], int) for name in point if name.endswith("_minor"))


def test_one_month_returns_only_the_current_point(env: ApiEnv) -> None:
    bank(env)
    data = history(env, 1)
    assert [p["month"] for p in data["points"]] == ["2026-11"]
    assert data["as_of"] == TODAY


def test_twelve_months_are_contiguous_and_oldest_first(env: ApiEnv) -> None:
    bank(env)
    points = history(env, 12)["points"]
    assert [p["month"] for p in points][0] == "2025-12"
    assert [p["month"] for p in points][-1] == "2026-11"
    assert_contiguous(points)


def test_more_months_than_history_leaves_out_months_before_the_first_entry(env: ApiEnv) -> None:
    bank(env, 1_000_000, "2026-10-01")
    assert [p["month"] for p in history(env, 60)["points"]] == ["2026-10", "2026-11"]


@pytest.mark.parametrize("months", ["0", "61", "abc"])
def test_months_outside_range_is_a_validation_error(env: ApiEnv, months: str) -> None:
    response = env.client.get(f"{API}/net-worth/history?months={months}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_requires_authentication(env: ApiEnv) -> None:
    assert env.anon.get(f"{API}/net-worth/history").status_code == 401


def test_empty_ledger_returns_only_the_current_zero_point(env: ApiEnv) -> None:
    data = history(env)
    assert data["as_of"] == TODAY
    assert data["points"] == [
        {
            "month": "2026-11",
            "date": TODAY,
            "assets_minor": 0,
            "liabilities_minor": 0,
            "net_worth_minor": 0,
        }
    ]


def test_year_change_is_continuous(env: ApiEnv, cats: dict[str, str]) -> None:
    main = bank(env, 1_000_000, "2025-06-01")
    income(env, main, cats, 100_000, "2025-12-31")
    income(env, main, cats, 200_000, "2026-01-01")
    data = history(env, 14)
    nets = net_by_month(env, 14)
    assert_contiguous(data["points"])
    assert nets["2025-10"] == 1_000_000
    assert nets["2025-12"] == 1_100_000
    assert nets["2026-01"] == 1_300_000


def test_query_count_is_constant_across_months_and_accounts(env: ApiEnv, cats: dict[str, str]) -> None:
    build_mixed_ledger(env, cats)
    for index in range(5):
        env.account(f"Extra {index}", opening_balance_minor=10_000, opening_date="2020-01-01")
    statements: list[str] = []
    with env.db() as conn:
        conn.set_trace_callback(statements.append)
        net_worth.history(conn, date(2026, 11, 12), 1)
        one_month = len(statements)
        statements.clear()
        net_worth.history(conn, date(2026, 11, 12), 60)
        sixty_months = len(statements)
    assert one_month == sixty_months <= 2


def test_cancelled_opening_balance_leaves_no_month_behind(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date="2026-03-01")
    response = env.client.put(
        f"{API}/accounts/{account}/opening-balance",
        json={"opening_balance_minor": 100_000, "opening_date": "2026-11-01"},
        headers={"If-Match": "1", **key()},
    )
    assert response.status_code == 200, response.text
    months = net_by_month(env)
    assert "2026-03" not in months
    assert "2026-10" not in months
    assert months["2026-11"] == 100_000
