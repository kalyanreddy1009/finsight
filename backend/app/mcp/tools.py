"""Read-only query functions behind the MCP tools.

Each function takes an open connection and plain arguments, and returns a JSON-ready dict. Figures
come from the finance functions the API endpoints call. The only SQL written here is for spending
by date range and by merchant, which no endpoint offers; it uses the ledger definition of spend
(posted EXPENSE journal lines, the user's share), the same one the budgets and insights use.
Money is integer paise. Every argument is validated here, and a bad one raises ToolInputError.
"""

import calendar
import re
import sqlite3
from datetime import date
from typing import Any

from app.api.v1.tax import SECTION_LIMITS_MINOR
from app.finance import ai_privacy, insights, queries
from app.finance import plan_queries as plan

Record = dict[str, Any]

CURRENCY = "INR"
BASIS_POINTS = 10_000
TX_DEFAULT_LIMIT = 50
TX_MAX_LIMIT = 200
MERCHANT_DEFAULT_LIMIT = 20
MERCHANT_MAX_LIMIT = 100
MAX_OFFSET = 1_000_000
ID_MAX_CHARS = 64
TEXT_MAX_CHARS = 100
DESCRIPTION_MAX_CHARS = 120
FALLBACK_DESCRIPTION = "Transaction"
FINANCIAL_YEAR_MIN = 2000
FINANCIAL_YEAR_MAX = 2100
LIVE_KEYS = ("safe_to_spend", "net_worth_minor", "upcoming_bills", "pending_review_count")
_MONTH_RE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_FINANCIAL_YEAR_RE = re.compile(r"(\d{4})-(\d{2})")
_ESCAPE = "\\"


class ToolInputError(ValueError):
    """A tool argument is invalid. The message is short and safe to show the model."""


# --------------------------------------------------------------- validation


def _parse_date(value: Any, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise ToolInputError(f"{field} must be a date as YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolInputError(f"{field} must be a date as YYYY-MM-DD.") from None


def _parse_month(value: Any) -> date:
    """First day of a YYYY-MM month."""
    match = _MONTH_RE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ToolInputError("month must be YYYY-MM, for example 2026-11.")
    return date(int(match.group(1)), int(match.group(2)), 1)


def _parse_financial_year(value: Any) -> int:
    """Start year of a financial year written as 2026-27 (April 2026 to March 2027)."""
    match = _FINANCIAL_YEAR_RE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ToolInputError("financial_year must look like 2026-27.")
    year = int(match.group(1))
    if (year + 1) % 100 != int(match.group(2)) or not FINANCIAL_YEAR_MIN <= year <= FINANCIAL_YEAR_MAX:
        raise ToolInputError("financial_year must look like 2026-27.")
    return year


def _bounded_int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ToolInputError(f"{field} must be an integer from {low} to {high}.")
    return value


def _text(value: Any, field: str, max_chars: int = TEXT_MAX_CHARS) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{field} must not be blank.")
    stripped = value.strip()
    if len(stripped) > max_chars:
        raise ToolInputError(f"{field} must be at most {max_chars} characters.")
    return stripped


def _date_range(start: Any, end: Any) -> tuple[date, date]:
    first = _parse_date(start, "start_date")
    last = _parse_date(end, "end_date")
    if first > last:
        raise ToolInputError("start_date must not be after end_date.")
    return first, last


def _contains_pattern(text: str) -> str:
    """LIKE pattern for a substring, with % and _ in the user's text matched literally."""
    escaped = text.replace(_ESCAPE, _ESCAPE * 2).replace("%", _ESCAPE + "%").replace("_", _ESCAPE + "_")
    return f"%{escaped}%"


def _clean(text: str | None, limit: int = insights.NAME_MAX_CHARS) -> str:
    return insights.clean_name(text, limit)


def _month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


# ------------------------------------------------------------ monthly summary


def monthly_summary(conn: sqlite3.Connection, month: str | None, today: date) -> Record:
    """Home figures for one month. Live balances are reported only for the current month."""
    first = _parse_month(month) if month is not None else today.replace(day=1)
    is_current = first == today.replace(day=1)
    as_of = today if is_current else _month_end(first)
    payload: Record = {"currency": CURRENCY, "is_current_month": is_current}
    payload.update(insights.spending_summary(conn, as_of, hide_private=True))
    private = ai_privacy.private_category_ids(conn)
    if is_current:
        dashboard = queries.dashboard_summary(conn, today)
        payload.update({key: dashboard[key] for key in LIVE_KEYS})
        payload["upcoming_bills"] = ai_privacy.without_private_bills(conn, payload["upcoming_bills"], private)
    else:
        payload.update(dict.fromkeys(LIVE_KEYS))
    return ai_privacy.with_note(payload, private)


# ----------------------------------------------------------- transactions

_TX_SELECT = (
    "SELECT t.id, t.transaction_date, t.clean_description, t.description, m.canonical_name AS merchant, "
    "c.name AS category, a.name AS account, t.transaction_type, t.direction, t.amount_minor, "
    "t.user_share_minor, t.review_status "
    "FROM transactions t JOIN accounts a ON a.id = t.account_id "
    "LEFT JOIN categories c ON c.id = t.category_id LEFT JOIN merchants m ON m.id = t.merchant_id"
)


def _transaction_item(row: sqlite3.Row) -> Record:
    merchant = _clean(row["merchant"]) or None
    description = _clean(row["clean_description"], DESCRIPTION_MAX_CHARS) or merchant or FALLBACK_DESCRIPTION
    return {
        "id": row["id"],
        "date": row["transaction_date"],
        "description": description,
        "merchant": merchant,
        "category": _clean(row["category"]) or None,
        "account": _clean(row["account"]),
        "type": row["transaction_type"],
        "direction": row["direction"],
        "amount_minor": row["amount_minor"],
        "user_share_minor": row["user_share_minor"],
        "review_status": row["review_status"],
    }


def list_transactions(
    conn: sqlite3.Connection,
    *,
    start_date: Any = None,
    end_date: Any = None,
    account_id: Any = None,
    category_id: Any = None,
    merchant: Any = None,
    text: Any = None,
    limit: Any = TX_DEFAULT_LIMIT,
    offset: Any = 0,
) -> Record:
    """Transactions newest first, filtered and paged. Same ordering and rows as GET /transactions."""
    limit = _bounded_int(limit, "limit", 1, TX_MAX_LIMIT)
    offset = _bounded_int(offset, "offset", 0, MAX_OFFSET)
    clauses: list[str] = []
    params: list[Any] = []
    if start_date is not None or end_date is not None:
        if start_date is None or end_date is None:
            raise ToolInputError("Give both start_date and end_date, or neither.")
        first, last = _date_range(start_date, end_date)
        clauses += ["t.transaction_date >= ?", "t.transaction_date <= ?"]
        params += [first.isoformat(), last.isoformat()]
    if account_id is not None:
        clauses.append("t.account_id = ?")
        params.append(_text(account_id, "account_id", ID_MAX_CHARS))
    if category_id is not None:
        clauses.append("t.category_id = ?")
        params.append(_text(category_id, "category_id", ID_MAX_CHARS))
    if merchant is not None:
        clauses.append(f"m.canonical_name LIKE ? ESCAPE '{_ESCAPE}'")
        params.append(_contains_pattern(_text(merchant, "merchant")))
    if text is not None:
        pattern = _contains_pattern(_text(text, "text"))
        clauses.append(
            f"(t.clean_description LIKE ? ESCAPE '{_ESCAPE}' OR t.description LIKE ? ESCAPE '{_ESCAPE}')"
        )
        params += [pattern, pattern]
    private = ai_privacy.private_category_ids(conn)
    if private:
        clauses.append(f"t.id NOT IN ({ai_privacy.PRIVATE_TX_IDS_SQL})")
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    total = conn.execute(
        f"SELECT COUNT(*) FROM transactions t LEFT JOIN merchants m ON m.id = t.merchant_id{where}",
        params,
    ).fetchone()[0]
    rows = conn.execute(
        f"{_TX_SELECT}{where} ORDER BY t.transaction_date DESC, t.id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    payload = {
        "currency": CURRENCY,
        "items": [_transaction_item(r) for r in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }
    return ai_privacy.with_note(payload, private)


# -------------------------------------------------------- spending by period

_CATEGORY_TOTALS_SQL = (
    "SELECT c.id AS category_id, c.name, COALESCE(SUM(l.signed_amount_minor), 0) AS spent_minor "
    "FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
    "JOIN accounts a ON a.id = l.account_id JOIN categories c ON c.ledger_account_id = l.account_id "
    "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' AND e.entry_date BETWEEN ? AND ? "
    "GROUP BY c.id, c.name"
)
_EXPENSE_TOTAL_SQL = (
    "SELECT COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
    "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
    "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' AND e.entry_date BETWEEN ? AND ?"
)
# Each expense line is owned by the merchant of its transaction. A reversal belongs to the merchant of
# the entry it reverses; when that entry is itself a refund, to the merchant of the expense it refunds.
# A refund belongs to the merchant of the expense it refunds, never to the refund row's own merchant.
# An adjustment (a category or split edit, which has no transaction row of its own) belongs to the
# merchant of the transaction it adjusts. Lines sum to the same totals as spending_by_category.
_MERCHANT_TOTALS_SQL = (
    "WITH owned AS ("
    "SELECT COALESCE(CASE WHEN via_reversal.linked_transaction_id IS NOT NULL "
    "THEN via_reversed_refund.merchant_id ELSE via_reversal.merchant_id END, via_adjustment.merchant_id, "
    "CASE WHEN own.linked_transaction_id IS NOT NULL THEN via_refund.merchant_id "
    "ELSE own.merchant_id END) AS merchant_id, "
    # The transaction that decides the merchant above, so that a private one takes its line with it.
    "COALESCE(CASE WHEN via_reversal.linked_transaction_id IS NOT NULL "
    "THEN via_reversed_refund.id ELSE via_reversal.id END, via_adjustment.id, "
    "CASE WHEN own.linked_transaction_id IS NOT NULL THEN via_refund.id ELSE own.id END) AS owner_id, "
    "l.account_id, l.signed_amount_minor AS amount_minor "
    "FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
    "JOIN accounts a ON a.id = l.account_id "
    "LEFT JOIN transactions own ON own.journal_entry_id = e.id "
    "LEFT JOIN transactions via_refund ON via_refund.id = own.linked_transaction_id "
    "LEFT JOIN transactions via_reversal ON via_reversal.journal_entry_id = e.reverses_journal_entry_id "
    "LEFT JOIN transactions via_reversed_refund "
    "ON via_reversed_refund.id = via_reversal.linked_transaction_id "
    "LEFT JOIN transactions via_adjustment ON via_adjustment.id = e.adjusts_transaction_id "
    "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' AND e.entry_date BETWEEN ? AND ?), "
    "marked AS (SELECT merchant_id, amount_minor, "
    f"COALESCE(account_id IN ({ai_privacy.PRIVATE_LEDGER_IDS_SQL}) "
    f"OR owner_id IN ({ai_privacy.PRIVATE_TX_IDS_SQL}), 0) AS hidden FROM owned), "
    "shown AS (SELECT CASE WHEN hidden THEN NULL ELSE merchant_id END AS merchant_id, hidden, "
    "amount_minor FROM marked) "
    "SELECT shown.merchant_id, m.canonical_name AS merchant, shown.hidden, "
    "SUM(shown.amount_minor) AS spent_minor "
    "FROM shown LEFT JOIN merchants m ON m.id = shown.merchant_id "
    "GROUP BY shown.hidden, shown.merchant_id, m.canonical_name HAVING SUM(shown.amount_minor) > 0 "
    "ORDER BY spent_minor DESC, merchant, shown.merchant_id LIMIT ?"
)


def _share_bp(spent: int, total: int) -> int:
    return spent * BASIS_POINTS // total if total > 0 else 0


def spending_by_category(conn: sqlite3.Connection, start_date: Any, end_date: Any) -> Record:
    """Spend per category over an inclusive date range, largest first. Same rule as the insights page."""
    first, last = _date_range(start_date, end_date)
    bounds = (first.isoformat(), last.isoformat())
    total = int(conn.execute(_EXPENSE_TOTAL_SQL, bounds).fetchone()[0])
    rows = [r for r in conn.execute(_CATEGORY_TOTALS_SQL, bounds).fetchall() if r["spent_minor"] > 0]
    categories = [
        {
            "category_id": r["category_id"],
            "name": _clean(r["name"]),
            "spent_minor": int(r["spent_minor"]),
            "share_bp": _share_bp(int(r["spent_minor"]), total),
        }
        for r in rows
    ]
    categories.sort(key=lambda c: (-c["spent_minor"], c["name"], c["category_id"]))
    private = ai_privacy.private_category_ids(conn)
    payload = {
        "currency": CURRENCY,
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "total_expense_minor": total,
        "categories": ai_privacy.merge_private_categories(categories, private, total),
    }
    return ai_privacy.with_note(payload, private)


def spending_by_merchant(
    conn: sqlite3.Connection, start_date: Any, end_date: Any, limit: Any = MERCHANT_DEFAULT_LIMIT
) -> Record:
    """Spend per merchant over an inclusive date range, largest first, refunds netted.

    ``items`` holds at most ``limit`` merchants with positive spend. ``truncated`` is true when more
    merchants had spend than were returned. ``total_expense_minor`` is the whole period's expense, so
    items may not sum to it: merchants beyond the limit, and merchants with net zero or less spend,
    are left out of items. Expenses with no merchant appear as merchant null.
    """
    bounded = _bounded_int(limit, "limit", 1, MERCHANT_MAX_LIMIT)
    first, last = _date_range(start_date, end_date)
    bounds = (first.isoformat(), last.isoformat())
    total = int(conn.execute(_EXPENSE_TOTAL_SQL, bounds).fetchone()[0])
    rows = conn.execute(_MERCHANT_TOTALS_SQL, (*bounds, bounded + 1)).fetchall()
    items = [
        {
            "merchant_id": r["merchant_id"],
            "merchant": ai_privacy.PRIVATE_NAME if r["hidden"] else _clean(r["merchant"]) or None,
            "spent_minor": int(r["spent_minor"]),
        }
        for r in rows[:bounded]
    ]
    payload = {
        "currency": CURRENCY,
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "limit": bounded,
        "total_expense_minor": total,
        "truncated": len(rows) > bounded,
        "items": items,
    }
    return ai_privacy.with_note(payload, ai_privacy.private_category_ids(conn))


# ------------------------------------------------------- accounts and plans


def accounts_and_balances(conn: sqlite3.Connection) -> Record:
    return {"currency": CURRENCY, "items": queries.list_accounts(conn)}


def bills(conn: sqlite3.Connection, today: date) -> Record:
    private = ai_privacy.private_category_ids(conn)
    items = ai_privacy.without_private_bills(conn, plan.list_recurring(conn, today), private)
    return ai_privacy.with_note({"currency": CURRENCY, "items": items}, private)


def budgets(conn: sqlite3.Connection, month: str | None, today: date) -> Record:
    key = (_parse_month(month) if month is not None else today.replace(day=1)).strftime("%Y-%m")
    private = ai_privacy.private_category_ids(conn)
    budget = plan.get_budget(conn, key)
    if budget is not None:
        budget = {**budget, "categories": ai_privacy.without_private(budget["categories"], private)}
    return ai_privacy.with_note({"currency": CURRENCY, "month": key, "budget": budget}, private)


def goals(conn: sqlite3.Connection) -> Record:
    return {"currency": CURRENCY, "items": plan.list_goals(conn)}


def tax_summary(conn: sqlite3.Connection, financial_year: Any, today: date) -> Record:
    """Tax-tagged spending by section for one financial year, as GET /tax/summary computes it."""
    year = _parse_financial_year(financial_year) if financial_year is not None else plan.financial_year(today)
    start, end = plan.financial_year_bounds(year)
    sections = [
        {
            "tax_section": row["tax_section"],
            "total_minor": row["total_minor"],
            "transaction_count": row["transaction_count"],
            "limit_minor": SECTION_LIMITS_MINOR.get(row["tax_section"]),
        }
        for row in plan.tax_section_totals(conn, start, end)
    ]
    return {
        "currency": CURRENCY,
        "financial_year": f"{year}-{(year + 1) % 100:02d}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "sections": sections,
        "total_minor": sum(section["total_minor"] for section in sections),
    }


# ----------------------------------------------------------------- merchants

_MERCHANT_SEARCH_SQL = (
    f"SELECT id, canonical_name FROM merchants WHERE canonical_name LIKE ? ESCAPE '{_ESCAPE}' "
    "ORDER BY canonical_name, id LIMIT ?"
)


def search_merchants(conn: sqlite3.Connection, query: Any, limit: Any = MERCHANT_DEFAULT_LIMIT) -> Record:
    """Merchants whose name contains the query, case-insensitively. Returns only id and name."""
    text = _text(query, "query")
    bounded = _bounded_int(limit, "limit", 1, MERCHANT_MAX_LIMIT)
    private = ai_privacy.private_category_ids(conn)
    hidden = ai_privacy.hidden_merchants(conn) if private else {}
    # Hidden ones are dropped before the limit, so they do not shorten the result.
    rows = conn.execute(_MERCHANT_SEARCH_SQL, (_contains_pattern(text), bounded + len(hidden))).fetchall()
    items = [
        {"merchant_id": r["id"], "name": _clean(r["canonical_name"])} for r in rows if r["id"] not in hidden
    ]
    return ai_privacy.with_note({"items": items[:bounded], "limit": bounded}, private)
