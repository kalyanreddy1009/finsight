"""Subscription price-creep detection for recurring bills.

A rule's latest charge is its merchant's most recent counted expense. "Counted" is the posted-spending
filter the budgets and insights use: POSTED entries, rows not SUPERSEDED (reversed or replaced),
DEBIT EXPENSE rows. Money is integer paise; percentages are integer basis points.
"""

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

BASIS_POINTS = 10_000
PERCENT_TO_BPS = 100
_ESCAPE = "\\"
COUNTED_SQL = (
    "e.status = 'POSTED' AND t.review_status != 'SUPERSEDED' "
    "AND t.transaction_type = 'EXPENSE' AND t.direction = 'DEBIT'"
)
# Newest first; the id is a last resort so equal timestamps still pick one row deterministically.
_NEWEST_FIRST = "t.transaction_date DESC, t.created_at DESC, t.id DESC"
FROM_COUNTED_SQL = "FROM transactions t JOIN journal_entries e ON e.id = t.journal_entry_id"


def latest_charges(
    conn: sqlite3.Connection, rules: Sequence[Mapping[str, Any]]
) -> dict[str, tuple[int, str]]:
    """Map rule id to (amount_minor, transaction_date) of its latest counted charge.

    A rule matches its merchant_id first. Rules with no merchant match fall back to a case-insensitive
    match of the merchant name inside clean_description. Rules with no charge are left out of the result.
    """
    if not rules:
        return {}
    by_merchant = _latest_by_merchant(conn, sorted({rule["merchant_id"] for rule in rules}))
    found: dict[str, tuple[int, str]] = {}
    unmatched: list[Mapping[str, Any]] = []
    for rule in rules:
        charge = by_merchant.get(rule["merchant_id"])
        if charge is None:
            unmatched.append(rule)
        else:
            found[rule["id"]] = charge
    found.update(_latest_by_description(conn, unmatched))
    return found


def assess(
    expected_minor: int, latest_minor: int | None, threshold_pct: float
) -> dict[str, int | bool | None]:
    """Compare the latest charge with the expected amount, in basis points.

    Creep means the latest charge is above expected by more than the threshold. Exactly at the
    threshold is not creep, and a price drop never is.
    """
    change_bps = None
    if latest_minor is not None and expected_minor > 0:
        change_bps = (latest_minor - expected_minor) * BASIS_POINTS // expected_minor
    threshold_bps = round(threshold_pct * PERCENT_TO_BPS)
    is_creep = change_bps is not None and latest_minor > expected_minor and change_bps > threshold_bps
    return {"latest_charge_minor": latest_minor, "price_change_bps": change_bps, "is_price_creep": is_creep}


def _latest_by_merchant(conn: sqlite3.Connection, merchant_ids: list[str]) -> dict[str, tuple[int, str]]:
    marks = ",".join("?" * len(merchant_ids))
    rows = conn.execute(
        "SELECT merchant_id, amount_minor, transaction_date FROM ("  # noqa: S608
        "SELECT t.merchant_id, t.amount_minor, t.transaction_date, "
        f"ROW_NUMBER() OVER (PARTITION BY t.merchant_id ORDER BY {_NEWEST_FIRST}) AS rn "
        f"{FROM_COUNTED_SQL} WHERE {COUNTED_SQL} AND t.merchant_id IN ({marks})"
        ") WHERE rn = 1",
        merchant_ids,
    ).fetchall()
    return {row["merchant_id"]: (row["amount_minor"], row["transaction_date"]) for row in rows}


def _latest_by_description(
    conn: sqlite3.Connection, rules: Sequence[Mapping[str, Any]]
) -> dict[str, tuple[int, str]]:
    # A blank name would become "%%" and match every description, so such rules have no fallback.
    named = [rule for rule in rules if rule["merchant_name"].strip()]
    if not named:
        return {}
    rules = named
    marks = ", ".join("(?, ?)" for _ in rules)
    params = [value for rule in rules for value in (rule["id"], _contains_pattern(rule["merchant_name"]))]
    rows = conn.execute(
        f"WITH wanted(rule_id, pattern) AS (VALUES {marks}) "  # noqa: S608
        "SELECT rule_id, amount_minor, transaction_date FROM ("
        "SELECT w.rule_id, t.amount_minor, t.transaction_date, "
        f"ROW_NUMBER() OVER (PARTITION BY w.rule_id ORDER BY {_NEWEST_FIRST}) AS rn "
        "FROM wanted w JOIN transactions t "
        f"ON t.clean_description LIKE w.pattern ESCAPE '{_ESCAPE}' "
        f"JOIN journal_entries e ON e.id = t.journal_entry_id WHERE {COUNTED_SQL}"
        ") WHERE rn = 1",
        params,
    ).fetchall()
    return {row["rule_id"]: (row["amount_minor"], row["transaction_date"]) for row in rows}


def _contains_pattern(name: str) -> str:
    """LIKE pattern matching ``name`` anywhere, with % and _ in the name matched literally."""
    escaped = name.replace(_ESCAPE, _ESCAPE * 2).replace("%", _ESCAPE + "%").replace("_", _ESCAPE + "_")
    return f"%{escaped}%"
