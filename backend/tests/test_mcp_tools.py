"""Read-only MCP server: tool shapes, figure parity with the API endpoints, input bounds and safety.

The API tests build a real temp-file database; the MCP tools are then called on a separate
read-only connection to that same file, so each comparison is between two readers of one database.
"""

import asyncio
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from app.core.config import Settings, get_settings
from app.database.session import connect
from app.mcp import server, tools
from app.mcp.tools import ToolInputError
from tests.api_helpers import API, ApiEnv, build_env, key

TODAY = date(2026, 11, 12)  # the API fake clock's day
EXPECTED_TOOLS = {
    "monthly_summary",
    "list_transactions",
    "spending_by_category",
    "spending_by_merchant",
    "accounts_and_balances",
    "bills",
    "budgets",
    "goals",
    "tax_summary",
    "search_merchants",
}


@pytest.fixture(autouse=True)
def fresh_settings() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def reader(env: ApiEnv) -> Iterator[sqlite3.Connection]:
    conn = server.open_readonly(Path(env.settings.db_path))
    yield conn
    conn.close()


def point_server_at(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    """Set FINSIGHT_DB_PATH and drop the cached settings, which earlier calls may have filled."""
    monkeypatch.setenv("FINSIGHT_DB_PATH", str(path))
    get_settings.cache_clear()


# ------------------------------------------------------------------ seeding


def api_get(env: ApiEnv, path: str) -> Any:
    response = env.client.get(f"{API}{path}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def set_merchant(env: ApiEnv, transaction_id: str, name: str) -> None:
    """Attach a merchant to an existing transaction (the API has no merchant input)."""
    with env.db() as conn:
        merchant_id = insert_merchant(conn, name)
        conn.execute("UPDATE transactions SET merchant_id = ? WHERE id = ?", (merchant_id, transaction_id))


def insert_merchant(conn: sqlite3.Connection, name: str) -> str:
    """Id of the merchant with this name (case-insensitive), created if absent.

    Startup may already seed a merchant library, so a test never assumes the table starts empty.
    """
    existing = conn.execute("SELECT id FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,))
    row = existing.fetchone()
    if row is not None:
        return str(row["id"])
    merchant_id = str(uuid.uuid4())
    conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id


def seed(env: ApiEnv) -> dict[str, str]:
    """October and November activity with a refund, a reversal, a budget-less tax tag and a bill."""
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    ids = {
        "account": account,
        "rent": env.category("Rent"),
        "food": env.category("Food"),
        "fun": env.category("Fun"),
        "salary": env.category("Salary", "INCOME"),
    }
    env.expense(account, ids["rent"], 2_000_000, "2026-10-01", description="Oct rent")
    env.expense(account, ids["food"], 100_000, "2026-10-10", description="Oct groceries 50% off")
    rent = env.expense(account, ids["rent"], 2_000_000, "2026-11-01", description="Monthly rent")
    food = env.expense(account, ids["food"], 300_000, "2026-11-05", description="Grocery run")
    fun = env.expense(account, ids["fun"], 20_000, "2026-11-10", description="Cinema")
    env.transaction(
        {
            "kind": "refund",
            "account_id": account,
            "original_transaction_id": food["id"],
            "amount_minor": 50_000,
            "transaction_date": "2026-11-06",
        }
    )
    response = env.client.post(f"{API}/transactions/{fun['id']}/reverse", headers=key())
    assert response.status_code == 201, response.text
    env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": ids["salary"],
            "amount_minor": 5_000_000,
            "transaction_date": "2026-11-01",
            "description": "Salary",
        }
    )
    ids["rent_nov"] = rent["id"]
    ids["food_nov"] = food["id"]
    return ids


def seed_budget_goal_bill_tax(env: ApiEnv, ids: dict[str, str]) -> None:
    body = {
        "name": "Monthly plan",
        "total_limit_minor": 500_000,
        "categories": [{"category_id": ids["food"], "limit_minor": 200_000, "alert_threshold_pct": 80}],
    }
    assert env.client.put(f"{API}/budgets/2026-11", json=body).status_code == 200
    goal = {"name": "Trip", "target_amount_minor": 500_000, "current_locked_amount_minor": 100_000}
    env.post("/goals", goal)
    env.post(
        "/recurring",
        {
            "merchant_name": "Landlord",
            "category_id": ids["rent"],
            "expected_amount_minor": 2_000_000,
            "frequency": "MONTHLY",
            "next_expected_date": "2026-11-15",
        },
    )
    response = env.client.patch(
        f"{API}/transactions/{ids['rent_nov']}", json={"tax_section": "80C"}, headers={"If-Match": "1"}
    )
    assert response.status_code == 200, response.text


# ------------------------------------------------------------ server surface


def test_server_lists_exactly_the_expected_read_only_tools() -> None:
    listed = asyncio.run(server.mcp.list_tools())
    assert {tool.name for tool in listed} == EXPECTED_TOOLS


def test_server_instructions_say_figures_are_authoritative_and_to_quote_rupee_strings() -> None:
    text = server.INSTRUCTIONS.lower()
    assert "authoritative" in text
    assert "do not recompute" in text
    assert "`_minor`" in text and "paise" in text
    assert "`_rupees`" in text and "as written" in text
    assert "never convert or recompute" in text


def test_tool_error_is_a_short_message_without_traceback(env: ApiEnv, monkeypatch) -> None:
    point_server_at(monkeypatch, Path(env.settings.db_path))
    with pytest.raises(ToolError) as raised:
        asyncio.run(server.mcp.call_tool("list_transactions", {"limit": 0}))
    message = str(raised.value)
    assert "limit" in message
    assert "Traceback" not in message


def test_server_call_reads_the_database_through_its_read_only_connection(env: ApiEnv, monkeypatch) -> None:
    seed(env)
    point_server_at(monkeypatch, Path(env.settings.db_path))
    result = asyncio.run(server.mcp.call_tool("accounts_and_balances", {}))
    structured = result[1] if isinstance(result, tuple) else result
    assert structured["currency"] == "INR"
    assert [a["name"] for a in structured["items"]] == ["Bank"]


def test_server_call_on_missing_database_reports_it_and_creates_nothing(tmp_path: Path, monkeypatch) -> None:
    missing = tmp_path / "absent.db"
    point_server_at(monkeypatch, missing)
    with pytest.raises(ToolError, match="No FinSight database"):
        asyncio.run(server.mcp.call_tool("bills", {}))
    assert not missing.exists()


def test_tool_error_for_missing_database_does_not_reveal_the_path(tmp_path: Path, monkeypatch) -> None:
    missing = tmp_path / "absent.db"
    point_server_at(monkeypatch, missing)
    with pytest.raises(ToolError) as raised:
        asyncio.run(server.mcp.call_tool("bills", {}))
    message = str(raised.value)
    assert "No FinSight database found" in message
    assert str(tmp_path) not in message and "absent.db" not in message


# ------------------------------------------------------------ startup checks


def test_missing_database_is_a_clear_error_and_is_never_created(tmp_path: Path) -> None:
    missing = tmp_path / "nope.db"
    with pytest.raises(server.DatabaseUnavailableError, match="No FinSight database"):
        server.resolve_db_path(Settings(db_path=str(missing)))
    assert not missing.exists()


def test_sqlcipher_driver_is_refused_with_a_clear_error(tmp_path: Path) -> None:
    existing = tmp_path / "exists.db"
    existing.write_bytes(b"")
    with pytest.raises(server.DatabaseUnavailableError, match="SQLCipher"):
        server.resolve_db_path(Settings(db_path=str(existing), db_driver="sqlcipher"))


def test_main_reports_missing_database_on_stderr_and_exits_nonzero(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    point_server_at(monkeypatch, tmp_path / "absent.db")
    assert server.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""  # stdout is the MCP protocol channel
    assert "No FinSight database" in captured.err
    assert str(tmp_path / "absent.db") in captured.err  # the path is for the operator, on stderr only


def test_module_entry_point_exits_with_clear_error_when_database_missing(tmp_path: Path) -> None:
    backend = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp"],
        cwd=backend,
        env={"FINSIGHT_DB_PATH": str(tmp_path / "absent.db"), "PATH": "", "SYSTEMROOT": "C:\\Windows"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "No FinSight database" in result.stderr
    assert not (tmp_path / "absent.db").exists()


# -------------------------------------------------------------- read-only


def test_connection_rejects_writes_and_leaves_data_unchanged(env: ApiEnv, reader: sqlite3.Connection) -> None:
    seed(env)
    before = env.sql("SELECT name FROM accounts ORDER BY name")
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("UPDATE accounts SET name = 'Hacked'")
    with pytest.raises(sqlite3.OperationalError):
        reader.execute("DELETE FROM categories")
    assert env.sql("SELECT name FROM accounts ORDER BY name") == before


def test_server_connection_rejects_writes_through_the_reader_context(env: ApiEnv, monkeypatch) -> None:
    seed(env)
    point_server_at(monkeypatch, Path(env.settings.db_path))
    with server.open_reader() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES ('x', 'Injected')")
    assert env.sql("SELECT COUNT(*) AS n FROM merchants WHERE canonical_name = 'Injected'")[0]["n"] == 0


def test_reader_opens_a_database_no_process_has_open(env: ApiEnv) -> None:
    seed(env)
    conn = server.open_readonly(Path(env.settings.db_path))
    try:
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] > 0
    finally:
        conn.close()


def test_reader_is_not_blocked_by_an_open_write_transaction(env: ApiEnv) -> None:
    seed(env)
    writer = connect(Path(env.settings.db_path))
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE accounts SET name = 'Locked' WHERE name = 'Bank'")
        reader = server.open_readonly(Path(env.settings.db_path))
        try:
            names = [row["name"] for row in reader.execute("SELECT name FROM accounts")]
        finally:
            reader.close()
        writer.execute("ROLLBACK")
    finally:
        writer.close()
    assert "Bank" in names


def test_reader_opens_a_path_with_spaces_hash_and_percent(tmp_path: Path) -> None:
    folder = tmp_path / "my data #1 100%"
    folder.mkdir()
    path = folder / "fin sight.db"
    writer = connect(path)
    writer.execute("CREATE TABLE probe (value INTEGER)")
    writer.execute("INSERT INTO probe VALUES (7)")
    writer.close()
    reader = server.open_readonly(path)
    try:
        assert reader.execute("SELECT value FROM probe").fetchone()[0] == 7
    finally:
        reader.close()


# ------------------------------------------------------------ monthly_summary


def test_monthly_summary_matches_dashboard_and_insights_endpoints(env: ApiEnv, reader) -> None:
    seed_budget_goal_bill_tax(env, seed(env))
    dashboard = api_get(env, "/dashboard/summary")
    insights = api_get(env, "/insights/summary")

    result = tools.monthly_summary(reader, None, TODAY)

    assert result["currency"] == "INR"
    assert result["is_current_month"] is True
    assert result["safe_to_spend"] == dashboard["safe_to_spend"]
    assert result["net_worth_minor"] == dashboard["net_worth_minor"]
    assert result["upcoming_bills"] == dashboard["upcoming_bills"]
    assert result["pending_review_count"] == dashboard["pending_review_count"]
    assert result["expense_minor"] == insights["expense_minor"] == dashboard["month_expense_minor"]
    assert result["income_minor"] == insights["income_minor"] == dashboard["month_income_minor"]
    assert result["categories"] == insights["categories"]
    assert result["trend"] == insights["trend"]
    assert result["highlights"] == insights["highlights"]


def test_monthly_summary_for_past_month_reports_that_month_without_live_balances(env: ApiEnv, reader) -> None:
    seed(env)
    result = tools.monthly_summary(reader, "2026-10", TODAY)
    assert result["month"] == "2026-10"
    assert result["is_current_month"] is False
    assert result["expense_minor"] == 2_100_000  # Oct rent 20,000.00 + Oct groceries 1,000.00
    assert result["safe_to_spend"] is None
    assert result["net_worth_minor"] is None


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "11/2026", "2026-1", "2026-11-01", "abc"])
def test_monthly_summary_rejects_malformed_month(reader, month: str) -> None:
    with pytest.raises(ToolInputError, match="YYYY-MM"):
        tools.monthly_summary(reader, month, TODAY)


# ---------------------------------------------------------- list_transactions


def test_list_transactions_matches_transactions_endpoint_newest_first(env: ApiEnv, reader) -> None:
    seed(env)
    api_rows = api_get(env, "/transactions?limit=200")
    result = tools.list_transactions(reader, limit=200)
    assert result["currency"] == "INR"
    assert result["total"] == len(api_rows)
    assert [item["id"] for item in result["items"]] == [row["id"] for row in api_rows]
    assert [item["amount_minor"] for item in result["items"]] == [row["amount_minor"] for row in api_rows]
    assert [item["user_share_minor"] for item in result["items"]] == [
        row["user_share_minor"] for row in api_rows
    ]
    dates = [item["date"] for item in result["items"]]
    assert dates == sorted(dates, reverse=True)


def test_list_transaction_items_carry_names_and_review_fields(env: ApiEnv, reader) -> None:
    seed(env)
    item = tools.list_transactions(reader, text="Monthly rent")["items"][0]
    assert set(item) == {
        "id",
        "date",
        "description",
        "merchant",
        "category",
        "account",
        "type",
        "direction",
        "amount_minor",
        "user_share_minor",
        "review_status",
    }
    assert item["category"] == "Rent"
    assert item["account"] == "Bank"
    assert item["type"] == "EXPENSE"
    assert item["direction"] == "DEBIT"
    assert item["amount_minor"] == 2_000_000


def test_list_transactions_pages_with_offset_without_overlap(env: ApiEnv, reader) -> None:
    seed(env)
    everything = tools.list_transactions(reader, limit=200)["items"]
    first = tools.list_transactions(reader, limit=2, offset=0)
    second = tools.list_transactions(reader, limit=2, offset=2)
    assert first["total"] == second["total"] == len(everything)
    assert first["limit"] == 2 and second["offset"] == 2
    paged = first["items"] + second["items"]
    assert [i["id"] for i in paged] == [i["id"] for i in everything[:4]]


def test_list_transactions_filters_by_date_range_and_account(env: ApiEnv, reader) -> None:
    seed(env)
    env.account("Savings", "BANK_SAVINGS")  # no transactions here
    november = tools.list_transactions(reader, start_date="2026-11-01", end_date="2026-11-05", limit=200)
    assert {item["date"] for item in november["items"]} == {"2026-11-01", "2026-11-05"}
    savings_id = env.sql("SELECT id FROM accounts WHERE name = 'Savings'")[0]["id"]
    assert tools.list_transactions(reader, account_id=savings_id)["total"] == 0


def test_list_transactions_filters_by_category(env: ApiEnv, reader) -> None:
    seed(env)
    food_id = env.sql("SELECT id FROM categories WHERE name = 'Food'")[0]["id"]
    result = tools.list_transactions(reader, category_id=food_id, limit=200)
    assert result["items"] and all(item["category"] == "Food" for item in result["items"])


def test_list_transactions_merchant_filter_matches_literal_percent(env: ApiEnv, reader) -> None:
    ids = seed(env)
    set_merchant(env, ids["food_nov"], "100% Organic")
    result = tools.list_transactions(reader, merchant="%", limit=200)
    assert result["total"] == 1
    assert result["items"][0]["merchant"] == "100% Organic"


def test_list_transactions_text_filter_matches_literal_wildcards(env: ApiEnv, reader) -> None:
    seed(env)
    assert tools.list_transactions(reader, text="%")["total"] == 1  # "50% off" only
    assert tools.list_transactions(reader, text="_")["total"] == 0  # no literal underscore anywhere
    assert tools.list_transactions(reader, text="rent")["total"] == 2  # case-insensitive substring


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": 201},
        {"limit": True},
        {"offset": -1},
        {"start_date": "2026-13-01"},
        {"start_date": "2026-11-05", "end_date": "2026-11-01"},
        {"text": "x" * 101},
        {"account_id": ""},
    ],
)
def test_list_transactions_rejects_invalid_arguments(reader, kwargs: dict[str, Any]) -> None:
    with pytest.raises(ToolInputError):
        tools.list_transactions(reader, **kwargs)


# ------------------------------------------------------------ spending tools


def test_spending_by_category_equals_insights_categories_for_the_month(env: ApiEnv, reader) -> None:
    seed(env)
    insights = api_get(env, "/insights/summary")
    result = tools.spending_by_category(reader, "2026-11-01", "2026-11-30")
    assert result["currency"] == "INR"
    assert result["total_expense_minor"] == insights["expense_minor"] == 2_250_000
    assert [(c["category_id"], c["name"], c["spent_minor"], c["share_bp"]) for c in result["categories"]] == [
        (c["category_id"], c["name"], c["spent_minor"], c["share_bp"]) for c in insights["categories"]
    ]


def test_spending_by_category_nets_refund_and_reversal_like_budget_spent(env: ApiEnv, reader) -> None:
    ids = seed(env)
    env.client.put(
        f"{API}/budgets/2026-11", json={"name": "Plan", "total_limit_minor": 900_000, "categories": []}
    )
    budget = api_get(env, "/budgets/2026-11")["budget"]
    result = tools.spending_by_category(reader, "2026-11-01", "2026-11-30")
    assert result["total_expense_minor"] == budget["spent_minor"]
    food = next(c for c in result["categories"] if c["category_id"] == ids["food"])
    assert food["spent_minor"] == 250_000  # 300,000 less the 50,000 refund
    assert all(c["name"] != "Fun" for c in result["categories"])  # reversed, so nothing counted


def test_spending_by_category_rejects_bad_or_inverted_dates(reader) -> None:
    with pytest.raises(ToolInputError, match="YYYY-MM-DD"):
        tools.spending_by_category(reader, "01/11/2026", "2026-11-30")
    with pytest.raises(ToolInputError, match="must not be after"):
        tools.spending_by_category(reader, "2026-11-30", "2026-11-01")


def test_spending_by_merchant_groups_counted_spend_and_nets_refunds(env: ApiEnv, reader) -> None:
    ids = seed(env)
    set_merchant(env, ids["rent_nov"], "Landlord")
    set_merchant(env, ids["food_nov"], "Swiggy")
    result = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)
    assert result["currency"] == "INR"
    assert [(m["merchant"], m["spent_minor"]) for m in result["items"]] == [
        ("Landlord", 2_000_000),
        ("Swiggy", 250_000),  # 300,000 expense less the 50,000 refund of that expense
    ]
    assert sum(m["spent_minor"] for m in result["items"]) == 2_250_000


def test_spending_by_merchant_applies_limit(env: ApiEnv, reader) -> None:
    ids = seed(env)
    set_merchant(env, ids["rent_nov"], "Landlord")
    set_merchant(env, ids["food_nov"], "Swiggy")
    assert len(tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=1)["items"]) == 1


@pytest.mark.parametrize("limit", [0, 101, False])
def test_spending_by_merchant_rejects_limit_out_of_bounds(reader, limit: Any) -> None:
    with pytest.raises(ToolInputError, match="limit"):
        tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=limit)


def test_spending_by_merchant_reports_period_total_and_truncation(env: ApiEnv, reader) -> None:
    ids = seed(env)
    set_merchant(env, ids["rent_nov"], "Landlord")
    set_merchant(env, ids["food_nov"], "Swiggy")
    full = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)
    assert full["total_expense_minor"] == 2_250_000
    assert full["truncated"] is False
    cut = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=1)
    assert len(cut["items"]) == 1 and cut["truncated"] is True
    assert cut["total_expense_minor"] == 2_250_000  # the period total is not cut down with the list


def test_refund_of_merchantless_expense_is_not_credited_to_the_refund_row_merchant(
    env: ApiEnv, reader
) -> None:
    ids = seed(env)  # food_nov (300,000, no merchant) is refunded by 50,000
    set_merchant(env, ids["rent_nov"], "Landlord")
    refund_id = env.sql("SELECT id FROM transactions WHERE transaction_type = 'REFUND'")[0]["id"]
    set_merchant(env, refund_id, "Landlord")  # a merchant on the refund row itself must not win
    items = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)["items"]
    assert [(m["merchant"], m["spent_minor"]) for m in items] == [("Landlord", 2_000_000), (None, 250_000)]


def test_reversed_merchant_expense_nets_to_zero_in_its_month(env: ApiEnv, reader) -> None:
    ids = seed(env)
    cinema = env.expense(ids["account"], ids["fun"], 40_000, "2026-11-12", description="Cinema hall")
    set_merchant(env, cinema["id"], "Cinema Hall")
    response = env.client.post(f"{API}/transactions/{cinema['id']}/reverse", headers=key())
    assert response.status_code == 201, response.text
    items = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)["items"]
    assert all(m["merchant"] != "Cinema Hall" for m in items)


def test_merchant_reversal_in_a_later_month_takes_the_spend_out_of_that_month(env: ApiEnv, reader) -> None:
    ids = seed(env)
    cinema = env.expense(ids["account"], ids["fun"], 40_000, "2026-10-20", description="Cinema hall")
    set_merchant(env, cinema["id"], "Cinema Hall")
    response = env.client.post(
        f"{API}/transactions/{cinema['id']}/reverse", json={"transaction_date": "2026-11-02"}, headers=key()
    )
    assert response.status_code == 201, response.text
    october = tools.spending_by_merchant(reader, "2026-10-01", "2026-10-31", limit=20)["items"]
    november = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)
    assert ("Cinema Hall", 40_000) in [(m["merchant"], m["spent_minor"]) for m in october]
    assert all(m["merchant"] != "Cinema Hall" for m in november["items"])
    category_total = tools.spending_by_category(reader, "2026-11-01", "2026-11-30")["total_expense_minor"]
    assert november["total_expense_minor"] == category_total


# -------------------------------------------------------- account and plan tools


def test_accounts_and_balances_matches_accounts_endpoint(env: ApiEnv, reader) -> None:
    seed(env)
    result = tools.accounts_and_balances(reader)
    assert result["currency"] == "INR"
    endpoint = api_get(env, "/accounts")
    # The digits of an account number are for the owner's screen only, never for a model.
    assert all("account_last4" in account for account in endpoint)
    assert result["items"] == [
        {name: value for name, value in account.items() if name != "account_last4"} for account in endpoint
    ]
    assert all("encrypted_pdf_password" not in account for account in result["items"])


def test_bills_match_recurring_endpoint_including_price_creep_fields(env: ApiEnv, reader) -> None:
    ids = seed(env)
    seed_budget_goal_bill_tax(env, ids)
    result = tools.bills(reader, TODAY)
    assert result["currency"] == "INR"
    assert result["items"] == api_get(env, "/recurring")
    assert result["items"] and "is_price_creep" in result["items"][0]


def test_budgets_match_budget_endpoint_and_default_to_current_month(env: ApiEnv, reader) -> None:
    ids = seed(env)
    seed_budget_goal_bill_tax(env, ids)
    expected = api_get(env, "/budgets/2026-11")["budget"]
    assert tools.budgets(reader, "2026-11", TODAY)["budget"] == expected
    current = tools.budgets(reader, None, TODAY)
    assert current["month"] == "2026-11"
    assert current["budget"] == expected


def test_budgets_return_null_for_a_month_without_budget(reader) -> None:
    assert tools.budgets(reader, "2026-10", TODAY)["budget"] is None


def test_goals_match_goals_endpoint(env: ApiEnv, reader) -> None:
    ids = seed(env)
    seed_budget_goal_bill_tax(env, ids)
    result = tools.goals(reader)
    assert result["currency"] == "INR"
    assert result["items"] == api_get(env, "/goals")


def test_tax_summary_matches_tax_endpoint_for_financial_year(env: ApiEnv, reader) -> None:
    ids = seed(env)
    seed_budget_goal_bill_tax(env, ids)
    endpoint = api_get(env, "/tax/summary?fy=2026")
    result = tools.tax_summary(reader, "2026-27", TODAY)
    assert result["currency"] == "INR"
    assert result["financial_year"] == "2026-27"
    assert result["start_date"] == endpoint["start_date"]
    assert result["end_date"] == endpoint["end_date"]
    assert result["sections"] == endpoint["sections"]
    # The seed tags the November rent 80C by hand; October's keeps the HRA tag its "Rent" category gives it.
    totals = {section["tax_section"]: section["total_minor"] for section in result["sections"]}
    assert totals == {"80C": 2_000_000, "HRA": 2_000_000}
    assert result["total_minor"] == endpoint["total_minor"] == 4_000_000
    assert result["sections"][0]["limit_minor"] == 15_000_000  # 80C limit, informational


def test_tax_summary_defaults_to_the_current_financial_year(reader) -> None:
    assert tools.tax_summary(reader, None, TODAY)["financial_year"] == "2026-27"


@pytest.mark.parametrize("value", ["2026", "2026-28", "26-27", "2026-2027"])
def test_tax_summary_rejects_malformed_financial_year(reader, value: str) -> None:
    with pytest.raises(ToolInputError, match="financial_year"):
        tools.tax_summary(reader, value, TODAY)


# ------------------------------------------------------------ search_merchants


def test_search_merchants_treats_percent_and_underscore_literally(env: ApiEnv, reader) -> None:
    with env.db() as conn:
        insert_merchant(conn, "100% Organic")
        insert_merchant(conn, "Zomato_Gold")
    # The merchant library may hold other names, so assert on the escaping property and on ours.
    percent = [m["name"] for m in tools.search_merchants(reader, "%", limit=100)["items"]]
    assert "100% Organic" in percent and all("%" in name for name in percent)
    underscore = [m["name"] for m in tools.search_merchants(reader, "_", limit=100)["items"]]
    assert "Zomato_Gold" in underscore and all("_" in name for name in underscore)


def test_search_merchants_is_case_insensitive(env: ApiEnv, reader) -> None:
    with env.db() as conn:
        insert_merchant(conn, "Swiggy")
    names = [m["name"] for m in tools.search_merchants(reader, "swig", limit=100)["items"]]
    assert "Swiggy" in names and all("swig" in name.lower() for name in names)


def test_search_merchants_returns_only_id_and_name(env: ApiEnv, reader) -> None:
    with env.db() as conn:
        insert_merchant(conn, "Swiggy")
    item = tools.search_merchants(reader, "Swiggy", limit=100)["items"][0]
    assert set(item) == {"merchant_id", "name"}


@pytest.mark.parametrize("limit", [0, 101])
def test_search_merchants_rejects_limit_out_of_bounds(reader, limit: int) -> None:
    with pytest.raises(ToolInputError, match="limit"):
        tools.search_merchants(reader, "a", limit=limit)


def test_search_merchants_rejects_blank_query(reader) -> None:
    with pytest.raises(ToolInputError, match="query"):
        tools.search_merchants(reader, "   ")


# --------------------------------------------------- merchant totals and splits


def split_patch(env: ApiEnv, tx_id: str, body: dict, version: str = "1"):
    return env.client.patch(f"{API}/transactions/{tx_id}", json=body, headers={"If-Match": version})


def merchant_spend(reader) -> list[tuple[str, int]]:
    result = tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)
    return [(m["merchant"], m["spent_minor"]) for m in result["items"]]


def test_split_edit_moves_merchant_spend_to_the_users_share(env: ApiEnv, reader) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    tx = env.expense(account, env.category("Dining"), 10_000, "2026-11-05")
    set_merchant(env, tx["id"], "Cafe")
    response = split_patch(
        env, tx["id"], {"splits": [{"counterparty_name": "Asha", "owed_amount_minor": 3_000}]}
    )
    assert response.status_code == 200, response.text
    assert merchant_spend(reader) == [("Cafe", 7_000)]
    assert (
        tools.spending_by_merchant(reader, "2026-11-01", "2026-11-30", limit=20)["total_expense_minor"]
        == 7_000
    )


def test_recategorizing_alone_leaves_merchant_spend_unchanged(env: ApiEnv, reader) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    tx = env.expense(account, env.category("Dining"), 10_000, "2026-11-05")
    set_merchant(env, tx["id"], "Cafe")
    response = split_patch(env, tx["id"], {"category_id": env.category("Travel")})
    assert response.status_code == 200, response.text
    assert merchant_spend(reader) == [("Cafe", 10_000)]


def test_reversing_a_split_expense_removes_its_merchant(env: ApiEnv, reader) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    tx = env.expense(account, env.category("Dining"), 10_000, "2026-11-05")
    set_merchant(env, tx["id"], "Cafe")
    assert (
        split_patch(
            env, tx["id"], {"splits": [{"counterparty_name": "Asha", "owed_amount_minor": 3_000}]}
        ).status_code
        == 200
    )
    reversed_response = env.client.post(
        f"{API}/transactions/{tx['id']}/reverse", json={"transaction_date": "2026-11-20"}, headers=key()
    )
    assert reversed_response.status_code == 201, reversed_response.text
    assert merchant_spend(reader) == []


def test_reversing_a_refund_gives_the_spend_back_to_the_expense_merchant(env: ApiEnv, reader) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    tx = env.expense(account, env.category("Dining"), 10_000, "2026-11-05")
    set_merchant(env, tx["id"], "Cafe")
    refund = env.transaction(
        {
            "kind": "refund",
            "account_id": account,
            "original_transaction_id": tx["id"],
            "amount_minor": 2_000,
            "transaction_date": "2026-11-06",
        }
    )
    assert merchant_spend(reader) == [("Cafe", 8_000)]
    response = env.client.post(
        f"{API}/transactions/{refund['id']}/reverse", json={"transaction_date": "2026-11-20"}, headers=key()
    )
    assert response.status_code == 201, response.text
    assert merchant_spend(reader) == [("Cafe", 10_000)]
