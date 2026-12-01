"""The eval harness calls tools the way the MCP server does: parameter defaults come from server.py."""

import inspect
import sqlite3
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from app.database.migrate import apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect
from app.mcp import server, tools
from scripts import model_eval as me

TODAY = date(2026, 11, 16)
SERVER_TOOL_NAMES = sorted(
    name
    for name, value in vars(tools).items()
    if not name.startswith("_") and inspect.isfunction(value) and hasattr(server, name)
)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "finsight.db"
    conn = connect(path)
    apply_migrations(conn)
    seed_system_accounts(conn)
    conn.close()
    return path


@pytest.fixture
def ro(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = me.open_readonly(db_path)
    yield conn
    conn.close()


def defaulted_parameters(name: str) -> dict[str, object]:
    signature = inspect.signature(getattr(server, name))
    return {
        parameter.name: parameter.default
        for parameter in signature.parameters.values()
        if parameter.default is not inspect.Parameter.empty
    }


def test_the_tool_list_covers_the_ten_server_tools() -> None:
    assert len(SERVER_TOOL_NAMES) == 10


@pytest.mark.parametrize("name", SERVER_TOOL_NAMES)
def test_server_defaults_match_the_server_wrapper_defaults(name: str) -> None:
    defaults = me.server_defaults(name)
    assert defaults == defaulted_parameters(name)


@pytest.mark.parametrize("name", SERVER_TOOL_NAMES)
def test_server_defaults_never_contain_a_parameter_without_a_default(name: str) -> None:
    required = {
        parameter.name
        for parameter in inspect.signature(getattr(server, name)).parameters.values()
        if parameter.default is inspect.Parameter.empty
    }
    assert required.isdisjoint(me.server_defaults(name))


def test_monthly_summary_defaults_month_to_none() -> None:
    assert me.server_defaults("monthly_summary") == {"month": None}


@pytest.mark.parametrize("name", ["monthly_summary", "budgets", "tax_summary", "list_transactions"])
def test_call_with_no_arguments_uses_server_defaults(name: str, ro: sqlite3.Connection) -> None:
    payload = me.run_tool(name, {}, ro, TODAY)
    assert isinstance(payload, dict)


def test_empty_arguments_match_explicit_none_for_monthly_summary(ro: sqlite3.Connection) -> None:
    assert me.run_tool("monthly_summary", {}, ro, TODAY) == me.run_tool(
        "monthly_summary", {"month": None}, ro, TODAY
    )


def test_supplied_argument_overrides_the_server_default(ro: sqlite3.Connection) -> None:
    payload = me.run_tool("list_transactions", {"limit": 2}, ro, TODAY)
    assert len(payload["items"]) <= 2


def test_unknown_argument_still_raises_type_error(ro: sqlite3.Connection) -> None:
    with pytest.raises(TypeError):
        me.run_tool("bills", {"unexpected": 1}, ro, TODAY)
