"""Net worth: the current figure shared with the dashboard, and month-end history from the ledger.

Integer paise only. Assets are positive and liabilities negative (the ledger's own sign), so
assets + liabilities is net worth. History counts POSTED journal lines of ASSET and LIABILITY
accounts; the current month uses each active account's current balance. All SQL is parameterised.
"""

import sqlite3
from datetime import date, timedelta
from typing import Any

from app.finance.insights import shift_month

Record = dict[str, Any]

DEFAULT_MONTHS = 12
MAX_MONTHS = 60

_CURRENT_SQL = (
    "SELECT account_class, COALESCE(SUM(current_balance_minor), 0) AS total_minor FROM accounts "
    "WHERE is_active = 1 AND account_class IN ('ASSET', 'LIABILITY') GROUP BY account_class"
)
_LEDGER_SQL = (
    "SELECT substr(e.entry_date, 1, 7) AS year_month, a.account_class, "
    "COALESCE(SUM(l.signed_amount_minor), 0) AS total_minor "
    "FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
    "JOIN accounts a ON a.id = l.account_id "
    "WHERE e.status = 'POSTED' AND a.account_class IN ('ASSET', 'LIABILITY') AND e.entry_date < ? "
    # A cancelled opening balance (and its same-day reversal) leaves no trace in the history.
    "AND NOT (e.entry_type = 'OPENING_BALANCE' AND EXISTS (SELECT 1 FROM journal_entries r "
    "WHERE r.reverses_journal_entry_id = e.id AND r.entry_date = e.entry_date)) "
    "AND NOT (e.entry_type = 'REVERSAL' AND EXISTS (SELECT 1 FROM journal_entries o "
    "WHERE o.id = e.reverses_journal_entry_id AND o.entry_type = 'OPENING_BALANCE' "
    "AND o.entry_date = e.entry_date)) "
    "GROUP BY year_month, a.account_class"
)


def current_split(conn: sqlite3.Connection) -> tuple[int, int]:
    """(assets_minor, liabilities_minor) over active accounts at their current balances."""
    rows = conn.execute(_CURRENT_SQL).fetchall()
    totals = {row["account_class"]: int(row["total_minor"]) for row in rows}
    return totals.get("ASSET", 0), totals.get("LIABILITY", 0)


def _monthly_deltas(conn: sqlite3.Connection, before: date) -> dict[date, dict[str, int]]:
    """first-of-month -> {account_class: delta} for POSTED lines of entries dated before ``before``."""
    rows = conn.execute(_LEDGER_SQL, (before.isoformat(),)).fetchall()
    deltas: dict[date, dict[str, int]] = {}
    for row in rows:
        month = date.fromisoformat(f"{row['year_month']}-01")
        deltas.setdefault(month, {})[row["account_class"]] = int(row["total_minor"])
    return deltas


def _point(day: date, assets: int, liabilities: int) -> Record:
    return {
        "month": day.strftime("%Y-%m"),
        "date": day.isoformat(),
        "assets_minor": assets,
        "liabilities_minor": liabilities,
        "net_worth_minor": assets + liabilities,
    }


def history(conn: sqlite3.Connection, today: date, months: int) -> Record:
    """One point per calendar month for the last ``months`` months, oldest first, no gaps.

    Months before the first posted ASSET or LIABILITY entry are left out. The last point is the
    current month, dated ``today``, and equals the dashboard's net worth.
    """
    current_first = today.replace(day=1)
    window_first = shift_month(current_first, 1 - months)
    deltas = _monthly_deltas(conn, shift_month(current_first, 1))
    running = {"ASSET": 0, "LIABILITY": 0}
    points: list[Record] = []
    month = min([*deltas, current_first])
    while month < current_first:
        for account_class, delta in deltas.get(month, {}).items():
            running[account_class] += delta
        if month >= window_first:
            month_end = shift_month(month, 1) - timedelta(days=1)
            points.append(_point(month_end, running["ASSET"], running["LIABILITY"]))
        month = shift_month(month, 1)
    assets, liabilities = current_split(conn)
    points.append(_point(today, assets, liabilities))
    return {"as_of": today.isoformat(), "points": points}
