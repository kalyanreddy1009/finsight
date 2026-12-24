"""FinSight MCP server: read-only tools over the local FinSight database, served over stdio.

Run from the backend folder with `uv run python -m app.mcp`. Each tool call opens its own SQLite
connection in read-only mode (`mode=ro` plus `PRAGMA query_only`), so writes are refused by the
database and the running API is never held up. Startup never creates, migrates or seeds the file.
"""

import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from functools import wraps
from pathlib import Path
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field, ValidationError

from app.api.deps import default_clock
from app.core.config import Settings, get_settings
from app.mcp import tools
from app.mcp.display import add_rupee_fields


class DatabaseUnavailableError(Exception):
    """The database cannot be used. The message is short and safe to show the model: no paths."""


class MissingDatabaseError(DatabaseUnavailableError):
    """The database file does not exist. ``path`` is for the operator's stderr only, never for tools."""

    def __init__(self, path: Path) -> None:
        super().__init__("No FinSight database found. Set FINSIGHT_DB_PATH.")
        self.path = path


INSTRUCTIONS = (
    "FinSight is the user's personal finance app. Every figure this server returns is authoritative: "
    "FinSight computed it from the user's ledger. Do not recompute totals, sums, shares or balances "
    "yourself. Each amount has an exact `_minor` value in paise and a ready `_rupees` string. Quote the "
    "`_rupees` string as written; never convert or recompute. Dates are ISO YYYY-MM-DD. This server is "
    "read-only."
)

mcp = FastMCP("finsight", instructions=INSTRUCTIONS)


def _tool(function: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """Registers a read-only tool whose result carries a ``_rupees`` string beside each ``_minor`` amount."""

    @wraps(function)
    def with_rupee_fields(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return add_rupee_fields(function(*args, **kwargs))

    return mcp.tool()(with_rupee_fields)


_Month = Annotated[
    str | None, Field(description="Month as YYYY-MM, for example 2026-11. Omit for the current month.")
]
_Start = Annotated[str, Field(description="First day of the range, YYYY-MM-DD (inclusive).")]
_End = Annotated[str, Field(description="Last day of the range, YYYY-MM-DD (inclusive).")]


def resolve_db_path(settings: Settings) -> Path:
    """The database file the server reads. Refuses SQLCipher and a missing file; never creates one."""
    if settings.db_driver == "sqlcipher":
        raise DatabaseUnavailableError(
            "The MCP server does not support SQLCipher databases yet. Use FINSIGHT_DB_DRIVER=sqlite."
        )
    path = Path(settings.db_path)
    if not path.is_file():
        raise MissingDatabaseError(path)
    return path


def open_readonly(path: Path) -> sqlite3.Connection:
    """A connection the database itself refuses to write through."""
    uri = f"{path.resolve().as_uri()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, isolation_level=None)
    except sqlite3.Error:
        raise DatabaseUnavailableError("The FinSight database could not be opened.") from None
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


@contextmanager
def open_reader() -> Iterator[sqlite3.Connection]:
    """One read-only connection for one tool call, closed afterwards."""
    conn = open_readonly(resolve_db_path(get_settings()))
    try:
        yield conn
    except sqlite3.Error:
        raise DatabaseUnavailableError("The FinSight database could not be read.") from None
    finally:
        conn.close()


def _today() -> date:
    return default_clock().date()


# ------------------------------------------------------------------- tools


@_tool
def monthly_summary(month: _Month = None) -> dict[str, Any]:
    """FinSight's Home figures for one month: income, expense, net, category shares, a 6-month trend
    and highlights. For the current month it also gives safe-to-spend, net worth, upcoming bills and the
    pending review count. Figures are authoritative: quote them, do not recompute.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.monthly_summary(conn, month, _today())


@_tool
def list_transactions(
    start_date: Annotated[str | None, Field(description="First date, YYYY-MM-DD. Needs end_date.")] = None,
    end_date: Annotated[str | None, Field(description="Last date, YYYY-MM-DD. Needs start_date.")] = None,
    account_id: Annotated[
        str | None,
        Field(
            description="Only this account. Use the `id` of an account from accounts_and_balances; "
            "not a bank name."
        ),
    ] = None,
    category_id: Annotated[
        str | None,
        Field(
            description="Only this category. Use a category_id from spending_by_category "
            "(call it first for the same dates); not a name."
        ),
    ] = None,
    merchant: Annotated[str | None, Field(description="Merchant name contains this text.")] = None,
    text: Annotated[
        str | None, Field(description="Description contains this text. Not for categories or accounts.")
    ] = None,
    limit: Annotated[int, Field(description="Rows per page, 1 to 200.")] = tools.TX_DEFAULT_LIMIT,
    offset: Annotated[int, Field(description="Rows to skip, for paging. 0 for the first page.")] = 0,
) -> dict[str, Any]:
    """Transactions, newest first, with merchant, category and account names, type, direction, amount
    and review status. Filter by date range, account, category, merchant or text. Returns items, total,
    limit and offset; page with offset. Use this to find individual transactions. For totals use
    spending_by_category or spending_by_merchant.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.list_transactions(
            conn,
            start_date=start_date,
            end_date=end_date,
            account_id=account_id,
            category_id=category_id,
            merchant=merchant,
            text=text,
            limit=limit,
            offset=offset,
        )


@_tool
def spending_by_category(start_date: _Start, end_date: _End) -> dict[str, Any]:
    """Spending per category over a date range, largest first, with each category's share of total
    spend in basis points (10000 is 100 percent). Refunds and reversals are netted, and only the user's
    share of split expenses counts. This matches FinSight's budgets and insights.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.spending_by_category(conn, start_date, end_date)


@_tool
def spending_by_merchant(
    start_date: _Start,
    end_date: _End,
    limit: Annotated[int, Field(description="Merchants to return, 1 to 100.")] = tools.MERCHANT_DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Spending per merchant over a date range, largest first. Refunds are netted against the merchant of
    the original expense. Expenses with no merchant appear with merchant null. total_expense_minor is the
    period's whole expense; items may not sum to it, and truncated is true when more merchants exist.

    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.spending_by_merchant(conn, start_date, end_date, limit)


@_tool
def accounts_and_balances() -> dict[str, Any]:
    """Active accounts with current balances, credit limits and liquidity flags. FinSight's internal
    system accounts are left out.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.accounts_and_balances(conn)


@_tool
def bills() -> dict[str, Any]:
    """Recurring bills and subscriptions: expected amount, frequency, next due date, latest charge, and
    price-creep fields (price_change_bps, is_price_creep).
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.bills(conn, _today())


@_tool
def budgets(month: _Month = None) -> dict[str, Any]:
    """The monthly budget for YYYY-MM (default the current month): total and per-category limits with
    the amount spent so far. budget is null when that month has no budget.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.budgets(conn, month, _today())


@_tool
def goals() -> dict[str, Any]:
    """Financial goals with target amount, amount saved so far, monthly contribution, target date and
    status.
    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.goals(conn)


@_tool
def tax_summary(
    financial_year: Annotated[
        str | None, Field(description="Financial year like 2026-27 (April to March). Omit for this year.")
    ] = None,
) -> dict[str, Any]:
    """Tax-tagged spending for a financial year, by tax section, with informational old-regime limits.

    Each amount has an exact `_minor` value in paise and a ready `_rupees` string.
    Quote the `_rupees` string as written; never convert or recompute."""
    with open_reader() as conn:
        return tools.tax_summary(conn, financial_year, _today())


@_tool
def search_merchants(
    query: Annotated[str, Field(description="Part of a merchant name. Case-insensitive.")],
    limit: Annotated[int, Field(description="Merchants to return, 1 to 100.")] = tools.MERCHANT_DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Find merchants by part of their name. Returns merchant ids and names, which can be used as
    text in list_transactions' merchant filter."""
    with open_reader() as conn:
        return tools.search_merchants(conn, query, limit)


# ------------------------------------------------------------------- entry


def main() -> int:
    """Check the database, then serve MCP over stdio. Errors go to stderr; stdout is protocol only."""
    try:
        resolve_db_path(get_settings())
    except MissingDatabaseError as error:
        print(f"finsight-mcp: {error} Looked at: {error.path.resolve()}", file=sys.stderr)
        return 1
    except DatabaseUnavailableError as error:
        print(f"finsight-mcp: {error}", file=sys.stderr)
        return 1
    except ValidationError:
        print("finsight-mcp: the FINSIGHT_* settings are invalid.", file=sys.stderr)
        return 1
    mcp.run("stdio")
    return 0
