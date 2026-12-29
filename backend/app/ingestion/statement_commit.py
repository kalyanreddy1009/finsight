"""Idempotent commit of a reviewed statement to the double-entry ledger."""

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.database import seed
from app.database.session import transaction
from app.finance.category_learning import record_correction
from app.finance.ledger_service import LedgerService
from app.ingestion.pipeline import (
    StatementNotFoundError,
    find_any_duplicate,
    find_provisional_match,
)
from app.ingestion.statement_accounts import BANK_BY_PARSER, BANK_SUBTYPES, held_by_another_account
from app.ingestion.transfer_commit import is_special_row, post_special_row, refresh_matches
from app.ingestion.transfer_matching import ROLE_REVERSAL, find_reversal_target
from app.ingestion.transfer_scoring import masked_last4

_APPROVED_ROW_STATUSES = ("AUTO_APPROVED", "USER_APPROVED")


class StatementNotReconciledError(Exception):
    """The statement cannot be committed yet (unreconciled, import errors or pending rows)."""


class StatementAccountConflictError(ValueError):
    """The account already has a different account number than this statement shows."""


class StatementOutOfOrderError(Exception):
    """An older statement is being committed after newer ledger history of the same account.

    The message is plain text meant to be shown to the user as is.
    """


@dataclass(frozen=True)
class CommitResult:
    statement_id: str
    committed_count: int
    skipped_count: int
    already_committed: bool
    snapshot_written: bool = False


def commit_statement(conn: sqlite3.Connection, statement_id: str, *, idempotency_key: str) -> CommitResult:
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise ValueError("idempotency_key must be a non-empty string.")
    with transaction(conn):
        stmt = conn.execute("SELECT * FROM statements WHERE id = ?", (statement_id,)).fetchone()
        if stmt is None:
            raise StatementNotFoundError("Unknown statement.")
        if stmt["processing_status"] == "APPROVED":
            return CommitResult(statement_id, 0, 0, True)
        if stmt["processing_status"] != "REVIEW_REQUIRED":
            raise ValueError("Statement is not awaiting review.")
        _require_committable(conn, stmt)
        _require_in_order(conn, stmt)
        _remember_account_number(conn, stmt)
        ledger = LedgerService(conn)
        _post_opening_balance(conn, ledger, stmt)
        refresh_matches(conn, stmt)
        rows = conn.execute(
            "SELECT * FROM statement_rows WHERE statement_id = ? ORDER BY row_index", (statement_id,)
        ).fetchall()
        committed = 0
        claimed: set[str] = set()
        # Reversal credits go last so the debit they cancel is already in the ledger.
        for row in sorted(rows, key=lambda r: (r["reversal_role"] == "REVERSAL", r["row_index"])):
            if row["row_status"] not in _APPROVED_ROW_STATUSES:
                continue
            provisional_id = _recheck_row(conn, stmt, row, claimed)
            if provisional_id is _DUPLICATE:
                continue
            _commit_row(conn, ledger, stmt, row, provisional_id)
            committed += 1
        snapshot = _finalize(conn, stmt, committed, idempotency_key)
        return CommitResult(statement_id, committed, len(rows) - committed, False, snapshot)


_DUPLICATE: Any = object()


def _recheck_row(
    conn: sqlite3.Connection, stmt: sqlite3.Row, row: sqlite3.Row, claimed: set[str]
) -> str | None:
    """Re-run duplicate and provisional matching against the ledger as it is right now.

    Returns ``_DUPLICATE`` (after marking the row) if the row now repeats a committed
    transaction, otherwise the provisional transaction id to upgrade, or None.
    """
    if not row["duplicate_override"]:
        duplicate_of = find_any_duplicate(
            conn,
            stmt["account_id"],
            direction=row["direction"],
            amount_minor=row["amount_minor"],
            external_reference=row["external_reference"],
            dedup_fingerprint=row["dedup_fingerprint"],
            exclude_statement_id=stmt["id"],
        )
        if duplicate_of is not None:
            conn.execute(
                "UPDATE statement_rows SET row_status = 'DUPLICATE', duplicate_of_transaction_id = ? "
                "WHERE id = ?",
                (duplicate_of, row["id"]),
            )
            return _DUPLICATE
    # Transfers, reversals and EMI rows never upgrade a provisional entry, with one exception: a bank may
    # call a refund a reversal. With no payment left for it to cancel (a refunded one does not count), the
    # row confirms the refund the person already recorded.
    is_reversal = row["reversal_role"] == ROLE_REVERSAL
    if is_special_row(row) and not is_reversal:
        return None
    tx_date = date.fromisoformat(row["tx_date"])
    if (
        is_reversal
        and find_reversal_target(conn, stmt["account_id"], row["amount_minor"], tx_date) is not None
    ):
        return None
    provisional_id = find_provisional_match(
        conn,
        stmt["account_id"],
        direction=row["direction"],
        amount_minor=row["amount_minor"],
        tx_date=tx_date,
        external_reference=row["external_reference"],
        claimed=claimed,
        refunds_only=is_reversal,
    )
    if provisional_id is not None:
        claimed.add(provisional_id)
    conn.execute(
        "UPDATE statement_rows SET provisional_match_transaction_id = ? WHERE id = ?",
        (provisional_id, row["id"]),
    )
    return provisional_id


def _remember_account_number(conn: sqlite3.Connection, stmt: sqlite3.Row) -> None:
    """Gives a bank account without a number the number of the statement committed to it."""
    statement_last4 = masked_last4(stmt["account_number_masked"])
    if statement_last4 is None:
        return
    account = conn.execute(
        "SELECT account_subtype, account_number_masked FROM accounts WHERE id = ?", (stmt["account_id"],)
    ).fetchone()
    if account is None or account["account_subtype"] not in BANK_SUBTYPES:
        return
    account_last4 = masked_last4(account["account_number_masked"])
    if account_last4 == statement_last4:
        return
    if account_last4 is not None:
        raise StatementAccountConflictError(
            f"This account already has a number ending in {account_last4}, but this statement shows "
            f"{statement_last4}. Choose the account this statement belongs to."
        )
    bank = BANK_BY_PARSER.get(stmt["parser_name"])
    if bank is not None and held_by_another_account(conn, bank, statement_last4, stmt["account_id"]):
        raise StatementAccountConflictError(
            f"Another account of this bank already ends in {statement_last4}. "
            "Choose the account this statement belongs to."
        )
    conn.execute(
        "UPDATE accounts SET account_number_masked = ? WHERE id = ?",
        (stmt["account_number_masked"], stmt["account_id"]),
    )


def _require_in_order(conn: sqlite3.Connection, stmt: sqlite3.Row) -> None:
    """Statements of one account must be committed oldest first.

    A committed statement of this account that starts after this one, or an opening-balance entry
    dated after this statement's start, means newer history is already posted; posting older rows
    now would leave the opening balance and the transfer pairings wrong. A statement with the SAME
    start date (a re-import or an overlap) is fine, and so are entries booked from ANOTHER
    account's statement (transfers).
    """
    newer = conn.execute(
        "SELECT 1 FROM statements WHERE account_id = ? AND processing_status = 'APPROVED' "
        "AND statement_start_date > ? AND id != ? "
        "UNION ALL SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
        "WHERE l.account_id = ? AND e.entry_type = 'OPENING_BALANCE' AND e.is_provisional = 0 "
        "AND e.entry_date > ? AND NOT EXISTS (SELECT 1 FROM journal_entries r "
        "WHERE r.reverses_journal_entry_id = e.id) LIMIT 1",
        (
            stmt["account_id"], stmt["statement_start_date"], stmt["id"],
            stmt["account_id"], stmt["statement_start_date"],
        ),
    ).fetchone()  # fmt: skip
    if newer is not None:
        raise StatementOutOfOrderError("Import statements for this account oldest first.")


def _require_committable(conn: sqlite3.Connection, stmt: sqlite3.Row) -> None:
    if stmt["reconciliation_diff_minor"] != 0:
        raise StatementNotReconciledError("Statement does not reconcile to its closing balance.")
    sid = stmt["id"]
    if conn.execute("SELECT 1 FROM import_errors WHERE statement_id = ? LIMIT 1", (sid,)).fetchone():
        raise StatementNotReconciledError("Statement has unresolved import errors.")
    if conn.execute(
        "SELECT 1 FROM statement_rows WHERE statement_id = ? AND row_status = 'PENDING_REVIEW' LIMIT 1",
        (sid,),
    ).fetchone():
        raise StatementNotReconciledError("Statement still has rows pending review.")


def _ledger_balance_before(conn: sqlite3.Connection, account_id: str, start: str) -> int:
    """Sum of posted, non-provisional journal lines on the account dated before ``start``.

    The reversal of a provisional entry is left out with it. Older versions stored it as not provisional.
    """
    row = conn.execute(
        "SELECT COALESCE(SUM(l.signed_amount_minor), 0) AS bal FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.journal_entry_id "
        "WHERE e.status = 'POSTED' AND e.is_provisional = 0 AND l.account_id = ? AND e.entry_date < ? "
        "AND NOT EXISTS (SELECT 1 FROM journal_entries o "
        "WHERE o.id = e.reverses_journal_entry_id AND o.is_provisional = 1) "
        # A cancelled opening balance, and its reversal, whatever their dates, leave the balance alone.
        "AND NOT (e.entry_type = 'OPENING_BALANCE' AND EXISTS (SELECT 1 FROM journal_entries r "
        "WHERE r.reverses_journal_entry_id = e.id)) "
        "AND NOT (e.entry_type = 'REVERSAL' AND EXISTS (SELECT 1 FROM journal_entries o "
        "WHERE o.id = e.reverses_journal_entry_id AND o.entry_type = 'OPENING_BALANCE'))",
        (account_id, start),
    ).fetchone()
    return int(row["bal"])


def _post_opening_balance(conn: sqlite3.Connection, ledger: LedgerService, stmt: sqlite3.Row) -> None:
    opening = stmt["opening_balance_minor"]
    if opening == 0:
        return
    # Only an opening-balance entry, or an earlier entry from a statement OF THIS ACCOUNT, means the
    # opening is already in the ledger. Entries booked from another account's statement (a transfer)
    # are not part of this account's statement history: they are netted out so the posted opening
    # makes the ledger balance at the statement start equal the statement's opening balance.
    start = stmt["statement_start_date"]
    already_opened = conn.execute(
        "SELECT 1 FROM journal_lines l JOIN journal_entries e ON e.id = l.journal_entry_id "
        "LEFT JOIN statements s ON s.id = e.source_statement_id "
        "WHERE l.account_id = ? AND e.is_provisional = 0 AND e.status = 'POSTED' "
        "AND ((e.entry_type = 'OPENING_BALANCE' AND NOT EXISTS (SELECT 1 FROM journal_entries r "
        "WHERE r.reverses_journal_entry_id = e.id)) OR (e.entry_date < ? AND s.account_id = ?)) LIMIT 1",
        (stmt["account_id"], start, stmt["account_id"]),
    ).fetchone()
    if already_opened:
        return
    opening -= _ledger_balance_before(conn, stmt["account_id"], start)
    if opening == 0:
        return
    ledger.record_opening_balance(
        account_id=stmt["account_id"],
        amount_minor=opening,
        entry_date=date.fromisoformat(stmt["statement_start_date"]),
        idempotency_key=f"stmt:{stmt['id']}:opening",
        statement_id=stmt["id"],
    )


def _commit_row(
    conn: sqlite3.Connection,
    ledger: LedgerService,
    stmt: sqlite3.Row,
    row: sqlite3.Row,
    provisional_id: str | None,
) -> None:
    tx_id = _upgrade_provisional(conn, stmt, row, provisional_id) if provisional_id else None
    created = False
    posted_new = False
    if tx_id is None:
        special = post_special_row(conn, ledger, stmt, row)
        if special is None:
            tx_id, created, posted_new = _post_new(ledger, stmt, row), True, True
        else:
            tx_id, created = special
    if created:
        conn.execute(
            "UPDATE transactions SET review_status = ?, extracted_vpa = ?, confidence_score = ?, "
            "is_verified = ? WHERE id = ?",
            (
                row["row_status"], row["extracted_vpa"], row["confidence_score"],
                row["balance_verified"], tx_id,
            ),
        )  # fmt: skip
    original = row["original_category_id"]
    if posted_new and original is not None and original != row["suggested_category_id"]:
        record_correction(conn, tx_id)
    conn.execute(
        "UPDATE statement_rows SET row_status = 'COMMITTED', committed_transaction_id = ? WHERE id = ?",
        (tx_id, row["id"]),
    )


def _post_new(ledger: LedgerService, stmt: sqlite3.Row, row: sqlite3.Row) -> str:
    is_debit = row["direction"] == "DEBIT"
    category_id = row["suggested_category_id"] or (
        seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID if is_debit else seed.UNCATEGORIZED_INCOME_CATEGORY_ID
    )
    common: dict[str, Any] = {
        "category_id": category_id,
        "amount_minor": row["amount_minor"],
        "tx_date": date.fromisoformat(row["tx_date"]),
        "idempotency_key": f"stmt:{stmt['id']}:{row['row_index']}",
        "statement_id": stmt["id"],
        "external_reference": row["external_reference"],
        "dedup_fingerprint": row["dedup_fingerprint"],
        "description": row["raw_description"],
        "clean_description": row["clean_description"],
        "merchant_id": row["merchant_id"],
    }
    if is_debit:
        return ledger.record_expense(source_account_id=stmt["account_id"], **common)
    return ledger.record_income(dest_account_id=stmt["account_id"], **common)


def _upgrade_provisional(
    conn: sqlite3.Connection, stmt: sqlite3.Row, row: sqlite3.Row, provisional_id: str
) -> str | None:
    """Promote the matched provisional transaction in place; None if it is no longer provisional."""
    tx = conn.execute(
        "SELECT id, journal_entry_id FROM transactions WHERE id = ? AND review_status = 'PROVISIONAL'",
        (provisional_id,),
    ).fetchone()
    if tx is None:
        return None
    updated = conn.execute(
        "UPDATE journal_entries SET is_provisional = 0, source_statement_id = ? "
        "WHERE id = ? AND is_provisional = 1",
        (stmt["id"], tx["journal_entry_id"]),
    )
    if updated.rowcount != 1:
        raise ValueError("Provisional journal entry could not be upgraded.")
    conn.execute(
        "UPDATE transactions SET statement_id = ?, review_status = ?, external_reference = ?, "
        "dedup_fingerprint = ?, description = ?, clean_description = ?, "
        "merchant_id = COALESCE(?, merchant_id), extracted_vpa = COALESCE(?, extracted_vpa), "
        "confidence_score = ?, is_verified = ?, version = version + 1, "
        "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (
            stmt["id"], row["row_status"], row["external_reference"], row["dedup_fingerprint"],
            row["raw_description"], row["clean_description"], row["merchant_id"], row["extracted_vpa"],
            row["confidence_score"], row["balance_verified"], tx["id"],
        ),
    )  # fmt: skip
    return tx["id"]


def _ledger_balance_as_of(conn: sqlite3.Connection, account_id: str, as_of: str) -> int:
    """Sum of posted journal lines for the account dated on or before ``as_of`` (ISO date)."""
    row = conn.execute(
        "SELECT COALESCE(SUM(l.signed_amount_minor), 0) AS bal FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.journal_entry_id "
        "WHERE e.status = 'POSTED' AND l.account_id = ? AND e.entry_date <= ?",
        (account_id, as_of),
    ).fetchone()
    return int(row["bal"])


def _finalize(
    conn: sqlite3.Connection,
    stmt: sqlite3.Row,
    committed: int,
    idempotency_key: str,
) -> bool:
    """Mark the statement approved; return whether a reconciled balance snapshot was written."""
    conn.execute(
        "UPDATE statements SET processing_status = 'APPROVED', "
        "approved_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (stmt["id"],),
    )
    as_of_end = _ledger_balance_as_of(conn, stmt["account_id"], stmt["statement_end_date"])
    snapshot = stmt["balance_source"] != "UNVERIFIED" and as_of_end == stmt["closing_balance_minor"]
    if snapshot:
        conn.execute(
            "INSERT INTO account_balance_snapshots (id, account_id, snapshot_date, balance_minor, source) "
            "VALUES (?, ?, ?, ?, 'STATEMENT_RECONCILED') ON CONFLICT (account_id, snapshot_date) "
            "DO UPDATE SET balance_minor = excluded.balance_minor, source = excluded.source",
            (
                str(uuid.uuid4()),
                stmt["account_id"],
                stmt["statement_end_date"],
                stmt["closing_balance_minor"],
            ),
        )
    conn.execute(
        "INSERT INTO audit_events (id, event_type, target_object_type, target_object_id, metadata_json) "
        "VALUES (?, 'STATEMENT_COMMITTED', 'statement', ?, ?)",
        (
            str(uuid.uuid4()), stmt["id"],
            json.dumps({"committed": committed, "idempotency_key": idempotency_key}, sort_keys=True),
        ),
    )  # fmt: skip
    return snapshot
