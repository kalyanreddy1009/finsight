"""Ground truth for the dataset: what an MCP tool returns for a ledger and arguments.

Each handler calls the same function in app.mcp.tools that the MCP server calls, with the same argument
defaults, so a record's truth is the tool's own output for that database.
"""

import sqlite3
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from app.mcp import tools

Record = dict[str, Any]
Handler = Callable[[sqlite3.Connection, Record, date], Record]
COUNT_KEYS = frozenset({"total", "transaction_count"})


def _monthly_summary(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.monthly_summary(conn, args.get("month"), today)


def _list_transactions(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.list_transactions(conn, **args)


def _spending_by_category(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.spending_by_category(conn, args["start_date"], args["end_date"])


def _spending_by_merchant(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    limit = args.get("limit", tools.MERCHANT_DEFAULT_LIMIT)
    return tools.spending_by_merchant(conn, args["start_date"], args["end_date"], limit)


def _accounts(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.accounts_and_balances(conn)


def _bills(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.bills(conn, today)


def _budgets(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.budgets(conn, args.get("month"), today)


def _goals(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.goals(conn)


def _tax_summary(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    return tools.tax_summary(conn, args.get("financial_year"), today)


def _search_merchants(conn: sqlite3.Connection, args: Record, today: date) -> Record:
    limit = args.get("limit", tools.MERCHANT_DEFAULT_LIMIT)
    return tools.search_merchants(conn, args["query"], limit)


_HANDLERS: dict[str, Handler] = {
    "monthly_summary": _monthly_summary,
    "list_transactions": _list_transactions,
    "spending_by_category": _spending_by_category,
    "spending_by_merchant": _spending_by_merchant,
    "accounts_and_balances": _accounts,
    "bills": _bills,
    "budgets": _budgets,
    "goals": _goals,
    "tax_summary": _tax_summary,
    "search_merchants": _search_merchants,
}
TOOL_NAMES = tuple(_HANDLERS)


def call_tool(conn: sqlite3.Connection, tool: str, args: Mapping[str, Any], today: date) -> Record:
    """Run one MCP tool function against ``conn`` with ``args``, as the server would for ``today``."""
    handler = _HANDLERS.get(tool)
    if handler is None:
        raise ValueError(f"Not an MCP tool: {tool}")
    return handler(conn, dict(args), today)


def _scalars(node: object, key: str | None = None):
    """Yield (nearest dict key, int) for every integer in a tool output, in document order."""
    if isinstance(node, dict):
        for child_key, child in node.items():
            yield from _scalars(child, child_key)
    elif isinstance(node, list):
        for child in node:
            yield from _scalars(child, key)
    elif isinstance(node, int) and not isinstance(node, bool) and key is not None:
        yield key, node


def money_values(truth: object) -> set[int]:
    """Absolute money amounts in a tool output: ints under keys ending in ``_minor``."""
    return {abs(value) for key, value in _scalars(truth) if key.endswith("_minor")}


def count_values(truth: object) -> list[int]:
    """Item counts in a tool output: ints under the ``total`` and ``transaction_count`` keys."""
    return [value for key, value in _scalars(truth) if key in COUNT_KEYS]
