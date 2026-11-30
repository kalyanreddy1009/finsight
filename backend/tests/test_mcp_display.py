"""Ready-formatted rupee strings beside every paise amount, and the MCP server applying them."""

import asyncio
import copy
from pathlib import Path

import pytest

from app.mcp import display, server
from tests.api_helpers import ApiEnv, build_env


@pytest.mark.parametrize(
    ("paise", "rupees"),
    [
        (0, "₹0.00"),
        (5, "₹0.05"),
        (99, "₹0.99"),
        (100, "₹1.00"),
        (123456, "₹1,234.56"),
        (12345678, "₹1,23,456.78"),
        (1234567890, "₹1,23,45,678.90"),
        (-208000, "-₹2,080.00"),
    ],
)
def test_minor_amount_gets_an_indian_format_rupee_sibling(paise: int, rupees: str) -> None:
    assert display.add_rupee_fields({"amount_minor": paise}) == {
        "amount_minor": paise,
        "amount_rupees": rupees,
    }


def test_nested_lists_and_dicts_get_siblings_at_every_level() -> None:
    value = {
        "items": [{"spent_minor": 250000, "name": "Food"}, {"spent_minor": 0}],
        "budget": {"limit_minor": 500000},
    }
    result = display.add_rupee_fields(value)
    assert result["items"][0] == {"spent_minor": 250000, "spent_rupees": "₹2,500.00", "name": "Food"}
    assert result["items"][1] == {"spent_minor": 0, "spent_rupees": "₹0.00"}
    assert result["budget"] == {"limit_minor": 500000, "limit_rupees": "₹5,000.00"}


def test_existing_rupee_key_is_never_overwritten() -> None:
    result = display.add_rupee_fields({"amount_minor": 100, "amount_rupees": "keep me"})
    assert result["amount_rupees"] == "keep me"


def test_non_integer_minor_values_are_ignored() -> None:
    value = {"a_minor": None, "b_minor": "100", "c_minor": 1.5, "d_minor": True}
    assert display.add_rupee_fields(value) == value


def test_keys_not_ending_in_minor_are_left_alone() -> None:
    value = {"amount": 100, "minor_total": 100, "total_minor_x": 100}
    assert display.add_rupee_fields(value) == value


def test_input_is_not_mutated() -> None:
    value = {"items": [{"spent_minor": 100}]}
    snapshot = copy.deepcopy(value)
    display.add_rupee_fields(value)
    assert value == snapshot


def test_scalar_results_pass_through_unchanged() -> None:
    assert display.add_rupee_fields(5) == 5
    assert display.add_rupee_fields("text") == "text"


@pytest.fixture
def env(tmp_path: Path) -> ApiEnv:
    return build_env(tmp_path)


def test_server_tool_result_carries_rupee_siblings(env: ApiEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    env.expense(
        env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01"),
        env.category("Rent"),
        2_000_000,
        "2026-11-01",
        description="Monthly rent",
    )
    monkeypatch.setenv("FINSIGHT_DB_PATH", str(env.settings.db_path))
    server.get_settings.cache_clear()
    arguments = {"start_date": "2026-11-01", "end_date": "2026-11-30"}
    result = asyncio.run(server.mcp.call_tool("spending_by_category", arguments))
    structured = result[1] if isinstance(result, tuple) else result
    assert structured["total_expense_minor"] == 2_000_000
    assert structured["total_expense_rupees"] == "₹20,000.00"
    server.get_settings.cache_clear()
