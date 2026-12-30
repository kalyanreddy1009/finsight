"""Finds or creates the bank account a statement belongs to, from the statement's own details."""

import re
import sqlite3
import uuid
from enum import Enum

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.transfer_scoring import masked_last4

BANK_SUBTYPES = ("BANK_SAVINGS", "BANK_CURRENT")
_NOT_RECOGNISED = "ACCOUNT_NOT_RECOGNISED: the statement does not show its account number clearly"
_CHOOSE = "ACCOUNT_CHOOSE: this statement may belong to an account you already have"
# The words that name each supported bank inside an account's free text, squashed to a-z0-9.
_BANK_WORDS = {
    "HDFC Bank": ("hdfc",),
    "ICICI Bank": ("icici",),
    "Axis Bank": ("axis",),
    "State Bank of India": ("sbi", "statebank"),
}
# Whole words that name each supported bank. Stricter than _BANK_WORDS, because an account that is taken
# for another bank's is ignored without asking.
_BANK_NAMES = {
    "HDFC Bank": re.compile(r"\bhdfc(?:bank)?\b"),
    "ICICI Bank": re.compile(r"\bicici(?:bank)?\b"),
    "Axis Bank": re.compile(r"\baxis(?:bank)?\b"),
    "State Bank of India": re.compile(r"\bsbi\b|\bstate ?bank\b"),
}
# The bank each bank parser reads, keyed by the parser's name.
BANK_BY_PARSER = {
    "hdfc_pdf": "HDFC Bank",
    "icici_pdf": "ICICI Bank",
    "axis_pdf": "Axis Bank",
    "sbi_pdf": "State Bank of India",
}


class _Relation(Enum):
    SAME = "same"
    OTHER = "other"
    UNSURE = "unsure"


def account_for_statement(conn: sqlite3.Connection, parsed: ParsedStatement) -> tuple[str, bool]:
    """The id of the account this statement belongs to, and whether it was created for it.

    Runs inside the caller's transaction, so a created account is undone if the statement is refused.
    """
    last4 = masked_last4(parsed.account_number_masked)
    bank = (parsed.institution or "").strip()
    if not bank or last4 is None:
        raise StatementParseError(_NOT_RECOGNISED)
    related = [(row, _relation(row["institution"], bank)) for row in _bank_accounts(conn)]
    related = [(row, relation) for row, relation in related if relation is not _Relation.OTHER]
    same_numbered = [
        row for row, relation in related
        if relation is _Relation.SAME and masked_last4(row["account_number_masked"]) == last4
    ]  # fmt: skip
    active = [row["id"] for row in same_numbered if row["is_active"]]
    if len(active) > 1:
        raise StatementParseError(_CHOOSE)
    if active:
        return active[0], False
    if same_numbered:
        raise StatementParseError("ACCOUNT_INACTIVE: the account of this statement is closed")
    if _may_be_hand_added(related, last4, parsed.from_scan):
        raise StatementParseError(_CHOOSE)
    return _insert_account(conn, parsed, last4), True


def bank_named(institution: str | None) -> str | None:
    """The supported bank an account's institution names, such as "HDFC" or "HDFC Bank"; None if unsure."""
    banks = [bank for bank in BANK_BY_PARSER.values() if _relation(institution, bank) is _Relation.SAME]
    return banks[0] if len(banks) == 1 else None


def held_by_another_account(conn: sqlite3.Connection, bank: str, last4: str, account_id: str) -> bool:
    """Whether another open account of this bank already has this number.

    A closed account does not count, so closing a wrongly chosen account frees its number.
    """
    return any(
        row["id"] != account_id
        and row["is_active"]
        and _relation(row["institution"], bank) is _Relation.SAME
        and masked_last4(row["account_number_masked"]) == last4
        for row in _bank_accounts(conn)
    )


def held_by_unclear_account(
    conn: sqlite3.Connection, institution: str | None, last4: str, account_id: str
) -> bool:
    """Whether another open bank account with these digits is one the bank check cannot tie to a bank.

    A blank institution is held against any account that names a supported bank or is blank too. A named
    institution that is not a supported bank is held against accounts naming the same text, ignoring case
    and outer spaces.
    """
    name = (institution or "").strip().lower()
    for row in _bank_accounts(conn):
        if row["id"] == account_id or not row["is_active"]:
            continue
        if masked_last4(row["account_number_masked"]) != last4:
            continue
        other = (row["institution"] or "").strip().lower()
        if not name and (not other or bank_named(row["institution"]) is not None):
            return True
        if name and other == name:
            return True
    return False


def _bank_accounts(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, is_active, institution, account_number_masked FROM accounts "
        "WHERE account_subtype IN (?, ?)",
        BANK_SUBTYPES,
    ).fetchall()


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _relation(account_institution: str | None, bank: str) -> _Relation:
    """How an account's free-text institution relates to the statement's bank."""
    text = (account_institution or "").strip()
    if not text:
        return _Relation.SAME
    if bank not in _BANK_WORDS:
        return _Relation.SAME if text.lower() == bank.lower() else _Relation.OTHER
    squashed = _squash(text)
    if any(word in squashed for word in _BANK_WORDS[bank]):
        return _Relation.SAME
    words = re.sub(r"[^a-z0-9]+", " ", text.lower())
    if any(name.search(words) for other, name in _BANK_NAMES.items() if other != bank):
        return _Relation.OTHER
    return _Relation.UNSURE


def _may_be_hand_added(related: list[tuple[sqlite3.Row, _Relation]], last4: str, from_scan: bool) -> bool:
    """Whether an account of this bank, open or closed, may be the one this statement belongs to.

    An UNSURE account with this number may be it, and so may any account without a number. A scan can
    misread the number, so for a scan every account of the bank counts.
    """
    for row, relation in related:
        number = masked_last4(row["account_number_masked"])
        if relation is _Relation.UNSURE and number == last4:
            return True
        if number is None or from_scan:
            return True
    return False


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
