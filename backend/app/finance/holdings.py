"""The write path for investment holdings and their cash flows, independent of HTTP.

The API and the statement importers write through these functions, so all validation lives here.
Money is integer paise; units and NAV are integer micro-units (x 1,000,000). Holdings never change
ledger balances. Folio numbers are private: they never go into a log or an error message.
"""

import json
import re
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from typing import Any

from app.database.session import transaction
from app.finance.ledger_service import MAX_AMOUNT_MINOR, IdempotencyConflictError

Record = dict[str, Any]

INVESTMENT_SUBTYPES = ("INVESTMENT_DEMAT", "INVESTMENT_MF", "FIXED_DEPOSIT", "PF_EPF_PPF")
ASSET_CLASSES = ("EQUITY_MF", "DEBT_MF", "HYBRID_MF", "STOCK", "ETF", "GOLD_SGB", "FD", "EPF_PPF")
UNITLESS_CLASSES = ("FD", "EPF_PPF")
FLOW_KINDS = ("BUY", "SELL", "DIVIDEND_PAYOUT", "DIVIDEND_REINVEST")
SOURCES = ("MANUAL", "CAS_PDF")
MAX_UNITS_MICRO = 10**17
MAX_NAV_MICRO = 10**15
MAX_NAME_LENGTH = 200
MAX_FOLIO_LENGTH = 64
NO_FOLIO = "DEFAULT"
INTERNAL_ISIN_PREFIX = "MANUAL:"
# units_micro x nav_micro is rupees x 10^12; one paisa is 10^10 of that.
_VALUE_DIVISOR = 10**10
_NAV_MICRO_PER_PAISA = 10**4
_ISIN_RE = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")


class WealthError(Exception):
    """A refused investment operation; the message is safe to show to the owner."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def invalid(message: str, code: str = "VALIDATION_ERROR") -> WealthError:
    return WealthError(422, code, message)


def missing(what: str) -> WealthError:
    return WealthError(404, "NOT_FOUND", f"{what} not found.")


@dataclass(frozen=True)
class HoldingDraft:
    """A holding as the owner or an importer states it. Unit holdings give units and NAV; FD, EPF and PPF
    give current_value_minor instead."""

    account_id: str
    instrument_name: str
    asset_class: str
    cost_basis_minor: int
    valuation_date: date
    isin: str | None = None
    folio_number: str | None = None
    units_micro: int | None = None
    nav_micro: int | None = None
    current_value_minor: int | None = None
    valuation_source: str = "MANUAL"


@dataclass(frozen=True)
class CashflowDraft:
    flow_date: date
    kind: str
    amount_minor: int
    units_micro: int = 0
    source: str = "MANUAL"
    fingerprint: str | None = None


def round_half_up(numerator: int, denominator: int) -> int:
    """numerator / denominator to the nearest whole number; ties go away from zero."""
    rounded = (2 * abs(numerator) + denominator) // (2 * denominator)
    return -rounded if numerator < 0 else rounded


def isin_is_valid(isin: str) -> bool:
    """Format and ISO 6166 check digit: letters become 10-35, then the Luhn sum must end in zero."""
    if not _ISIN_RE.fullmatch(isin):
        return False
    digits = "".join(str(int(char, 36)) for char in isin)
    total = 0
    for position, char in enumerate(reversed(digits)):
        doubled = int(char) * (2 if position % 2 else 1)
        total += doubled // 10 + doubled % 10
    return total % 10 == 0


def _check_int(value: object, name: str, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise invalid(f"{name} must be a whole number from {low} to {high}.")


def _check_past_date(value: object, name: str, today: date) -> None:
    if not isinstance(value, date) or isinstance(value, datetime) or value > today:
        raise invalid(f"{name} must be a date that is not in the future.")


def _check_text(value: object, name: str, limit: int) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise invalid(f"{name} must be 1 to {limit} characters.")


def _check_figures(draft: HoldingDraft) -> None:
    if draft.asset_class in UNITLESS_CLASSES:
        if (draft.isin, draft.units_micro, draft.nav_micro) != (None, None, None):
            raise invalid("Deposits and provident funds take a current value, not ISIN, units or NAV.")
        _check_int(draft.current_value_minor, "current_value_minor", 0, MAX_AMOUNT_MINOR)
        return
    if draft.current_value_minor is not None:
        raise invalid("current_value_minor is worked out from units and NAV for this holding.")
    _check_int(draft.units_micro, "units_micro", 0, MAX_UNITS_MICRO)
    _check_int(draft.nav_micro, "nav_micro", 0, MAX_NAV_MICRO)


def _validate_draft(draft: HoldingDraft, today: date) -> None:
    if draft.asset_class not in ASSET_CLASSES:
        raise invalid("Unknown asset_class.")
    if draft.valuation_source not in SOURCES:
        raise invalid("Unknown valuation_source.")
    _check_text(draft.instrument_name, "instrument_name", MAX_NAME_LENGTH)
    if draft.folio_number is not None:
        _check_text(draft.folio_number, "folio_number", MAX_FOLIO_LENGTH)
    _check_figures(draft)
    if draft.isin is not None and not isin_is_valid(draft.isin):
        raise invalid("The ISIN is not valid. Check it for typing mistakes.", "INVALID_ISIN")
    _check_int(draft.cost_basis_minor, "cost_basis_minor", 0, MAX_AMOUNT_MINOR)
    _check_past_date(draft.valuation_date, "valuation_date", today)


def require_open_account(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT id, account_class, account_subtype, is_active, current_balance_minor FROM accounts "
        "WHERE id = ?",
        (account_id,),
    ).fetchone()
    if row is None:
        raise missing("Account")
    if row["account_class"] != "ASSET" or row["account_subtype"] not in INVESTMENT_SUBTYPES:
        raise invalid("Holdings belong to investment accounts only.", "NOT_AN_INVESTMENT_ACCOUNT")
    if not row["is_active"]:
        raise WealthError(409, "ACCOUNT_CLOSED", "This account is closed.")
    return row


def _columns(draft: HoldingDraft, today: date, internal_isin: str | None = None) -> Record:
    """Validate the draft and turn it into the stored column values."""
    _validate_draft(draft, today)
    if draft.asset_class in UNITLESS_CLASSES:
        units, nav, value = 0, None, draft.current_value_minor
    else:
        units, nav = draft.units_micro, draft.nav_micro
        value = round_half_up(units * nav, _VALUE_DIVISOR)
    if value > MAX_AMOUNT_MINOR:
        raise invalid("The value of this holding is too large.")
    return {
        "account_id": draft.account_id,
        "isin": draft.isin or internal_isin or f"{INTERNAL_ISIN_PREFIX}{uuid.uuid4()}",
        "folio_number": draft.folio_number.strip() if draft.folio_number else NO_FOLIO,
        "instrument_name": draft.instrument_name.strip(),
        "asset_class": draft.asset_class,
        "units_micro": units,
        "cost_basis_minor": draft.cost_basis_minor,
        "current_nav_micro": nav,
        "current_nav_minor": 0 if nav is None else round_half_up(nav, _NAV_MICRO_PER_PAISA),
        "current_value_minor": value,
        "valuation_date": draft.valuation_date.isoformat(),
        "valuation_source": draft.valuation_source,
    }


def _check_unique(conn: sqlite3.Connection, values: Record, holding_id: str) -> None:
    clash = conn.execute(
        "SELECT 1 FROM investment_holdings WHERE account_id = ? AND isin = ? AND folio_number = ? "
        "AND id != ?",
        (values["account_id"], values["isin"], values["folio_number"], holding_id),
    ).fetchone()
    if clash is not None:
        raise WealthError(
            409, "DUPLICATE_HOLDING", "This account already has this ISIN under the same folio."
        )


def create_holding(conn: sqlite3.Connection, draft: HoldingDraft, today: date) -> str:
    holding_id = str(uuid.uuid4())
    with transaction(conn):
        require_open_account(conn, draft.account_id)
        values = {"id": holding_id, **_columns(draft, today)}
        _check_unique(conn, values, holding_id)
        names = ", ".join(values)  # fixed column names from _columns
        marks = ", ".join("?" * len(values))
        conn.execute(
            f"INSERT INTO investment_holdings ({names}) VALUES ({marks})",  # noqa: S608
            tuple(values.values()),
        )
    return holding_id


def get_holding_row(conn: sqlite3.Connection, holding_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM investment_holdings WHERE id = ?", (holding_id,)).fetchone()
    if row is None:
        raise missing("Holding")
    return row


def _require_version(row: sqlite3.Row, expected_version: int) -> None:
    if row["version"] != expected_version:
        raise WealthError(409, "VERSION_CONFLICT", "The holding was changed by someone else.")


def _draft_of(row: sqlite3.Row) -> HoldingDraft:
    unitless = row["asset_class"] in UNITLESS_CLASSES
    internal = row["isin"].startswith(INTERNAL_ISIN_PREFIX)
    return HoldingDraft(
        account_id=row["account_id"],
        instrument_name=row["instrument_name"],
        asset_class=row["asset_class"],
        cost_basis_minor=row["cost_basis_minor"],
        valuation_date=date.fromisoformat(row["valuation_date"]),
        isin=None if internal else row["isin"],
        folio_number=row["folio_number"],
        units_micro=None if unitless else row["units_micro"],
        nav_micro=None if unitless else row["current_nav_micro"],
        current_value_minor=row["current_value_minor"] if unitless else None,
        valuation_source=row["valuation_source"],
    )


_VALUATION_FIELDS = frozenset({"units_micro", "nav_micro", "current_value_minor"})


def _check_class_change(old: str, new: str) -> None:
    if new != old and (old in UNITLESS_CLASSES or new in UNITLESS_CLASSES):
        raise invalid("A deposit or provident fund cannot be changed into another kind, or the reverse.")


def update_holding(
    conn: sqlite3.Connection, holding_id: str, expected_version: int, changes: Record, today: date
) -> None:
    """Apply changes to HoldingDraft fields. New figures are dated today unless a date is given."""
    with transaction(conn):
        row = get_holding_row(conn, holding_id)
        _require_version(row, expected_version)
        require_open_account(conn, row["account_id"])
        if _VALUATION_FIELDS & changes.keys():
            changes = {"valuation_date": today, "valuation_source": "MANUAL", **changes}
        _check_class_change(row["asset_class"], changes.get("asset_class", row["asset_class"]))
        internal = row["isin"] if row["isin"].startswith(INTERNAL_ISIN_PREFIX) else None
        values = _columns(replace(_draft_of(row), **changes), today, internal)
        _check_unique(conn, values, holding_id)
        assignments = ", ".join(f"{name} = ?" for name in values)  # fixed column names
        conn.execute(
            f"UPDATE investment_holdings SET {assignments}, version = version + 1, "  # noqa: S608
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (*values.values(), holding_id),
        )


def delete_holding(conn: sqlite3.Connection, holding_id: str, expected_version: int) -> None:
    """Delete a holding and, by cascade, its cash flows. Allowed on a closed account."""
    with transaction(conn):
        _require_version(get_holding_row(conn, holding_id), expected_version)
        conn.execute("DELETE FROM investment_holdings WHERE id = ?", (holding_id,))


def _validate_cashflow(flow: CashflowDraft, asset_class: str, today: date) -> None:
    if flow.kind not in FLOW_KINDS or flow.source not in SOURCES:
        raise invalid("Unknown cash flow kind or source.")
    _check_past_date(flow.flow_date, "flow_date", today)
    _check_int(flow.amount_minor, "amount_minor", 1, MAX_AMOUNT_MINOR)
    _check_int(flow.units_micro, "units_micro", 0, MAX_UNITS_MICRO)
    if flow.source != "MANUAL" and not flow.fingerprint:
        raise invalid("An imported cash flow needs a fingerprint.")
    has_units = asset_class not in UNITLESS_CLASSES and flow.kind != "DIVIDEND_PAYOUT"
    if has_units != (flow.units_micro > 0):
        raise invalid(
            "units_micro must be above zero." if has_units else "units_micro must be zero for this flow."
        )


def _bump_version(conn: sqlite3.Connection, holding_id: str) -> None:
    conn.execute(
        "UPDATE investment_holdings SET version = version + 1, "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (holding_id,),
    )


def add_cashflow(conn: sqlite3.Connection, holding_id: str, flow: CashflowDraft, today: date) -> str:
    flow_id = str(uuid.uuid4())
    with transaction(conn):
        row = get_holding_row(conn, holding_id)
        require_open_account(conn, row["account_id"])
        _validate_cashflow(flow, row["asset_class"], today)
        if (
            flow.fingerprint is not None
            and conn.execute(
                "SELECT 1 FROM holding_cashflows WHERE holding_id = ? AND fingerprint = ?",
                (holding_id, flow.fingerprint),
            ).fetchone()
        ):
            raise WealthError(409, "DUPLICATE_CASHFLOW", "This cash flow was already imported.")
        values = {**asdict(flow), "flow_date": flow.flow_date.isoformat()}
        conn.execute(
            "INSERT INTO holding_cashflows (id, holding_id, flow_date, kind, amount_minor, units_micro, "
            "source, fingerprint) VALUES (:id, :holding_id, :flow_date, :kind, :amount_minor, "
            ":units_micro, :source, :fingerprint)",
            {**values, "id": flow_id, "holding_id": holding_id},
        )
        _bump_version(conn, holding_id)
    return flow_id


_FLOW_COLUMNS = "id, holding_id, flow_date, kind, amount_minor, units_micro, source, created_at"


def list_cashflows(conn: sqlite3.Connection, holding_id: str) -> list[Record]:
    get_holding_row(conn, holding_id)
    rows = conn.execute(
        f"SELECT {_FLOW_COLUMNS} FROM holding_cashflows WHERE holding_id = ? "  # noqa: S608
        "ORDER BY flow_date, created_at, id",
        (holding_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_cashflow(conn: sqlite3.Connection, holding_id: str, cashflow_id: str) -> Record:
    row = conn.execute(
        f"SELECT {_FLOW_COLUMNS} FROM holding_cashflows WHERE id = ? AND holding_id = ?",  # noqa: S608
        (cashflow_id, holding_id),
    ).fetchone()
    if row is None:
        raise missing("Cash flow")
    return dict(row)


def delete_cashflow(
    conn: sqlite3.Connection, holding_id: str, cashflow_id: str, expected_version: int
) -> int:
    """Delete one flow and return the holding's new version."""
    with transaction(conn):
        _require_version(get_holding_row(conn, holding_id), expected_version)
        get_cashflow(conn, holding_id, cashflow_id)
        conn.execute("DELETE FROM holding_cashflows WHERE id = ?", (cashflow_id,))
        _bump_version(conn, holding_id)
    return expected_version + 1


def run_once(
    conn: sqlite3.Connection, idempotency_key: str, request_hash: str, action: Callable[[], Record]
) -> Record:
    """Run a write at most once per key, in one transaction, and replay its stored result afterwards."""
    with transaction(conn):
        replayed = conn.execute(
            "SELECT request_hash, result_json FROM wealth_requests WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if replayed is not None:
            if replayed["request_hash"] != request_hash:
                raise IdempotencyConflictError("Idempotency key reused with different arguments.")
            return json.loads(replayed["result_json"])
        result = action()
        conn.execute(
            "INSERT INTO wealth_requests (idempotency_key, request_hash, result_json) VALUES (?, ?, ?)",
            (idempotency_key, request_hash, json.dumps(result)),
        )
    return result
