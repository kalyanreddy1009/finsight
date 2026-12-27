"""States a zero that a lookup leaves out.

The spending lookups list only categories with spending, so "nothing on Rent" shows up as a missing row and a
small model fills the gap with a guess. When the question names a category and the ledger confirms that it
had no spending in the period, its row is added with a zero amount. Nothing else in the result changes.
"""

import sqlite3
from datetime import date
from typing import Any

from app.ai.question_hints import names_in
from app.finance.insights import clean_name

Record = dict[str, Any]

_NET_SPEND_SQL = (
    "SELECT COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
    "JOIN journal_entries e ON e.id = l.journal_entry_id "
    "WHERE e.status = 'POSTED' AND l.account_id = ? AND e.entry_date BETWEEN ? AND ?"
)
_HAS_RECORDS_SQL = "SELECT 1 FROM journal_entries WHERE status = 'POSTED' AND entry_date <= ? LIMIT 1"


def _period(name: str, payload: Record) -> tuple[str, str] | None:
    if name == "spending_by_category":
        return payload["start_date"], payload["end_date"]
    if name == "monthly_summary":
        return date.fromisoformat(payload["as_of"]).replace(day=1).isoformat(), payload["as_of"]
    return None


def with_zero_rows(
    name: str, payload: Record, question: str, conn: sqlite3.Connection, today: date
) -> Record:
    """The lookup result, plus a zero row for each category the question names that had no spending.

    A period that has not started, or that ends before the first record, gets no zero: nothing is known.
    A category marked private never gets a row.
    """
    period = _period(name, payload)
    if period is None or period[0] > today.isoformat():
        return payload
    rows = conn.execute(
        "SELECT id, name, ledger_account_id, is_sensitive_private FROM categories "
        "WHERE category_type = 'EXPENSE'"
    )
    by_name: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        by_name.setdefault(row["name"].casefold(), []).append(row)
    named = [by_name[key] for key in names_in(question, by_name)]
    named = [same for same in named if not any(row["is_sensitive_private"] for row in same)]
    if not named or conn.execute(_HAS_RECORDS_SQL, (period[1],)).fetchone() is None:
        return payload
    listed = {item["category_id"] for item in payload["categories"]}
    # Categories may share a name, so a zero needs every one of them to be empty.
    zero = [
        {"category_id": same[0]["id"], "name": clean_name(same[0]["name"]), "spent_minor": 0, "share_bp": 0}
        for same in named
        if all(row["id"] not in listed and _net_spend(conn, row, period) == 0 for row in same)
    ]
    return {**payload, "categories": [*payload["categories"], *zero]} if zero else payload


def _net_spend(conn: sqlite3.Connection, category: sqlite3.Row, period: tuple[str, str]) -> int:
    return int(conn.execute(_NET_SPEND_SQL, (category["ledger_account_id"], *period)).fetchone()[0])
