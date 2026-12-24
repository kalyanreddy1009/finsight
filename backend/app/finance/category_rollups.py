"""Monthly category rollups: spending per category per month, read from the table the posting trigger keeps.

Migration 0015 adds an entry's figures when it posts, and backfills existing entries with the same rules
as ``_FRESH_SQL``. The rules:
- An expense line is a line on an EXPENSE account that is a category's ledger account. Only the owner's
  share is booked there, so a split expense counts its share only.
- A REFUND entry, and a REVERSAL of a REFUND, adds minus its signed sum to refund_credit_minor.
- Every other entry adds its signed sum to gross_debit_minor, so reversing or correcting an expense lowers it.
- reimbursement_credit_minor is always 0. The ledger books only the owner's share to a category; money
  owed by others goes to a separate account.
- net_expense_minor is the signed sum, so net = gross - refund - reimbursement in every row.
- tx_count counts the posted entries that touch the category.
"""

import sqlite3
from datetime import date
from typing import Any

from app.finance.insights import clean_name, shift_month

DEFAULT_MONTHS = 6
MAX_MONTHS = 60
_COLUMNS = (
    "gross_debit_minor",
    "refund_credit_minor",
    "reimbursement_credit_minor",
    "net_expense_minor",
    "tx_count",
)
_IS_REFUND = (
    "(e.entry_type = 'REFUND' OR (e.entry_type = 'REVERSAL' AND EXISTS ("
    "SELECT 1 FROM journal_entries r WHERE r.id = e.reverses_journal_entry_id AND r.entry_type = 'REFUND')))"
)
# Fresh figures from POSTED journal lines, per month and category. Migration 0015 uses the same rules.
_FRESH_SQL = (
    "SELECT year_month, category_id, "
    "SUM(CASE WHEN is_refund THEN 0 ELSE amount END) AS gross_debit_minor, "
    "SUM(CASE WHEN is_refund THEN -amount ELSE 0 END) AS refund_credit_minor, "
    "0 AS reimbursement_credit_minor, "
    "SUM(amount) AS net_expense_minor, COUNT(*) AS tx_count "
    "FROM (SELECT substr(e.entry_date, 1, 7) AS year_month, c.id AS category_id, "
    "SUM(l.signed_amount_minor) AS amount, " + _IS_REFUND + " AS is_refund "
    "FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
    "JOIN accounts a ON a.id = l.account_id JOIN categories c ON c.ledger_account_id = l.account_id "
    "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' GROUP BY e.id, c.id) "
    "GROUP BY year_month, category_id"
)
_MISMATCH_SQL = (
    f"WITH fresh AS ({_FRESH_SQL}) "
    "SELECT f.year_month, f.category_id FROM fresh f LEFT JOIN monthly_category_rollups r "
    "ON r.year_month = f.year_month AND r.category_id = f.category_id "
    "WHERE r.category_id IS NULL OR "
    + " OR ".join(f"r.{column} IS NOT f.{column}" for column in _COLUMNS)
    + " UNION "
    "SELECT r.year_month, r.category_id FROM monthly_category_rollups r LEFT JOIN fresh f "
    "ON f.year_month = r.year_month AND f.category_id = r.category_id "
    "WHERE f.category_id IS NULL ORDER BY 1, 2"
)
_TOTALS_SQL = (
    "SELECT r.year_month, r.category_id, c.name, r.net_expense_minor "
    "FROM monthly_category_rollups r JOIN categories c ON c.id = r.category_id "
    "WHERE r.year_month BETWEEN ? AND ?"
)


def mismatches(conn: sqlite3.Connection) -> tuple[tuple[str, str], ...]:
    """(year_month, category_id) pairs where the table and a fresh calculation differ, either way."""
    return tuple((row[0], row[1]) for row in conn.execute(_MISMATCH_SQL).fetchall())


def monthly_totals(conn: sqlite3.Connection, today: date, months: int = DEFAULT_MONTHS) -> dict[str, Any]:
    """Net expense per category for ``months`` months, oldest first, ending in ``today``'s month.

    Reads only the rollup table and categories. Categories with no non-zero month are left out.
    """
    if isinstance(months, bool) or not isinstance(months, int) or not 1 <= months <= MAX_MONTHS:
        raise ValueError(f"months must be between 1 and {MAX_MONTHS}")
    first = today.replace(day=1)
    keys = [shift_month(first, offset).strftime("%Y-%m") for offset in range(1 - months, 1)]
    position = {key: index for index, key in enumerate(keys)}
    rows = conn.execute(_TOTALS_SQL, (keys[0], keys[-1])).fetchall()
    series: dict[str, dict[str, Any]] = {}
    for row in rows:
        entry = series.setdefault(
            row["category_id"],
            {"category_id": row["category_id"], "name": clean_name(row["name"]), "monthly": [0] * months},
        )
        entry["monthly"][position[row["year_month"]]] = row["net_expense_minor"]
    categories = [
        {
            "category_id": entry["category_id"],
            "name": entry["name"],
            "total_minor": sum(entry["monthly"]),
            "monthly_minor": entry["monthly"],
        }
        for entry in series.values()
        if any(entry["monthly"])
    ]
    categories.sort(key=lambda item: (-item["total_minor"], item["name"], item["category_id"]))
    return {"months": keys, "categories": categories}
