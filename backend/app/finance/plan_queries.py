"""SQL for budgets, financial goals, recurring bills and the tax summary, plus pure date helpers.

All SQL is parameterised. Dynamic column and table names are fixed literals or allow-listed
field names chosen in code, never user input.
"""

import calendar
import sqlite3
import uuid
from datetime import date, timedelta
from typing import Any

from app.database.session import transaction
from app.finance import price_creep
from app.finance.due_dates import (
    effective_bills,
    effective_due_dates,
    effective_settlement,
    next_occurrence,
)

Record = dict[str, Any]

FY_START_MONTH = 4

GOAL_COLUMNS = (
    "id, name, linked_account_id, target_amount_minor, current_locked_amount_minor, "
    "monthly_contribution_minor, target_date, priority, status, created_at"
)
GOAL_WRITABLE = frozenset(
    {
        "name",
        "linked_account_id",
        "target_amount_minor",
        "current_locked_amount_minor",
        "monthly_contribution_minor",
        "target_date",
        "priority",
        "status",
    }
)
RECURRING_SELECT = (
    "SELECT r.id, r.merchant_id, m.canonical_name AS merchant_name, r.category_id, "
    "c.name AS category_name, r.account_id, r.expected_amount_minor, r.frequency, "
    "r.next_expected_date, r.expected_day_of_month, r.is_mandatory, r.is_active, "
    "r.price_creep_threshold_pct "
    "FROM recurring_rules r JOIN merchants m ON m.id = r.merchant_id "
    "JOIN categories c ON c.id = r.category_id"
)
RECURRING_WRITABLE = frozenset(
    {
        "merchant_id",
        "category_id",
        "account_id",
        "expected_amount_minor",
        "moving_avg_amount_minor",
        "frequency",
        "expected_day_of_month",
        "next_expected_date",
        "is_mandatory",
        "is_active",
    }
)

# Changes to these fields can decide which payments settle a bill.
SETTLING_FIELDS = frozenset({"next_expected_date", "expected_amount_minor", "frequency", "is_active"})
# Stored inputs that the API and assistant never show.
HIDDEN_RULE_FIELDS = frozenset({"price_creep_threshold_pct", "expected_day_of_month"})


_BUDGET_SPENT_SQL = (
    "SELECT COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
    "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
    "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' AND e.entry_date >= ? AND e.entry_date < ?"
)
_BUDGET_CATEGORIES_SQL = (
    "SELECT c.id AS category_id, c.name AS category_name, bc.limit_minor, bc.alert_threshold_pct, "
    "COALESCE((SELECT SUM(l.signed_amount_minor) FROM journal_lines l "
    "JOIN journal_entries e ON e.id = l.journal_entry_id "
    "WHERE l.account_id = c.ledger_account_id AND e.status = 'POSTED' "
    "AND e.entry_date >= ? AND e.entry_date < ?), 0) AS spent_minor "
    "FROM budget_categories bc JOIN categories c ON c.id = bc.category_id "
    "WHERE bc.budget_id = ? ORDER BY c.name, c.id"
)
_TAX_FROM_SQL = "FROM transactions t JOIN journal_entries e ON e.id = t.journal_entry_id "
_TAX_WHERE_SQL = (
    "WHERE t.tax_section != 'NONE' AND t.transaction_type IN ('EXPENSE', 'INVESTMENT') "
    "AND t.review_status != 'SUPERSEDED' AND e.status = 'POSTED' "
    "AND t.transaction_date BETWEEN ? AND ?"
)
# Net user share of a row: its share minus live refunds of it, counted against the original's row and date.
_TAX_REFUNDED_SQL = (
    "COALESCE((SELECT SUM(r.amount_minor) FROM transactions r "
    "JOIN journal_entries re ON re.id = r.journal_entry_id "
    "WHERE r.linked_transaction_id = t.id AND re.entry_type = 'REFUND' AND re.status = 'POSTED' "
    "AND r.review_status != 'SUPERSEDED'), 0)"
)
_TAX_NET_SQL = f"(t.user_share_minor - {_TAX_REFUNDED_SQL})"
_TAX_TOTALS_SQL = (
    "SELECT tax_section, COALESCE(SUM(net_minor), 0) AS total_minor, COUNT(*) AS transaction_count "
    f"FROM (SELECT t.tax_section, {_TAX_NET_SQL} AS net_minor {_TAX_FROM_SQL}{_TAX_WHERE_SQL}) "  # noqa: S608
    "WHERE net_minor > 0 GROUP BY tax_section ORDER BY tax_section"
)
_TAX_ITEMS_SQL = (
    "SELECT t.tax_section, t.id AS transaction_id, t.transaction_date AS date, m.canonical_name AS merchant, "
    f"t.description, {_TAX_NET_SQL} AS amount_minor "
    f"{_TAX_FROM_SQL}LEFT JOIN merchants m ON m.id = t.merchant_id {_TAX_WHERE_SQL} "  # noqa: S608
    f"AND {_TAX_NET_SQL} > 0 "
    "ORDER BY t.tax_section, t.transaction_date, t.id"
)


# ------------------------------------------------------------- pure date maths


def month_range(month: str) -> tuple[str, str]:
    """ISO strings for the first day of YYYY-MM and the first day of the following month."""
    year, number = (int(part) for part in month.split("-"))
    first = date(year, number, 1)
    next_first = first.replace(day=calendar.monthrange(year, number)[1]) + timedelta(days=1)
    return first.isoformat(), next_first.isoformat()


def financial_year(today: date) -> int:
    """FY 2026 runs 2026-04-01 to 2027-03-31; the year is the calendar year it starts in."""
    return today.year if today.month >= FY_START_MONTH else today.year - 1


def rescheduled_day(stored_day: int | None, new_date: date) -> int:
    """Day of month to store when a PATCH moves next_expected_date.

    A new date on the last day of a shorter month keeps a larger stored day, so a day-31 rule
    does not drift to 28 after a clamped date. Otherwise the new date's day is used.
    """
    last_day = calendar.monthrange(new_date.year, new_date.month)[1]
    if stored_day is not None and new_date.day == last_day and stored_day > new_date.day:
        return stored_day
    return new_date.day


def financial_year_bounds(year: int) -> tuple[date, date]:
    return date(year, FY_START_MONTH, 1), date(year + 1, FY_START_MONTH, 1) - timedelta(days=1)


# ------------------------------------------------------------------- helpers


def _db_value(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _insert(conn: sqlite3.Connection, table: str, values: Record, allowed: frozenset[str]) -> None:
    assert set(values) <= allowed, f"unexpected columns for {table}"
    names = ", ".join(values)
    marks = ", ".join("?" * len(values))
    conn.execute(
        f"INSERT INTO {table} ({names}) VALUES ({marks})",  # noqa: S608
        [_db_value(v) for v in values.values()],
    )


def _update(
    conn: sqlite3.Connection, table: str, row_id: str, changes: Record, allowed: frozenset[str]
) -> bool:
    assert set(changes) <= allowed, f"unexpected columns for {table}"
    assignments = ", ".join(f"{name} = ?" for name in changes)
    values = [_db_value(v) for v in changes.values()]
    with transaction(conn):
        cursor = conn.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",  # noqa: S608
            (*values, row_id),
        )
    return cursor.rowcount == 1


def _delete(conn: sqlite3.Connection, table: str, row_id: str) -> bool:
    with transaction(conn):
        cursor = conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))  # noqa: S608
    return cursor.rowcount == 1


def account_exists(conn: sqlite3.Connection, account_id: str) -> bool:
    return conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is not None


def expense_category_ids(conn: sqlite3.Connection, category_ids: list[str]) -> set[str]:
    """The subset of ``category_ids`` that exist and are EXPENSE categories."""
    if not category_ids:
        return set()
    marks = ",".join("?" * len(category_ids))
    rows = conn.execute(
        f"SELECT id FROM categories WHERE category_type = 'EXPENSE' AND id IN ({marks})",  # noqa: S608
        category_ids,
    ).fetchall()
    return {row["id"] for row in rows}


# ------------------------------------------------------------------ budgets


def get_budget(conn: sqlite3.Connection, month: str) -> Record | None:
    row = conn.execute(
        "SELECT id, name, period_month, total_limit_minor FROM budgets WHERE period_month = ?", (month,)
    ).fetchone()
    if row is None:
        return None
    first, next_first = month_range(month)
    categories = conn.execute(_BUDGET_CATEGORIES_SQL, (first, next_first, row["id"])).fetchall()
    spent = conn.execute(_BUDGET_SPENT_SQL, (first, next_first)).fetchone()[0]
    return {**dict(row), "spent_minor": int(spent), "categories": [dict(c) for c in categories]}


def replace_budget(
    conn: sqlite3.Connection, month: str, name: str, total_limit_minor: int, categories: list[Record]
) -> None:
    """Create or replace the month's budget and its category rows in one transaction."""
    with transaction(conn):
        existing = conn.execute("SELECT id FROM budgets WHERE period_month = ?", (month,)).fetchone()
        if existing is None:
            budget_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO budgets (id, name, period_month, total_limit_minor) VALUES (?, ?, ?, ?)",
                (budget_id, name, month, total_limit_minor),
            )
        else:
            budget_id = existing["id"]
            conn.execute(
                "UPDATE budgets SET name = ?, total_limit_minor = ? WHERE id = ?",
                (name, total_limit_minor, budget_id),
            )
            conn.execute("DELETE FROM budget_categories WHERE budget_id = ?", (budget_id,))
        conn.executemany(
            "INSERT INTO budget_categories (id, budget_id, category_id, limit_minor, alert_threshold_pct) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (str(uuid.uuid4()), budget_id, c["category_id"], c["limit_minor"], c["alert_threshold_pct"])
                for c in categories
            ],
        )


def delete_budget(conn: sqlite3.Connection, month: str) -> bool:
    with transaction(conn):
        row = conn.execute("SELECT id FROM budgets WHERE period_month = ?", (month,)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM budget_categories WHERE budget_id = ?", (row["id"],))
        conn.execute("DELETE FROM budgets WHERE id = ?", (row["id"],))
    return True


# -------------------------------------------------------------------- goals


def list_goals(conn: sqlite3.Connection) -> list[Record]:
    rows = conn.execute(f"SELECT {GOAL_COLUMNS} FROM financial_goals ORDER BY priority, created_at, id")  # noqa: S608
    return [dict(r) for r in rows.fetchall()]


def get_goal(conn: sqlite3.Connection, goal_id: str) -> Record | None:
    row = conn.execute(f"SELECT {GOAL_COLUMNS} FROM financial_goals WHERE id = ?", (goal_id,)).fetchone()  # noqa: S608
    return dict(row) if row else None


def create_goal(conn: sqlite3.Connection, fields: Record) -> str:
    goal_id = str(uuid.uuid4())
    with transaction(conn):
        values = {"id": goal_id, **fields, "status": "ACTIVE"}
        _insert(conn, "financial_goals", values, GOAL_WRITABLE | {"id"})
    return goal_id


def update_goal(conn: sqlite3.Connection, goal_id: str, changes: Record) -> bool:
    return _update(conn, "financial_goals", goal_id, changes, GOAL_WRITABLE)


def delete_goal(conn: sqlite3.Connection, goal_id: str) -> bool:
    return _delete(conn, "financial_goals", goal_id)


# ---------------------------------------------------------------- recurring


def _merchant_id(conn: sqlite3.Connection, name: str) -> str:
    """Get-or-create a merchant by canonical name, matching case-insensitively."""
    row = conn.execute("SELECT id FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,)).fetchone()
    if row is not None:
        return row["id"]
    merchant_id = str(uuid.uuid4())
    values = {"id": merchant_id, "canonical_name": name}
    _insert(conn, "merchants", values, frozenset({"id", "canonical_name"}))
    return merchant_id


def _recurring_record(rule: Record, charges: dict[str, tuple[int, str]], next_due: date) -> Record:
    """Public row shape: the stored threshold and day are inputs, and the date shown is the effective one."""
    latest_minor, latest_date = charges.get(rule["id"], (None, None))
    return {
        **{k: v for k, v in rule.items() if k not in HIDDEN_RULE_FIELDS},
        "next_expected_date": next_due.isoformat(),
        "is_mandatory": bool(rule["is_mandatory"]),
        "is_active": bool(rule["is_active"]),
        "latest_charge_date": latest_date,
        **price_creep.assess(rule["expected_amount_minor"], latest_minor, rule["price_creep_threshold_pct"]),
    }


def _with_price_creep(conn: sqlite3.Connection, rows: list[sqlite3.Row], today: date) -> list[Record]:
    rules = [dict(row) for row in rows]
    charges = price_creep.latest_charges(conn, rules)
    due = effective_due_dates(conn, rules, today)
    return [_recurring_record(rule, charges, due[rule["id"]]) for rule in rules]


def list_recurring(conn: sqlite3.Connection, today: date) -> list[Record]:
    rows = conn.execute(RECURRING_SELECT).fetchall()
    records = _with_price_creep(conn, rows, today)
    return sorted(records, key=lambda record: (record["next_expected_date"], record["id"]))


def list_bill_schedule(conn: sqlite3.Connection, today: date) -> list[Record]:
    """The list_recurring rows plus expected_day_of_month, which projects the due dates of each bill."""
    rows = conn.execute(RECURRING_SELECT).fetchall()
    days = {row["id"]: row["expected_day_of_month"] for row in rows}
    records = _with_price_creep(conn, rows, today)
    return [{**record, "expected_day_of_month": days[record["id"]]} for record in records]


def get_recurring(conn: sqlite3.Connection, rule_id: str, today: date) -> Record | None:
    """One bill, read from the full list: a payment can settle only one of a merchant's bills."""
    return next((rule for rule in list_recurring(conn, today) if rule["id"] == rule_id), None)


def create_recurring(conn: sqlite3.Connection, merchant_name: str, fields: Record) -> str:
    """Store a rule; the moving average starts at the expected amount and the day at the due date's day."""
    rule_id = str(uuid.uuid4())
    due = fields["next_expected_date"]
    with transaction(conn):
        _insert(
            conn,
            "recurring_rules",
            {
                "id": rule_id,
                "merchant_id": _merchant_id(conn, merchant_name),
                "category_id": fields["category_id"],
                "account_id": fields["account_id"],
                "expected_amount_minor": fields["expected_amount_minor"],
                "moving_avg_amount_minor": fields["expected_amount_minor"],
                "frequency": fields["frequency"],
                "expected_day_of_month": due.day,
                "next_expected_date": due,
                "is_mandatory": fields["is_mandatory"],
                "is_active": True,
            },
            RECURRING_WRITABLE | {"id"},
        )
    return rule_id


def _merchant_bills(conn: sqlite3.Connection, rule_id: str, *, count_self: bool) -> list[Record]:
    """Every bill of the rule's merchant. count_self counts the rule itself as active."""
    merchant = conn.execute("SELECT merchant_id FROM recurring_rules WHERE id = ?", (rule_id,)).fetchone()
    rows = conn.execute(
        f"{RECURRING_SELECT} WHERE r.merchant_id = ?",  # noqa: S608
        (merchant["merchant_id"],),
    ).fetchall()
    bills = [dict(row) for row in rows]
    if not count_self:
        return bills
    return [{**bill, "is_active": 1} if bill["id"] == rule_id else bill for bill in bills]


def _record_used(conn: sqlite3.Connection, pairs: list[tuple[str, str]]) -> None:
    conn.executemany("INSERT INTO used_bill_payments (transaction_id, rule_id) VALUES (?, ?)", pairs)


def _settle_merchant(conn: sqlite3.Connection, rule_id: str, today: date) -> None:
    """Store each active bill's effective date, and record the payments that moved them as used.

    One payment settles only one of a merchant's bills, so all of them are settled together. Every effective
    date is read before any row is written. Runs inside the caller's transaction.
    """
    bills = _merchant_bills(conn, rule_id, count_self=False)
    due, used = effective_settlement(conn, bills, today)
    conn.executemany(
        "UPDATE recurring_rules SET next_expected_date = ? WHERE id = ?",
        [(due[bill["id"]].isoformat(), bill["id"]) for bill in bills if bill["is_active"]],
    )
    _record_used(conn, used)


def _keep_date(conn: sqlite3.Connection, rule_id: str, today: date) -> None:
    """Keep the bill's stored date: record each payment that would still move it as used by this bill.

    Each pass records a payment, so the loop ends; a pass that finds none raises. A paused bill counts as
    active here, so it keeps a date set on it.
    """
    while True:
        bills = _merchant_bills(conn, rule_id, count_self=True)
        due, used = effective_settlement(conn, bills, today)
        stored = next(bill["next_expected_date"] for bill in bills if bill["id"] == rule_id)
        if due[rule_id].isoformat() == stored:
            return
        moved = [(charge_id, settled) for charge_id, settled in used if settled == rule_id]
        if not moved:
            raise RuntimeError(f"Bill {rule_id} moved without a payment that settled it")
        _record_used(conn, moved)


def update_recurring(conn: sqlite3.Connection, rule_id: str, changes: Record, today: date) -> bool:
    """Apply a PATCH in one transaction.

    A date equal to the one shown is not a change. A settling change settles the merchant's bills, applies the
    changes on the date shown or the new one, then keeps it. A paused bill given no new date is only updated:
    payments made while paused must count once it is active.
    """
    with transaction(conn):
        bill = get_recurring(conn, rule_id, today)
        shown = date.fromisoformat(bill["next_expected_date"])
        values = {
            name: value for name, value in changes.items() if name != "next_expected_date" or value != shown
        }
        if not values:
            return True
        paused_without_date = not bill["is_active"] and "next_expected_date" not in values
        if paused_without_date or not values.keys() & SETTLING_FIELDS:
            return _update(conn, "recurring_rules", rule_id, values, RECURRING_WRITABLE)
        _settle_merchant(conn, rule_id, today)
        if "next_expected_date" in values:
            stored_day = stored_day_of_month(conn, rule_id)
            day = rescheduled_day(stored_day, values["next_expected_date"])
            values = {**values, "expected_day_of_month": day}
        else:
            values = {**values, "next_expected_date": shown}
        changed = _update(conn, "recurring_rules", rule_id, values, RECURRING_WRITABLE)
        _keep_date(conn, rule_id, today)
    return changed


def stored_day_of_month(conn: sqlite3.Connection, rule_id: str) -> int | None:
    row = conn.execute(
        "SELECT expected_day_of_month FROM recurring_rules WHERE id = ?", (rule_id,)
    ).fetchone()
    return row["expected_day_of_month"] if row else None


def advance_recurring(
    conn: sqlite3.Connection, rule_id: str, today: date, seen_due: date | None = None
) -> Record | None:
    """Move the due date one period past its effective date; None if the rule is missing.

    Mark paid settles the merchant's bills, stores one period after the date the owner sees, and keeps it.
    When ``seen_due`` is given and no longer matches, for example because a payment was
    imported, nothing is written. The read and the writes share one transaction.
    """
    with transaction(conn):
        rule = next((bill for bill in effective_bills(conn, today) if bill["id"] == rule_id), None)
        if rule is None:
            return None
        current = date.fromisoformat(rule["next_expected_date"])
        if seen_due in (None, current):
            following = next_occurrence(current, rule["frequency"], rule["expected_day_of_month"])
            _settle_merchant(conn, rule_id, today)
            _update(conn, "recurring_rules", rule_id, {"next_expected_date": following}, RECURRING_WRITABLE)
            _keep_date(conn, rule_id, today)
    return get_recurring(conn, rule_id, today)


def delete_recurring(conn: sqlite3.Connection, rule_id: str) -> bool:
    return _delete(conn, "recurring_rules", rule_id)


# ---------------------------------------------------------------------- tax


def tax_section_totals(conn: sqlite3.Connection, start: date, end: date) -> list[Record]:
    """Per tax section: summed net user share and count, for POSTED, non-superseded (not reversed) rows.

    The net share is the user share minus live refunds of the row. Rows netting to zero or less are left out.
    """
    rows = conn.execute(_TAX_TOTALS_SQL, (start.isoformat(), end.isoformat())).fetchall()
    return [dict(r) for r in rows]


def tax_items(conn: sqlite3.Connection, start: date, end: date) -> list[Record]:
    """Itemised rows behind ``tax_section_totals``: the same filters, ordered by section, date, then id."""
    rows = conn.execute(_TAX_ITEMS_SQL, (start.isoformat(), end.isoformat())).fetchall()
    return [dict(r) for r in rows]
