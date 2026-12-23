"""States a zero that a lookup leaves out.

The spending lookups list only categories with spending, so "nothing on Rent" shows up as a missing row and a
small model fills the gap with a guess. When the question names a category and the ledger confirms that it
had no spending in the period, its row is added with a zero amount. Nothing else in the result changes.
"""

import sqlite3
from datetime import date
from typing import Any

from app.ai.question_hints import named_categories
from app.finance.insights import clean_name

Record = dict[str, Any]

_NET_SPEND_SQL = (
    "SELECT COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
    "JOIN journal_entries e ON e.id = l.journal_entry_id "
    "WHERE e.status = 'POSTED' AND l.account_id = ? AND e.entry_date BETWEEN ? AND ?"
)


def _period(name: str, payload: Record) -> tuple[str, str] | None:
    if name == "spending_by_category":
        return payload["start_date"], payload["end_date"]
    if name == "monthly_summary":
        return date.fromisoformat(payload["as_of"]).replace(day=1).isoformat(), payload["as_of"]
    return None


def with_zero_rows(name: str, payload: Record, question: str, conn: sqlite3.Connection) -> Record:
    """The lookup result, plus a zero row for each category the question names that had no spending."""
    period = _period(name, payload)
    if period is None:
        return payload
    rows = conn.execute("SELECT id, name, ledger_account_id FROM categories WHERE category_type = 'EXPENSE'")
    expense = {row["name"]: row for row in rows}
    listed = {item["category_id"] for item in payload["categories"]}
    zero = [
        {"category_id": expense[named]["id"], "name": clean_name(named), "spent_minor": 0, "share_bp": 0}
        for named in named_categories(question, expense)
        if expense[named]["id"] not in listed
        and conn.execute(_NET_SPEND_SQL, (expense[named]["ledger_account_id"], *period)).fetchone()[0] == 0
    ]
    return {**payload, "categories": [*payload["categories"], *zero]} if zero else payload
