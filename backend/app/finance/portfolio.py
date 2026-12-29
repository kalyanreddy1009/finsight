"""Portfolio figures: values, allocation, yearly return (XIRR) and matching a ledger balance to holdings.

Integer paise throughout. A yearly return is given only where the recorded cash flows explain the
holding. The ledger stays the only source of net worth: match_balance is the one place holdings reach it.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from itertools import accumulate
from typing import Any

from app.database import seed
from app.database.session import transaction
from app.finance import holdings
from app.finance.holdings import WealthError, round_half_up
from app.finance.insights import clean_name
from app.finance.ledger_service import MAX_AMOUNT_MINOR, LedgerService, LineSpec
from app.finance.xirr_engine import compute_portfolio_xirr

Record = dict[str, Any]

MIN_RETURN_DAYS = 90
MATCH_MEMO = "Investment value update"
_SOLVE_CACHE_SIZE = 1024
_BASIS_POINTS = 10_000
_UNIT_SIGNS = {"BUY": 1, "DIVIDEND_REINVEST": 1, "SELL": -1, "DIVIDEND_PAYOUT": 0}
# Reinvested dividends never leave the investment, so they are not in the XIRR flows.
_CASH_SIGNS = {"BUY": -1, "SELL": 1, "DIVIDEND_PAYOUT": 1, "DIVIDEND_REINVEST": 0}

_HOLDINGS_SQL = (
    "SELECT h.*, a.name AS account_name, a.is_active AS account_is_active, "
    "a.current_balance_minor AS ledger_balance_minor "
    "FROM investment_holdings h JOIN accounts a ON a.id = h.account_id "
    "ORDER BY a.name, a.id, h.instrument_name, h.id"
)
# Accounts whose holdings were all deleted after their value reached the ledger, so it can be cleared.
_EMPTIED_SQL = (
    "SELECT a.id AS account_id, a.name, a.current_balance_minor FROM accounts a "
    "WHERE a.account_subtype IN ('INVESTMENT_DEMAT', 'INVESTMENT_MF', 'FIXED_DEPOSIT', 'PF_EPF_PPF') "
    "AND a.is_active = 1 AND a.current_balance_minor != 0 "
    "AND NOT EXISTS (SELECT 1 FROM investment_holdings h WHERE h.account_id = a.id) "
    "AND EXISTS (SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
    "WHERE l.account_id = a.id AND l.memo = ? AND e.status = 'POSTED') ORDER BY a.name, a.id"
)
_FLOWS_SQL = "SELECT holding_id, flow_date, kind, amount_minor, units_micro FROM holding_cashflows"


@dataclass(frozen=True)
class _Flow:
    day: date
    kind: str
    amount_minor: int
    units_micro: int


def _flows_by_holding(rows: list[sqlite3.Row]) -> dict[str, list[_Flow]]:
    grouped: dict[str, list[_Flow]] = {}
    for row in rows:
        flow = _Flow(
            date.fromisoformat(row["flow_date"]), row["kind"], row["amount_minor"], row["units_micro"]
        )
        grouped.setdefault(row["holding_id"], []).append(flow)
    return grouped


def _is_closed(row: sqlite3.Row) -> bool:
    return row["units_micro"] == 0 and row["current_value_minor"] == 0


def _total(flows: list[_Flow], kind: str) -> int:
    return sum(flow.amount_minor for flow in flows if flow.kind == kind)


def _units_add_up(flows: list[_Flow], held_micro: int) -> bool:
    """The units never go below zero from one day to the next and end at what is held."""
    by_day: dict[date, int] = {}
    for flow in flows:
        by_day[flow.day] = by_day.get(flow.day, 0) + _UNIT_SIGNS[flow.kind] * flow.units_micro
    running = list(accumulate(by_day[day] for day in sorted(by_day)))
    return min(running) >= 0 and running[-1] == held_micro


def _is_covered(row: sqlite3.Row, flows: list[_Flow]) -> bool:
    """True when the flows account for what is held now."""
    if row["asset_class"] in holdings.UNITLESS_CLASSES:
        kinds = {flow.kind for flow in flows}
        if "BUY" not in kinds:
            return False
        # An emptied deposit needs the money that came back; an open one, the money still in it.
        if _is_closed(row):
            returned = _total(flows, "SELL") + _total(flows, "DIVIDEND_PAYOUT")
            return "SELL" in kinds and returned >= _total(flows, "BUY")
        return _total(flows, "BUY") - _total(flows, "SELL") == row["cost_basis_minor"]
    return any(flow.units_micro for flow in flows) and _units_add_up(flows, row["units_micro"])


def _end_date(row: sqlite3.Row, flows: list[_Flow]) -> date:
    """The day the return is measured to: the valuation date, or the last flow of a sold holding."""
    if _is_closed(row):
        return max(flow.day for flow in flows)
    return date.fromisoformat(row["valuation_date"])


def _history_gap(row: sqlite3.Row, flows: list[_Flow]) -> str | None:
    if not flows:
        return "NO_HISTORY"
    if not _is_covered(row, flows):
        return "HISTORY_INCOMPLETE"
    # A flow after the valuation date is not in the stated value.
    if max(flow.day for flow in flows) > _end_date(row, flows):
        return "HISTORY_INCOMPLETE"
    return None


def _cash(row: sqlite3.Row, flows: list[_Flow]) -> list[tuple[date, int]]:
    cash = [(flow.day, _CASH_SIGNS[flow.kind] * flow.amount_minor) for flow in flows]
    cash = [(day, amount) for day, amount in cash if amount != 0]
    return [*cash, (_end_date(row, flows), row["current_value_minor"])]


@lru_cache(maxsize=_SOLVE_CACHE_SIZE)
def _solve_cash(cash: tuple[tuple[date, int], ...]) -> int | None:
    """The engine's rate, remembered so an unchanged portfolio is not solved on every request."""
    return compute_portfolio_xirr(list(cash))


def _solve(cash: list[tuple[date, int]], first: date, end: date) -> tuple[int | None, str | None]:
    if end - first < timedelta(days=MIN_RETURN_DAYS):
        return None, "TOO_RECENT"
    rate = _solve_cash(tuple(cash))
    return rate, None if rate is not None else "NOT_COMPUTABLE"


def _holding_return(row: sqlite3.Row, flows: list[_Flow]) -> tuple[int | None, str | None]:
    gap = _history_gap(row, flows)
    if gap is not None:
        return None, gap
    return _solve(_cash(row, flows), min(flow.day for flow in flows), _end_date(row, flows))


def _gain_bps(gain: int, cost: int) -> int | None:
    return round_half_up(gain * _BASIS_POINTS, cost) if cost else None


def _gain(row: sqlite3.Row, flows: list[_Flow]) -> tuple[int | None, int | None]:
    """(gain_minor, gain_bps): against cost while held; realised from the flows once sold."""
    if not _is_closed(row):
        if not row["cost_basis_minor"]:  # zero means the cost is not known
            return None, None
        gain = row["current_value_minor"] - row["cost_basis_minor"]
        return gain, _gain_bps(gain, row["cost_basis_minor"])
    if _history_gap(row, flows) is not None:
        return None, None
    bought = _total(flows, "BUY")
    gain = _total(flows, "SELL") + _total(flows, "DIVIDEND_PAYOUT") - bought
    return gain, _gain_bps(gain, bought)


def _view(row: sqlite3.Row, flows: list[_Flow]) -> Record:
    internal = row["isin"].startswith(holdings.INTERNAL_ISIN_PREFIX)
    gain, gain_bps = _gain(row, flows)
    rate, reason = _holding_return(row, flows)
    return {
        "id": row["id"],
        "account_id": row["account_id"],
        "instrument_name": row["instrument_name"],
        "isin": None if internal else row["isin"],
        "folio_number": None if row["folio_number"] == holdings.NO_FOLIO else row["folio_number"],
        "asset_class": row["asset_class"],
        "units_micro": row["units_micro"],
        "nav_micro": row["current_nav_micro"],
        "cost_basis_minor": row["cost_basis_minor"],
        "value_minor": row["current_value_minor"],
        "gain_minor": gain,
        "gain_bps": gain_bps,
        "is_closed": _is_closed(row),
        "xirr_bps": rate,
        "xirr_reason": reason,
        "valuation_date": row["valuation_date"],
        "valuation_source": row["valuation_source"],
        "version": row["version"],
    }


def holding_view(conn: sqlite3.Connection, holding_id: str) -> Record:
    row = holdings.get_holding_row(conn, holding_id)
    rows = conn.execute(f"{_FLOWS_SQL} WHERE holding_id = ?", (holding_id,)).fetchall()
    return _view(row, _flows_by_holding(rows).get(holding_id, []))


def _portfolio_return(rows: list[sqlite3.Row], flows: dict[str, list[_Flow]]) -> Record:
    covered = [row for row in rows if _history_gap(row, flows.get(row["id"], [])) is None]
    rate, reason = None, "HISTORY_INCOMPLETE" if any(row["id"] in flows for row in rows) else "NO_HISTORY"
    if covered:
        cash = [item for row in covered for item in _cash(row, flows[row["id"]])]
        first = min(flow.day for row in covered for flow in flows[row["id"]])
        rate, reason = _solve(cash, first, max(day for day, _ in cash))
    value = sum(row["current_value_minor"] for row in covered) if rate is not None else 0
    return {"xirr_bps": rate, "xirr_reason": reason, "xirr_covered_value_minor": value}


def _allocation(rows: list[sqlite3.Row]) -> list[Record]:
    """Value per asset class with shares that add up to exactly 10000 (largest remainder)."""
    values: dict[str, int] = {}
    for row in rows:
        if row["current_value_minor"]:
            name = row["asset_class"]
            values[name] = values.get(name, 0) + row["current_value_minor"]
    total = sum(values.values())
    ordered = sorted(values.items(), key=lambda item: (-item[1], item[0]))
    shares = {name: value * _BASIS_POINTS // total for name, value in ordered}
    by_remainder = sorted(ordered, key=lambda item: -(item[1] * _BASIS_POINTS % total))
    for name, _ in by_remainder[: _BASIS_POINTS - sum(shares.values()) if total else 0]:
        shares[name] += 1
    return [{"asset_class": name, "value_minor": value, "share_bps": shares[name]} for name, value in ordered]


def _account_totals(rows: list[sqlite3.Row]) -> list[Record]:
    totals: dict[str, Record] = {}
    for row in rows:
        if not row["account_is_active"]:
            continue
        entry = totals.setdefault(
            row["account_id"],
            {
                "account_id": row["account_id"],
                "name": clean_name(row["account_name"]),
                "holdings_value_minor": 0,
                "ledger_balance_minor": row["ledger_balance_minor"],
            },
        )
        entry["holdings_value_minor"] += row["current_value_minor"]
    return list(totals.values())


def _emptied_accounts(rows: list[sqlite3.Row]) -> list[Record]:
    return [
        {
            "account_id": row["account_id"],
            "name": clean_name(row["name"]),
            "holdings_value_minor": 0,
            "ledger_balance_minor": row["current_balance_minor"],
        }
        for row in rows
    ]


def _held_gain(held: list[sqlite3.Row]) -> Record:
    """Gain over the holdings whose cost is known; a cost of zero means it is not."""
    costed = [row for row in held if row["cost_basis_minor"] > 0]
    value = sum(row["current_value_minor"] for row in costed)
    cost = sum(row["cost_basis_minor"] for row in costed)
    gain = value - cost if costed else None
    return {
        "total_cost_minor": cost,
        "gain_minor": gain,
        "gain_bps": None if gain is None else _gain_bps(gain, cost),
        "gain_covered_value_minor": value,
    }


def portfolio_summary(conn: sqlite3.Connection) -> Record:
    """Totals over every holding, in three queries. Money still marked in a closed account is left out."""
    with transaction(conn):  # every read sees the same data
        all_rows = conn.execute(_HOLDINGS_SQL).fetchall()
        flows = _flows_by_holding(conn.execute(_FLOWS_SQL).fetchall())
        emptied = conn.execute(_EMPTIED_SQL, (MATCH_MEMO,)).fetchall()
    rows = [row for row in all_rows if row["account_is_active"] or _is_closed(row)]
    held = [row for row in rows if not _is_closed(row)]
    return {
        "total_value_minor": sum(row["current_value_minor"] for row in held),
        **_held_gain(held),
        **_portfolio_return(rows, flows),
        "as_of": min((row["valuation_date"] for row in held), default=None),
        "allocation": _allocation(rows),
        "accounts": [*_account_totals(rows), *_emptied_accounts(emptied)],
        "holdings": [_view(row, flows.get(row["id"], [])) for row in rows],
    }


def _was_matched(conn: sqlite3.Connection, account_id: str) -> bool:
    """True when match_balance has posted to this account before; only it writes this memo."""
    found = conn.execute(
        "SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
        "WHERE l.account_id = ? AND l.memo = ? AND e.status = 'POSTED' LIMIT 1",
        (account_id, MATCH_MEMO),
    ).fetchone()
    return found is not None


def _holdings_total(conn: sqlite3.Connection, account_id: str, expected_value_minor: int) -> int:
    rows = conn.execute(
        "SELECT current_value_minor FROM investment_holdings WHERE account_id = ?", (account_id,)
    ).fetchall()
    # With every holding deleted, a value posted earlier can still be cleared.
    if not rows and not (expected_value_minor == 0 and _was_matched(conn, account_id)):
        raise WealthError(409, "NO_HOLDINGS", "This account has no holdings to match.")
    total = sum(row["current_value_minor"] for row in rows)
    if total != expected_value_minor:
        raise WealthError(409, "HOLDINGS_CHANGED", "The holdings have changed. Check the figures again.")
    return total


def _post_value_update(
    conn: sqlite3.Connection, account_id: str, difference: int, today: date, idempotency_key: str
) -> str:
    """A balanced STANDARD entry against opening equity, with no transaction row: not income or spending."""
    lines = (
        LineSpec(account_id, difference, MATCH_MEMO),
        LineSpec(seed.OPENING_EQUITY_ACCOUNT_ID, -difference, MATCH_MEMO),
    )
    # The ledger's own posting step for entries without a transaction row; it adjusts no transaction.
    LedgerService(conn)._post_adjustment(today, idempotency_key, None, lines)
    return conn.execute(
        "SELECT id FROM journal_entries WHERE idempotency_key = ?", (idempotency_key,)
    ).fetchone()["id"]


def match_balance(
    conn: sqlite3.Connection,
    account_id: str,
    expected_value_minor: int,
    today: date,
    idempotency_key: str,
) -> Record:
    """Bring the account's ledger balance to the total value of its holdings, dated today."""
    with transaction(conn):
        account = holdings.require_open_account(conn, account_id)
        total = _holdings_total(conn, account_id, expected_value_minor)
        difference = total - account["current_balance_minor"]
        if abs(difference) > MAX_AMOUNT_MINOR:
            raise holdings.invalid("The difference is too large to post.")
        entry_id = None
        if difference:
            entry_id = _post_value_update(conn, account_id, difference, today, idempotency_key)
    return {
        "account_id": account_id,
        "holdings_value_minor": total,
        "ledger_balance_minor": total,
        "posted_minor": difference,
        "journal_entry_id": entry_id,
    }
