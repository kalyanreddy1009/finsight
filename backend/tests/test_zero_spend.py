from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai.tool_agent import run_tool
from app.mcp.server import open_readonly
from tests.api_helpers import ApiEnv, build_env

TODAY = date(2026, 11, 20)
OCTOBER = {"start_date": "2026-10-01", "end_date": "2026-10-31"}


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    bank = built.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    built.expense(bank, built.category("Food"), 300_000, "2026-11-05")
    built.expense(bank, built.category("Rent"), 1_800_000, "2026-10-01")
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def ro(env: ApiEnv) -> Iterator[Any]:
    conn = open_readonly(Path(env.settings.db_path))
    yield conn
    conn.close()


def spent(result: dict[str, Any]) -> dict[str, str]:
    return {item["name"]: item["spent_rupees"] for item in result["categories"]}


def test_a_named_category_without_spending_is_listed_as_zero(ro: Any) -> None:
    month = run_tool("monthly_summary", {}, ro, TODAY, "total rent this month?")
    assert spent(month) == {"Food": "₹3,000.00", "Rent": "₹0.00"}
    period = run_tool("spending_by_category", OCTOBER, ro, TODAY, "FOOD par October mein kitna?")
    assert spent(period) == {"Rent": "₹18,000.00", "Food": "₹0.00"}


def test_other_results_are_unchanged(ro: Any) -> None:
    plain = run_tool("monthly_summary", {}, ro, TODAY)
    for question in ("What did I spend?", "How much on Food?", "Which parents paid?", "Current balance?"):
        assert run_tool("monthly_summary", {}, ro, TODAY, question) == plain
    bills = run_tool("bills", {}, ro, TODAY)
    assert run_tool("bills", {}, ro, TODAY, "total rent this month?") == bills


def test_a_category_with_more_refunds_than_spending_is_not_called_zero(env: ApiEnv, ro: Any) -> None:
    bank = env.sql("SELECT id FROM accounts WHERE name = 'Bank'")[0][0]
    rent = env.sql("SELECT id FROM transactions WHERE amount_minor = 1800000")[0][0]
    body = {
        "kind": "refund", "account_id": bank, "original_transaction_id": rent, "amount_minor": 50_000,
        "transaction_date": "2026-11-06",
    }  # fmt: skip
    response = env.client.post("/api/v1/transactions", json=body, headers={"Idempotency-Key": "refund-1"})
    assert response.status_code == 201
    assert "Rent" not in spent(run_tool("monthly_summary", {}, ro, TODAY, "rent this month?"))
