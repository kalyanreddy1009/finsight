"""Commit-time handling of transfer, reversal and EMI statement rows.

Posting always goes through ``LedgerService``: posted journal lines are never updated or deleted.
A paired expense/income is corrected with a REVERSAL entry, then replaced by one transfer.
"""

import json
import sqlite3
from datetime import date
from typing import Any

from app.finance.ledger_service import LedgerService
from app.ingestion.card_emi import post_emi_row
from app.ingestion.transfer_matching import (
    ROLE_REVERSAL,
    STATUS_AUTO,
    StageRow,
    claimed_transactions,
    find_counterpart,
    find_reversal_target,
    match_staged_rows,
)

_APPROVED = ("AUTO_APPROVED", "USER_APPROVED")
_TRANSFER_STATUSES = ("AUTO", "CONFIRMED")
_TRANSFER_ENTRY_TYPES = ("INTERNAL_TRANSFER", "CARD_SETTLEMENT")
UNMATCHED_HINT = (
    "Booked as a transfer without replacing an earlier entry: the matching credit/debit was not "
    "found or is ambiguous, so check for a possible unmatched duplicate"
)
CHANGED_AT_COMMIT = "CHANGED_AT_COMMIT"


def row_meta(stmt: sqlite3.Row, row: sqlite3.Row) -> dict[str, Any]:
    return {
        "statement_id": stmt["id"],
        "external_reference": row["external_reference"],
        "dedup_fingerprint": row["dedup_fingerprint"],
        "description": row["raw_description"],
        "clean_description": row["clean_description"],
        "merchant_id": row["merchant_id"],
    }


def row_key(stmt: sqlite3.Row, row: sqlite3.Row) -> str:
    return f"stmt:{stmt['id']}:{row['row_index']}"


def is_special_row(row: sqlite3.Row) -> bool:
    """Rows that never become a plain expense/income and so never upgrade a provisional entry."""
    return bool(
        row["emi_kind"]
        or row["reversal_role"] == ROLE_REVERSAL
        or row["transfer_status"] in _TRANSFER_STATUSES
    )


def refresh_matches(conn: sqlite3.Connection, stmt: sqlite3.Row) -> None:
    """Re-run matching for approved rows that had no signal at staging.

    The ledger may have gained counterparts since the upload (the other account's statement was
    committed meanwhile). Only AUTO-grade pairings and reversal pairs are applied here; weaker
    suggestions need a person and are left alone.
    """
    marks = ",".join("?" * len(_APPROVED))
    rows = conn.execute(
        "SELECT * FROM statement_rows WHERE statement_id = ? "  # noqa: S608
        f"AND row_status IN ({marks}) AND transfer_status = 'NONE' AND emi_kind IS NULL "
        "AND reversal_role IS NULL AND duplicate_of_transaction_id IS NULL ORDER BY row_index",
        (stmt["id"], *_APPROVED),
    ).fetchall()
    stage = [
        StageRow(
            r["row_index"],
            date.fromisoformat(r["tx_date"]),
            r["direction"],
            r["amount_minor"],
            r["raw_description"],
            r["extracted_vpa"],
        )  # fmt: skip
        for r in rows
    ]
    for index, match in match_staged_rows(conn, stmt["account_id"], stage).items():
        # Only pairs backed by a real committed counterpart, or reversal pairs, change a row here.
        pair_auto = match.status == STATUS_AUTO and match.counterpart_tx_id is not None
        if not pair_auto and match.reversal_role is None:
            continue
        reasons = json.dumps([*match.reasons, CHANGED_AT_COMMIT])
        conn.execute(
            "UPDATE statement_rows SET transfer_status = ?, transfer_account_id = ?, "
            "transfer_counterpart_tx_id = ?, transfer_score = ?, transfer_reasons = ?, reversal_role = ? "
            "WHERE statement_id = ? AND row_index = ?",
            (
                match.status or "NONE", match.account_id, match.counterpart_tx_id, match.score,
                reasons, match.reversal_role, stmt["id"], index,
            ),
        )  # fmt: skip


# ---------------------------------------------------------------------- posting


def post_special_row(
    conn: sqlite3.Connection, ledger: LedgerService, stmt: sqlite3.Row, row: sqlite3.Row
) -> tuple[str, bool] | None:
    """Post an EMI, reversal or transfer row; None when the row is a plain expense/income.

    Returns (transaction id, created) where ``created`` is False when the row was only linked to
    an entry that already existed (a booked transfer, or the reversal of an earlier debit).
    """
    if row["emi_kind"]:
        tx_id = post_emi_row(
            conn, ledger, card_id=stmt["account_id"], kind=row["emi_kind"], amount_minor=row["amount_minor"],
            tx_date=date.fromisoformat(row["tx_date"]), key=row_key(stmt, row), meta=row_meta(stmt, row),
        )  # fmt: skip
        return tx_id, True
    if row["reversal_role"] == ROLE_REVERSAL:
        reversal_id = _post_reversal(ledger, conn, stmt, row)
        return None if reversal_id is None else (reversal_id, False)
    if row["transfer_status"] in _TRANSFER_STATUSES and row["transfer_account_id"]:
        return _post_transfer(conn, ledger, stmt, row)
    return None


def _post_reversal(
    ledger: LedgerService, conn: sqlite3.Connection, stmt: sqlite3.Row, row: sqlite3.Row
) -> str | None:
    target = find_reversal_target(
        conn, stmt["account_id"], row["amount_minor"], date.fromisoformat(row["tx_date"])
    )
    if target is None:
        return None  # no debit to cancel: an ordinary credit
    return ledger.reverse_entry(
        journal_entry_id=target["journal_entry_id"],
        entry_date=date.fromisoformat(target["transaction_date"]),
        idempotency_key=row_key(stmt, row),
    )


def _live_transaction(conn: sqlite3.Connection, tx_id: str | None) -> sqlite3.Row | None:
    if tx_id is None:
        return None
    return conn.execute(
        "SELECT t.id, t.journal_entry_id, t.account_id, t.counterparty_account_id, t.transaction_date, "
        "e.entry_type, EXISTS (SELECT 1 FROM reimbursable_splits s WHERE s.transaction_id = t.id) "
        "AS has_splits "
        "FROM transactions t JOIN journal_entries e ON e.id = t.journal_entry_id "
        "WHERE t.id = ? AND t.review_status NOT IN ('SUPERSEDED', 'PROVISIONAL') AND e.status = 'POSTED'",
        (tx_id,),
    ).fetchone()


def _counterpart(
    conn: sqlite3.Connection, stmt: sqlite3.Row, row: sqlite3.Row
) -> tuple[sqlite3.Row | None, bool]:
    """(the committed transaction this row replaces or links to, whether a match was expected but lost)."""
    account, target = stmt["account_id"], row["transfer_account_id"]
    stored = row["transfer_counterpart_tx_id"]
    live = _live_transaction(conn, stored)
    if live is not None and _fits(live, account, target, claimed_transactions(conn, account)):
        return live, False
    found, candidates = find_counterpart(
        conn, account, target,
        StageRow(
            row["row_index"], date.fromisoformat(row["tx_date"]), row["direction"], row["amount_minor"],
            row["raw_description"], row["extracted_vpa"],
        ),
    )  # fmt: skip
    if found is not None:
        return _live_transaction(conn, found.ref), False
    return None, bool(stored or candidates or row["transfer_score"] is not None)


def _fits(live: sqlite3.Row, account: str, target: str, claimed: set[str]) -> bool:
    if live["entry_type"] in _TRANSFER_ENTRY_TYPES:
        return {live["account_id"], live["counterparty_account_id"]} == {account, target} and (
            live["id"] not in claimed
        )
    return live["entry_type"] == "STANDARD" and live["account_id"] == target and not live["has_splits"]


def _post_transfer(
    conn: sqlite3.Connection, ledger: LedgerService, stmt: sqlite3.Row, row: sqlite3.Row
) -> tuple[str, bool]:
    account, target = stmt["account_id"], row["transfer_account_id"]
    sender, receiver = (account, target) if row["direction"] == "DEBIT" else (target, account)
    counterpart, lost_match = _counterpart(conn, stmt, row)
    if counterpart is not None and counterpart["entry_type"] in _TRANSFER_ENTRY_TYPES:
        return counterpart["id"], False  # the other side already booked this transfer: link, post nothing
    key = row_key(stmt, row)
    if counterpart is None and lost_match:
        conn.execute("UPDATE statement_rows SET review_hint = ? WHERE id = ?", (UNMATCHED_HINT, row["id"]))
    if counterpart is not None:
        ledger.reverse_entry(
            journal_entry_id=counterpart["journal_entry_id"],
            entry_date=date.fromisoformat(counterpart["transaction_date"]),
            idempotency_key=f"{key}:supersede",
        )
    new_id = ledger.record_transfer(
        from_account_id=sender, to_account_id=receiver, amount_minor=row["amount_minor"],
        tx_date=date.fromisoformat(row["tx_date"]), idempotency_key=key, **row_meta(stmt, row),
    )  # fmt: skip
    if counterpart is not None:
        conn.execute(
            "UPDATE statement_rows SET committed_transaction_id = ? WHERE committed_transaction_id = ?",
            (new_id, counterpart["id"]),
        )
    return new_id, True
