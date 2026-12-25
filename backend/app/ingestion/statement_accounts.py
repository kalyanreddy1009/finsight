"""Finds or creates the bank account a statement belongs to, from the statement's own details."""

import re
import sqlite3
import uuid

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.transfer_scoring import masked_last4

BANK_SUBTYPES = ("BANK_SAVINGS", "BANK_CURRENT")
_NOT_RECOGNISED = "ACCOUNT_NOT_RECOGNISED: the statement does not show its account number clearly"
_CHOOSE = "ACCOUNT_CHOOSE: this statement may belong to an account you already have"
# Words that name the bank inside an account's free-text institution, for the parser's bank names.
_BANK_PATTERNS = {
    "HDFC Bank": "hdfc",
    "ICICI Bank": "icici",
    "Axis Bank": "axis",
    "State Bank of India": "sbi|state bank",
}


def account_for_statement(conn: sqlite3.Connection, parsed: ParsedStatement) -> tuple[str, bool]:
    """The id of the account this statement belongs to, and whether it was created for it.

    Runs inside the caller's transaction, so a created account is undone if the statement is refused.
    """
    last4 = masked_last4(parsed.account_number_masked)
    bank = (parsed.institution or "").strip()
    if not bank or last4 is None:
        raise StatementParseError(_NOT_RECOGNISED)
    same_bank = [row for row in _bank_accounts(conn) if _may_be_same_bank(row["institution"], bank)]
    numbered = [row for row in same_bank if masked_last4(row["account_number_masked"]) == last4]
    active = [row["id"] for row in numbered if row["is_active"]]
    if len(active) > 1:
        raise StatementParseError(_CHOOSE)
    if active:
        return active[0], False
    if numbered:
        raise StatementParseError("ACCOUNT_INACTIVE: the account of this statement is closed")
    if _may_be_hand_added(same_bank, parsed.from_scan):
        raise StatementParseError(_CHOOSE)
    return _insert_account(conn, parsed, last4), True


def _bank_accounts(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, is_active, institution, account_number_masked FROM accounts "
        "WHERE account_subtype IN (?, ?)",
        BANK_SUBTYPES,
    ).fetchall()


def _may_be_same_bank(account_institution: str | None, bank: str) -> bool:
    """An account with no institution may be any bank; otherwise its text must name this bank."""
    text = (account_institution or "").strip()
    if not text:
        return True
    pattern = _BANK_PATTERNS.get(bank)
    if pattern is None:
        return text.lower() == bank.lower()
    return re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE) is not None


def _may_be_hand_added(same_bank: list[sqlite3.Row], from_scan: bool) -> bool:
    """Whether an active account of this bank may be the one this statement belongs to, unnumbered.

    A scan can misread the number, so any active account of the bank counts; a text statement only
    matches an account that has no number yet.
    """
    active = [row for row in same_bank if row["is_active"]]
    if from_scan:
        return bool(active)
    return any(masked_last4(row["account_number_masked"]) is None for row in active)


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
