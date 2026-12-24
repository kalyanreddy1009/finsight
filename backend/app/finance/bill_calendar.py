"""Renewal calendar: every due date of the active recurring bills in one month.

Only the stored day of month knows where a bill really falls (a bill due on the 31st goes 31 Jan,
28 Feb, 31 Mar), so the due dates are projected here. Each bill starts at its effective due date,
the one GET /recurring shows, so payments already recorded move it on. The projection is pure;
only read_calendar touches the database, and it reads the bills once.
"""

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from app.finance import plan_queries as plan
from app.finance.due_dates import next_occurrence

MONTHS_AHEAD = 12
Record = dict[str, Any]


def month_label(first: date) -> str:
    return f"{first.year:04d}-{first.month:02d}"


def _effective_date(bill: Mapping[str, Any]) -> date:
    return date.fromisoformat(bill["next_expected_date"])


def _step(bill: Mapping[str, Any], due: date) -> date:
    return next_occurrence(due, bill["frequency"], bill["expected_day_of_month"])


def occurrences_between(bill: Mapping[str, Any], first: date, end: date) -> list[date]:
    """Due dates of one bill, stepped from its effective date, that fall in [first, end)."""
    due = _effective_date(bill)
    while due < first:
        due = _step(bill, due)
    dates: list[date] = []
    while due < end:
        dates.append(due)
        due = _step(bill, due)
    return dates


def _item(bill: Mapping[str, Any], due: date, today: date) -> Record:
    return {
        "rule_id": bill["id"],
        "merchant_name": bill["merchant_name"],
        "amount_minor": bill["expected_amount_minor"],
        "frequency": bill["frequency"],
        "due_date": due.isoformat(),
        "is_overdue": due < today,
        "is_mandatory": bool(bill["is_mandatory"]),
        "is_price_creep": bill["is_price_creep"],
        "price_change_bps": bill["price_change_bps"],
    }


def _order(item: Record) -> tuple[str, str, str]:
    return item["due_date"], item["merchant_name"].lower(), item["rule_id"]


def project_month(bills: Sequence[Mapping[str, Any]], first: date, today: date) -> Record:
    """The calendar for the month starting ``first``. The bills are read, never changed.

    Overdue items are listed only for the clock's month: one per bill whose effective date is before
    it. They are not counted in total_minor.
    """
    end = next_occurrence(first, "MONTHLY", 1)
    active = [bill for bill in bills if bill["is_active"]]
    items = [_item(bill, due, today) for bill in active for due in occurrences_between(bill, first, end)]
    overdue: list[Record] = []
    if first == today.replace(day=1):
        overdue = [
            _item(bill, _effective_date(bill), today) for bill in active if _effective_date(bill) < first
        ]
    items.sort(key=_order)
    overdue.sort(key=_order)
    return {
        "month": month_label(first),
        "today": today.isoformat(),
        "total_minor": sum(item["amount_minor"] for item in items),
        "items": items,
        "overdue_items": overdue,
    }


def read_calendar(conn: sqlite3.Connection, first: date, today: date) -> Record:
    """The calendar for one month, from one read of the recurring bills."""
    return project_month(plan.list_bill_schedule(conn, today), first, today)
