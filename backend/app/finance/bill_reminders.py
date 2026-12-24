"""Overdue recurring bills for the Home reminders.

A bill is overdue once its next expected date has passed. It is left out when its latest counted charge
looks like the payment: dated from PAID_EARLY_DAYS before the due date up to today. Charges dated after
today are not yet known, so they never count.
"""

import sqlite3
from datetime import date, timedelta
from typing import Any

from app.finance import price_creep

PAID_EARLY_DAYS = 5


def overdue_bills(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT r.id, r.merchant_id, m.canonical_name AS merchant_name, r.category_id, "
        "r.expected_amount_minor, r.frequency, r.next_expected_date, r.is_mandatory "
        "FROM recurring_rules r JOIN merchants m ON m.id = r.merchant_id "
        "WHERE r.is_active = 1 AND r.next_expected_date < ? "
        "ORDER BY r.next_expected_date, r.id",
        (today.isoformat(),),
    ).fetchall()
    rules = [{**dict(row), "is_mandatory": bool(row["is_mandatory"])} for row in rows]
    charges = price_creep.latest_charges(conn, rules)
    return [
        rule for rule in rules if not _looks_paid(rule["next_expected_date"], charges.get(rule["id"]), today)
    ]


def _looks_paid(due_iso: str, charge: tuple[int, str] | None, today: date) -> bool:
    if charge is None:
        return False
    due = date.fromisoformat(due_iso)
    charged_on = date.fromisoformat(charge[1])
    return due - timedelta(days=PAID_EARLY_DAYS) <= charged_on <= today
