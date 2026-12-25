"""Finds or creates the bank account a statement belongs to, from the statement's own details."""

import sqlite3
import uuid

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.transfer_scoring import masked_last4

BANK_SUBTYPES = ("BANK_SAVINGS", "BANK_CURRENT")
_NOT_RECOGNISED = "ACCOUNT_NOT_RECOGNISED: the statement does not show its account number clearly"


def account_for_statement(conn: sqlite3.Connection, parsed: ParsedStatement) -> tuple[str, bool]:
    """The id of the account this statement belongs to, and whether it was created for it.

    Runs inside the caller's transaction, so a created account is undone if the statement is refused.
    """
    last4 = masked_last4(parsed.account_number_masked)
    if not (parsed.institution or "").strip() or last4 is None:
        raise StatementParseError(_NOT_RECOGNISED)
    matches = _matching_accounts(conn, parsed.institution, last4)
    active = [row["id"] for row in matches if row["is_active"]]
    if len(active) > 1:
        raise StatementParseError("ACCOUNT_NOT_RECOGNISED: more than one account has this number")
    if active:
        return active[0], False
    if matches:
        raise StatementParseError("ACCOUNT_INACTIVE: the account of this statement is closed")
    return _insert_account(conn, parsed, last4), True


def _matching_accounts(conn: sqlite3.Connection, institution: str, last4: str) -> list[sqlite3.Row]:
    rows = conn.execute(
        "SELECT id, is_active, account_number_masked FROM accounts "
        "WHERE account_subtype IN (?, ?) AND LOWER(TRIM(institution)) = LOWER(TRIM(?))",
        (*BANK_SUBTYPES, institution),
    ).fetchall()
    return [row for row in rows if masked_last4(row["account_number_masked"]) == last4]


def _insert_account(conn: sqlite3.Connection, parsed: ParsedStatement, last4: str) -> str:
    account_id = str(uuid.uuid4())
    # A scan can misread a digit; a stored wrong number would refuse the right statements later.
    masked = None if parsed.from_scan else parsed.account_number_masked
    conn.execute(
        "INSERT INTO accounts (id, name, account_class, account_subtype, institution, "
        "account_number_masked, is_liquid) VALUES (?, ?, 'ASSET', 'BANK_SAVINGS', ?, ?, 1)",
        (account_id, f"{parsed.institution} {last4}", parsed.institution, masked),
    )
    return account_id
