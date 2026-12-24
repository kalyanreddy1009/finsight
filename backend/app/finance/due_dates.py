"""Effective due dates for recurring bills.

The stored next_expected_date is never rewritten by reading. When a date is read, counted charges settle the
bill and move the effective date on, so a bill paid but never marked as paid still moves. A charge settles a
bill when it is linked to the bill's merchant, or is unlinked and described by exactly its name; is for a
similar amount; and is dated from a few days before the due date onwards. The date then moves on one period,
or as many as it takes to pass the charge. A charge listed in used_bill_payments never settles again.
The settling rules are pure; only the reads at the end use SQL.
"""

import calendar
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any, NamedTuple

from app.finance import price_creep

Record = dict[str, Any]

MONTHS_PER_FREQUENCY = {"MONTHLY": 1, "QUARTERLY": 3, "YEARLY": 12}
WEEKLY_EARLY_DAYS = 2
OTHER_EARLY_DAYS = 5
AMOUNT_RATIO = 2
RULE_SQL = (
    "SELECT r.id, r.merchant_id, m.canonical_name AS merchant_name, r.category_id, "
    "r.expected_amount_minor, r.frequency, r.next_expected_date, r.expected_day_of_month, "
    "r.is_mandatory, r.is_active FROM recurring_rules r JOIN merchants m ON m.id = r.merchant_id"
)
UNUSED_SQL = "NOT EXISTS (SELECT 1 FROM used_bill_payments u WHERE u.transaction_id = t.id)"
BILL_FIELDS = (
    "id",
    "merchant_id",
    "merchant_name",
    "category_id",
    "expected_amount_minor",
    "frequency",
    "next_expected_date",
    "is_mandatory",
)


class Charge(NamedTuple):
    merchant_id: str
    day: date
    amount_minor: int
    id: str


# ------------------------------------------------------------- date maths


def next_occurrence(current: date, frequency: str, day_of_month: int | None) -> date:
    """Return the next due date one period after ``current``.

    WEEKLY adds seven days. MONTHLY, QUARTERLY and YEARLY move the month forward and use
    ``day_of_month`` (or the current day when None), clamped to the target month's last day.
    """
    if frequency == "WEEKLY":
        return current + timedelta(days=7)
    if frequency not in MONTHS_PER_FREQUENCY:
        raise ValueError(f"Unknown frequency: {frequency}")
    total = current.year * 12 + (current.month - 1) + MONTHS_PER_FREQUENCY[frequency]
    year, month_index = divmod(total, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day_of_month or current.day, last_day))


# ------------------------------------------------------------ settling rules


def early_window(frequency: str) -> timedelta:
    """How many days before the due date a payment may come and still settle the bill."""
    return timedelta(days=WEEKLY_EARLY_DAYS if frequency == "WEEKLY" else OTHER_EARLY_DAYS)


def _amount_fits(expected: int, paid: int) -> bool:
    return paid * AMOUNT_RATIO >= expected and paid <= expected * AMOUNT_RATIO


def _settling_rule(
    rules: Sequence[Mapping[str, Any]], due: dict[str, date], charge: Charge
) -> Mapping | None:
    candidates = [
        rule
        for rule in rules
        if rule["is_active"]
        and rule["merchant_id"] == charge.merchant_id
        and due[rule["id"]] - early_window(rule["frequency"]) <= charge.day
        and _amount_fits(rule["expected_amount_minor"], charge.amount_minor)
    ]
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda rule: (
            abs(charge.amount_minor - rule["expected_amount_minor"]),
            due[rule["id"]],
            rule["id"],
        ),
    )


def _roll_past(rule: Mapping[str, Any], current: date, charge_day: date) -> date:
    """Step the due date one period, then on until it is after the charge day.

    A late payment is never also an early one for the next period: an extra reminder beats a missed one.
    """
    moved = next_occurrence(current, rule["frequency"], rule["expected_day_of_month"])
    while moved <= charge_day:
        moved = next_occurrence(moved, rule["frequency"], rule["expected_day_of_month"])
    return moved


def settle_charges(
    rules: Sequence[Mapping[str, Any]], charges: Sequence[Charge]
) -> tuple[dict[str, date], list[tuple[str, str]]]:
    """Effective due date per rule, and (charge id, rule id) for each charge that moved a rule's date.

    Each charge settles at most one rule, oldest charge first.
    """
    due = {rule["id"]: rule["next_expected_date"] for rule in rules}
    used: list[tuple[str, str]] = []
    for charge in sorted(charges, key=lambda item: item.day):
        rule = _settling_rule(rules, due, charge)
        if rule is not None:
            due[rule["id"]] = _roll_past(rule, due[rule["id"]], charge.day)
            used.append((charge.id, rule["id"]))
    return due, used


def settle_due_dates(rules: Sequence[Mapping[str, Any]], charges: Sequence[Charge]) -> dict[str, date]:
    """Effective due date per rule; see settle_charges."""
    return settle_charges(rules, charges)[0]


# ---------------------------------------------------------------- reads


def _as_date(value: date | str) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


def _counted_charges(
    conn: sqlite3.Connection, merchant_ids: list[str], first: date, today: date
) -> list[Charge]:
    """Unused counted charges of these merchants. A hand-entered expense has no merchant, so
    an unlinked one belongs to a merchant only when its description is exactly the merchant's name."""
    marks = ",".join("?" * len(merchant_ids))
    counted = f"{price_creep.COUNTED_SQL} AND t.transaction_date >= ? AND t.transaction_date <= ?"
    columns = "t.amount_minor, t.transaction_date, t.created_at AS created, t.id AS tx_id"
    # Two branches instead of one OR join, and the names read once: SQLite is far slower otherwise.
    rows = conn.execute(
        "WITH wanted AS MATERIALIZED (SELECT id, canonical_name AS name FROM merchants "  # noqa: S608
        f"WHERE id IN ({marks})) "
        f"SELECT t.merchant_id, {columns} {price_creep.FROM_COUNTED_SQL} "
        f"WHERE {counted} AND {UNUSED_SQL} AND t.merchant_id IN (SELECT id FROM wanted) UNION ALL "
        f"SELECT w.id, {columns} {price_creep.FROM_COUNTED_SQL} "
        "JOIN wanted w ON w.name = t.clean_description COLLATE NOCASE "
        f"WHERE {counted} AND {UNUSED_SQL} AND t.merchant_id IS NULL "
        "ORDER BY transaction_date, created, tx_id",
        [*merchant_ids, *[first.isoformat(), today.isoformat()] * 2],
    ).fetchall()
    return [
        Charge(
            row["merchant_id"],
            date.fromisoformat(row["transaction_date"]),
            row["amount_minor"],
            row["tx_id"],
        )
        for row in rows
    ]


def effective_settlement(
    conn: sqlite3.Connection, rules: Sequence[Mapping[str, Any]], today: date
) -> tuple[dict[str, date], list[tuple[str, str]]]:
    """Effective due date per rule, and (charge id, rule id) pairs that moved them, read up to today."""
    normalised = [{**rule, "next_expected_date": _as_date(rule["next_expected_date"])} for rule in rules]
    active = [rule for rule in normalised if rule["is_active"]]
    if not active:
        return settle_charges(normalised, [])
    first = min(rule["next_expected_date"] for rule in active) - timedelta(days=OTHER_EARLY_DAYS)
    merchants = sorted({rule["merchant_id"] for rule in active})
    return settle_charges(normalised, _counted_charges(conn, merchants, first, today))


def effective_due_dates(
    conn: sqlite3.Connection, rules: Sequence[Mapping[str, Any]], today: date
) -> dict[str, date]:
    """Effective due date for each rule, from one read of its merchants' counted charges up to today."""
    return effective_settlement(conn, rules, today)[0]


def effective_bills(conn: sqlite3.Connection, today: date) -> list[Record]:
    """Every recurring rule with its effective next_expected_date (ISO), ordered by date then id."""
    rules = [dict(row) for row in conn.execute(RULE_SQL).fetchall()]  # noqa: S608
    due = effective_due_dates(conn, rules, today)
    bills = [
        {
            **rule,
            "next_expected_date": due[rule["id"]].isoformat(),
            "is_mandatory": bool(rule["is_mandatory"]),
            "is_active": bool(rule["is_active"]),
        }
        for rule in rules
    ]
    return sorted(bills, key=lambda bill: (bill["next_expected_date"], bill["id"]))


def bill_item(bill: Mapping[str, Any]) -> Record:
    """The public bill shape used by the dashboard lists."""
    return {**{name: bill[name] for name in BILL_FIELDS}, "is_mandatory": bool(bill["is_mandatory"])}
