"""Overdue recurring bills for the Home reminders.

A bill is overdue when its effective due date (see due_dates.py) is before today.
Settling by payments is already applied to that date, so this module only filters.
"""

from datetime import date
from typing import Any

from app.finance.due_dates import bill_item


def overdue_bills(bills: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Active bills whose effective date is before today, in the order given (date, then id)."""
    cutoff = today.isoformat()
    return [bill_item(bill) for bill in bills if bill["is_active"] and bill["next_expected_date"] < cutoff]
