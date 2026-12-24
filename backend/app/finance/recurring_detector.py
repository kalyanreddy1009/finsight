"""Suggest recurring bills from a merchant's past counted charges. Suggestions only; nothing is stored.

A merchant is suggested when its newest charges repeat at a regular gap (weekly, monthly, quarterly or
yearly) at a steady amount, and the latest charge is not long overdue. The rules are conservative on
purpose: a missed bill costs less than a wrong one, because saved mandatory bills lower safe-to-spend.
Money is integer paise; tolerances are whole percents.
"""

import calendar
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.database.session import transaction
from app.finance.plan_queries import _TAX_REFUNDED_SQL, next_occurrence
from app.finance.price_creep import COUNTED_SQL, FROM_COUNTED_SQL

LOOKBACK_DAYS = 800
PERCENT = 100
# A price change is accepted only when the new price is this steady; a rule's own tolerance caps it.
PRICE_CHANGE_TOLERANCE_PCT = 10


@dataclass(frozen=True)
class Charge:
    day: date
    amount_minor: int


@dataclass(frozen=True)
class Rule:
    frequency: str
    min_gap_days: int
    max_gap_days: int
    min_count: int
    tolerance_pct: int
    grace_days: int


@dataclass(frozen=True)
class Detection:
    frequency: str
    occurrences: int
    expected_amount_minor: int
    last_charge_date: date
    next_expected_date: date


WEEKLY_RULE = Rule("WEEKLY", min_gap_days=6, max_gap_days=8, min_count=4, tolerance_pct=5, grace_days=3)
MONTHLY_RULE = Rule("MONTHLY", min_gap_days=26, max_gap_days=35, min_count=3, tolerance_pct=30, grace_days=10)
QUARTERLY_RULE = Rule(
    "QUARTERLY", min_gap_days=84, max_gap_days=98, min_count=3, tolerance_pct=30, grace_days=15
)
YEARLY_RULE = Rule("YEARLY", min_gap_days=355, max_gap_days=375, min_count=2, tolerance_pct=30, grace_days=30)
RULES = (WEEKLY_RULE, MONTHLY_RULE, QUARTERLY_RULE, YEARLY_RULE)

# One row per live counted charge of a merchant, oldest first within each merchant. A charge whose live
# refunds cover its amount is left out. Charges with no category are left out too, because a suggestion
# must name a category to be accepted.
_CHARGES_SQL = (
    "SELECT t.merchant_id, m.canonical_name AS merchant_name, t.category_id, c.name AS category_name, "
    "t.transaction_date, t.amount_minor "
    f"{FROM_COUNTED_SQL} JOIN merchants m ON m.id = t.merchant_id JOIN categories c ON c.id = t.category_id "
    f"WHERE {COUNTED_SQL} AND t.merchant_id IS NOT NULL AND t.transaction_date BETWEEN ? AND ? "
    f"AND {_TAX_REFUNDED_SQL} < t.amount_minor "
    "AND t.merchant_id NOT IN (SELECT merchant_id FROM recurring_rules) "
    "AND t.merchant_id NOT IN (SELECT merchant_id FROM dismissed_recurring_merchants) "
    "ORDER BY t.merchant_id, t.transaction_date, t.created_at, t.id"
)


def detect_run(charges: Sequence[Charge], today: date) -> Detection | None:
    """Detect a recurring bill in one merchant's charges (oldest first); None when there is none.

    Rules are checked in table order, and the first that fits wins.
    """
    for rule in RULES:
        detection = _detect_with_rule(charges, today, rule)
        if detection is not None:
            return detection
    return None


def list_suggestions(conn: sqlite3.Connection, today: date) -> list[dict[str, Any]]:
    """Suggested recurring bills as of ``today``, sorted by next expected date, name, then merchant id."""
    window_start = today - timedelta(days=LOOKBACK_DAYS)
    rows = conn.execute(_CHARGES_SQL, (window_start.isoformat(), today.isoformat())).fetchall()
    by_merchant: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        by_merchant[row["merchant_id"]].append(row)
    suggestions = []
    for merchant_rows in by_merchant.values():
        charges = [_charge(row) for row in merchant_rows]
        found = detect_run(charges, today)
        if found is not None:
            suggestions.append(_suggestion(merchant_rows[-1], found))
    return sorted(suggestions, key=_sort_key)


def dismiss(conn: sqlite3.Connection, merchant_id: str) -> bool:
    """Stop suggesting a merchant. True when the merchant exists; dismissing it again changes nothing."""
    with transaction(conn):
        found = conn.execute("SELECT 1 FROM merchants WHERE id = ?", (merchant_id,)).fetchone() is not None
        if found:
            conn.execute(
                "INSERT OR IGNORE INTO dismissed_recurring_merchants (merchant_id) VALUES (?)", (merchant_id,)
            )
    return found


def _detect_with_rule(charges: Sequence[Charge], today: date, rule: Rule) -> Detection | None:
    run = _newest_run(charges, rule)
    if len(run) < rule.min_count:
        return None
    if not _steady(run, rule.tolerance_pct):
        run = _price_change_window(run, rule)
        if run is None:
            return None
    newest = run[-1]
    day_of_month = _day_of_month(run)
    first_due = next_occurrence(newest.day, rule.frequency, day_of_month)
    if today > first_due + timedelta(days=rule.grace_days):
        return None
    next_date = first_due
    while next_date < today:
        next_date = next_occurrence(next_date, rule.frequency, day_of_month)
    return Detection(
        frequency=rule.frequency,
        occurrences=len(run),
        expected_amount_minor=newest.amount_minor,
        last_charge_date=newest.day,
        next_expected_date=next_date,
    )


def _price_change_window(run: list[Charge], rule: Rule) -> list[Charge] | None:
    """All the newest charges at one steady new price, when a steady earlier price came before them."""
    tolerance = min(PRICE_CHANGE_TOLERANCE_PCT, rule.tolerance_pct)
    start = len(run) - 1
    while start > 0 and _steady(run[start - 1 :], tolerance):
        start -= 1
    earlier = run[max(0, start - rule.min_count) : start]
    if len(run) - start < rule.min_count or not earlier or not _steady(earlier, rule.tolerance_pct):
        return None
    return run[start:]


def _newest_run(charges: Sequence[Charge], rule: Rule) -> list[Charge]:
    """Walk back from the newest charge while each gap fits the rule; return the run, oldest first."""
    if not charges:
        return []
    start = len(charges) - 1
    while start > 0 and _gap_fits(charges[start - 1].day, charges[start].day, rule):
        start -= 1
    return list(charges[start:])


def _gap_fits(older: date, newer: date, rule: Rule) -> bool:
    return rule.min_gap_days <= (newer - older).days <= rule.max_gap_days


def _steady(run: Sequence[Charge], tolerance_pct: int) -> bool:
    """True when every amount is within the tolerance of the run's median (lower middle when even)."""
    amounts = sorted(charge.amount_minor for charge in run)
    median = amounts[(len(amounts) - 1) // 2]
    return all(abs(amount - median) * PERCENT <= tolerance_pct * median for amount in amounts)


def _day_of_month(run: Sequence[Charge]) -> int:
    """Day that future due dates keep: the newest day, or the run's largest day when it is a month end."""
    newest = run[-1].day
    if newest.day == calendar.monthrange(newest.year, newest.month)[1]:
        return max(charge.day.day for charge in run)
    return newest.day


def _charge(row: sqlite3.Row) -> Charge:
    return Charge(date.fromisoformat(row["transaction_date"]), row["amount_minor"])


def _sort_key(item: dict[str, Any]) -> tuple[str, str, str]:
    return item["next_expected_date"], item["merchant_name"], item["merchant_id"]


def _suggestion(newest: sqlite3.Row, found: Detection) -> dict[str, Any]:
    return {
        "merchant_id": newest["merchant_id"],
        "merchant_name": newest["merchant_name"],
        "category_id": newest["category_id"],
        "category_name": newest["category_name"],
        "expected_amount_minor": found.expected_amount_minor,
        "frequency": found.frequency,
        "occurrences": found.occurrences,
        "last_charge_date": found.last_charge_date.isoformat(),
        "next_expected_date": found.next_expected_date.isoformat(),
    }
