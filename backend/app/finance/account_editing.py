"""Corrections to an account after it was added: its type, last four digits and opening balance.

The ledger is never edited. An opening balance is corrected by reversing its live entries and posting a
new one, so the history stays in the journal. Every check runs inside the caller's write transaction, so
a refused correction changes nothing.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.api.v1.schemas import LIQUID_DEFAULT_SUBTYPES
from app.database.session import transaction
from app.finance import queries
from app.finance.holdings import INVESTMENT_SUBTYPES
from app.finance.ledger_service import IdempotencyConflictError, LedgerService
from app.ingestion.statement_accounts import (
    BANK_SUBTYPES,
    bank_named,
    held_by_another_account,
    held_by_unclear_account,
)
from app.ingestion.transfer_scoring import masked_last4

LOAN_SUBTYPES = frozenset({"LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"})
_TYPE_REFUSED = "This account type cannot be changed to that one. Add a new account instead."
_TYPE_IN_USE = "This account's type is in use by its statements or card, so it cannot be changed."
_HOLDINGS_NEED_TYPE = "This account has holdings, so it must stay an investment account."
_HOLDINGS_HAVE_VALUE = "Sell or delete this account's holdings before closing it."
_NUMBER_SET_BY_STATEMENT = "Imported statements already set this number."
_NUMBER_HELD = "Another open account of this bank already has this number."
_NOT_A_BANK = "Only bank accounts have a number here."
_OPENING_LOCKED = "Imported statements already set this account's opening balance."
_KEY_REUSED = "Idempotency key reused with different arguments."


class AccountEditRefused(Exception):
    """A correction the rules do not allow. Raised before any write; status and code go to the client."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


# ------------------------------------------------------------------ PATCH


def resolve_patch(
    conn: sqlite3.Connection, current: queries.Record, changes: dict[str, Any]
) -> dict[str, Any]:
    """The subtype, liquidity and masked number that an account PATCH stores. Runs after the version check."""
    stored = conn.execute(
        "SELECT account_number_masked, emi_card_id FROM accounts WHERE id = ?", (current["id"],)
    ).fetchone()
    old = current["account_subtype"]
    new = _requested_subtype(old, changes)
    if new != old:
        _check_subtype_change(conn, current["id"], stored["emi_card_id"], old, new)
    if changes.get("is_active") is False and _has_holdings(conn, current["id"], with_value=True):
        raise AccountEditRefused(409, "ACCOUNT_HAS_HOLDINGS", _HOLDINGS_HAVE_VALUE)
    return {
        "account_subtype": new,
        "is_liquid": _resolve_liquid(current, changes, old, new),
        "account_number_masked": _resolve_number(
            conn, current, stored["account_number_masked"], changes, new
        ),
    }


def _requested_subtype(old: str, changes: dict[str, Any]) -> str:
    if "account_subtype" not in changes:
        return old
    if changes["account_subtype"] is None:
        raise AccountEditRefused(422, "VALIDATION_ERROR", "account_subtype cannot be null.")
    return changes["account_subtype"]


def _family(subtype: str) -> str:
    return "LOAN" if subtype in LOAN_SUBTYPES else "ASSET"


def _check_subtype_change(
    conn: sqlite3.Connection, account_id: str, emi_card_id: str | None, old: str, new: str
) -> None:
    if "CREDIT_CARD" in (old, new) or _family(old) != _family(new):
        raise AccountEditRefused(422, "VALIDATION_ERROR", _TYPE_REFUSED)
    leaves_bank = old in BANK_SUBTYPES and new not in BANK_SUBTYPES
    if emi_card_id is not None or (leaves_bank and _has_statement(conn, account_id)):
        raise AccountEditRefused(409, "ACCOUNT_TYPE_IN_USE", _TYPE_IN_USE)
    if new not in INVESTMENT_SUBTYPES and _has_holdings(conn, account_id):
        raise AccountEditRefused(409, "ACCOUNT_HAS_HOLDINGS", _HOLDINGS_NEED_TYPE)


def _has_holdings(conn: sqlite3.Connection, account_id: str, with_value: bool = False) -> bool:
    """Sold holdings count too, unless only those that still have value are asked for."""
    row = conn.execute(
        "SELECT 1 FROM investment_holdings WHERE account_id = ? "
        "AND (? = 0 OR current_value_minor != 0 OR units_micro != 0) LIMIT 1",
        (account_id, int(with_value)),
    ).fetchone()
    return row is not None


def _has_statement(conn: sqlite3.Connection, account_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM statements WHERE account_id = ? AND processing_status != 'FAILED' LIMIT 1",
        (account_id,),
    ).fetchone()
    return row is not None


def _resolve_liquid(current: queries.Record, changes: dict[str, Any], old: str, new: str) -> bool:
    if "is_liquid" in changes:
        return changes["is_liquid"]
    was_default = current["is_liquid"] == (old in LIQUID_DEFAULT_SUBTYPES)
    if new != old and was_default:
        return new in LIQUID_DEFAULT_SUBTYPES
    return current["is_liquid"]


def _resolve_number(
    conn: sqlite3.Connection,
    current: queries.Record,
    old_masked: str | None,
    changes: dict[str, Any],
    new: str,
) -> str | None:
    if new not in BANK_SUBTYPES:
        if "account_last4" in changes:
            raise AccountEditRefused(422, "VALIDATION_ERROR", _NOT_A_BANK)
        return None if current["account_subtype"] in BANK_SUBTYPES else old_masked
    if "account_last4" not in changes:
        return old_masked
    last4 = changes["account_last4"]
    if masked_last4(old_masked) == last4:
        return old_masked
    institution = changes.get("institution", current["institution"])
    _check_number_free(conn, current["id"], institution, last4)
    return None if last4 is None else f"XXXX{last4}"


def _check_number_free(
    conn: sqlite3.Connection, account_id: str, institution: str | None, last4: str | None
) -> None:
    row = conn.execute(
        "SELECT 1 FROM statements WHERE account_id = ? AND processing_status = 'APPROVED' "
        "AND account_number_masked IS NOT NULL LIMIT 1",
        (account_id,),
    ).fetchone()
    if row is not None:
        raise AccountEditRefused(409, "ACCOUNT_NUMBER_IN_USE", _NUMBER_SET_BY_STATEMENT)
    if last4 is not None and _held_by_other_account(conn, institution, last4, account_id):
        raise AccountEditRefused(409, "ACCOUNT_NUMBER_IN_USE", _NUMBER_HELD)


def _held_by_other_account(
    conn: sqlite3.Connection, institution: str | None, last4: str, account_id: str
) -> bool:
    bank = bank_named(institution)
    if bank is not None:
        return held_by_another_account(conn, bank, last4, account_id)
    return held_by_unclear_account(conn, institution, last4, account_id)


# ---------------------------------------------------------- opening balance


@dataclass(frozen=True)
class OpeningEdit:
    amount_minor: int  # 0 for no opening balance; otherwise the amount, positive for a liability too
    on: date | None  # None exactly when amount_minor is 0


def opening_edit(amount_minor: int, on: date | None, today: date) -> OpeningEdit:
    if amount_minor == 0:
        return OpeningEdit(0, None)
    if on is None:
        raise AccountEditRefused(422, "VALIDATION_ERROR", "An opening balance needs an opening date.")
    if on > today:
        raise AccountEditRefused(422, "VALIDATION_ERROR", "The opening date cannot be in the future.")
    return OpeningEdit(amount_minor, on)


def opening_summary(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    """The opening balance as the ledger holds it; None if the account is unknown or hidden."""
    row = _visible_row(conn, account_id)
    if row is None:
        return None
    entries = _live_opening_entries(conn, account_id)
    reason = _lock_reason(conn, account_id, bool(row["is_active"]))
    return {
        "opening_balance_minor": abs(sum(int(e["signed_amount_minor"]) for e in entries)),
        "opening_date": entries[-1]["entry_date"] if entries else None,
        "locked_reason": reason,
        "editable": reason is None,
    }


def _lock_reason(conn: sqlite3.Connection, account_id: str, is_active: bool) -> str | None:
    """Why the opening balance cannot be changed; a closed account gives its reason first."""
    if not is_active:
        return "ACCOUNT_CLOSED"
    return "STATEMENTS" if _has_approved_statement(conn, account_id) else None


def set_opening_balance(
    conn: sqlite3.Connection, account_id: str, expected_version: int, idempotency_key: str, edit: OpeningEdit
) -> bool:
    """Replace the account's opening balance. False if the account is unknown or hidden.

    A key seen before is answered first, before the version check, so a retry after success is not a conflict.
    """
    request_hash = _edit_hash(account_id, edit)
    with transaction(conn):
        seen = conn.execute(
            "SELECT request_hash FROM account_requests WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if seen is not None:
            if seen["request_hash"] != request_hash:
                raise IdempotencyConflictError(_KEY_REUSED)
            return True
        account = queries.get_account(conn, account_id)
        if account is None or account["account_subtype"] in queries.HIDDEN_ACCOUNT_SUBTYPES:
            return False
        _check_opening_edit(conn, account, expected_version)
        if not _same_opening(conn, account_id, edit):
            _replace_opening(conn, account, idempotency_key, edit)
        _remember_request(conn, idempotency_key, request_hash, account_id)
    return True


def _check_opening_edit(conn: sqlite3.Connection, account: queries.Record, expected_version: int) -> None:
    if account["version"] != expected_version:
        raise queries.VersionConflictError(account)
    if not account["is_active"]:
        raise AccountEditRefused(409, "ACCOUNT_CLOSED", "Reopen this account first.")
    if _has_approved_statement(conn, account["id"]):
        raise AccountEditRefused(409, "OPENING_BALANCE_LOCKED", _OPENING_LOCKED)


def _same_opening(conn: sqlite3.Connection, account_id: str, edit: OpeningEdit) -> bool:
    current = opening_summary(conn, account_id)
    wanted_date = edit.on.isoformat() if edit.on is not None else None
    return current is not None and (
        current["opening_balance_minor"] == edit.amount_minor and current["opening_date"] == wanted_date
    )


def _replace_opening(
    conn: sqlite3.Connection, account: queries.Record, idempotency_key: str, edit: OpeningEdit
) -> None:
    ledger = LedgerService(conn)
    for entry in _live_opening_entries(conn, account["id"]):
        ledger.reverse_entry(
            journal_entry_id=entry["id"],
            entry_date=date.fromisoformat(entry["entry_date"]),
            idempotency_key=f"{idempotency_key}:reverse:{entry['id']}",
        )
    signed = 0
    if edit.on is not None:
        signed = -edit.amount_minor if account["account_class"] == "LIABILITY" else edit.amount_minor
        ledger.record_opening_balance(
            account_id=account["id"],
            amount_minor=signed,
            entry_date=edit.on,
            idempotency_key=f"{idempotency_key}:opening",
        )
    conn.execute(
        "UPDATE accounts SET opening_balance_minor = ?, version = version + 1, "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (signed, account["id"]),
    )


def _visible_row(conn: sqlite3.Connection, account_id: str) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT account_subtype, is_active FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if row is None or row["account_subtype"] in queries.HIDDEN_ACCOUNT_SUBTYPES:
        return None
    return row


def _live_opening_entries(conn: sqlite3.Connection, account_id: str) -> list[sqlite3.Row]:
    """Posted OPENING_BALANCE entries of the account that no reversal has cancelled, oldest first."""
    return conn.execute(
        "SELECT e.id, e.entry_date, l.signed_amount_minor FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.journal_entry_id "
        "WHERE l.account_id = ? AND e.entry_type = 'OPENING_BALANCE' AND e.status = 'POSTED' "
        "AND NOT EXISTS (SELECT 1 FROM journal_entries r WHERE r.reverses_journal_entry_id = e.id) "
        "ORDER BY e.entry_date, e.id",
        (account_id,),
    ).fetchall()


def _has_approved_statement(conn: sqlite3.Connection, account_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM statements WHERE account_id = ? AND processing_status = 'APPROVED' LIMIT 1",
        (account_id,),
    ).fetchone()
    return row is not None


def _edit_hash(account_id: str, edit: OpeningEdit) -> str:
    canonical = {
        "account_id": account_id,
        "opening_balance_minor": edit.amount_minor,
        "opening_date": edit.on.isoformat() if edit.on is not None else None,
    }
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _remember_request(
    conn: sqlite3.Connection, idempotency_key: str, request_hash: str, account_id: str
) -> None:
    conn.execute(
        "INSERT INTO account_requests (idempotency_key, request_hash, account_id) VALUES (?, ?, ?)",
        (idempotency_key, request_hash, account_id),
    )
