"""Credit-card EMI conversions: detect the rows and book them without inventing income.

Ledger sign convention (see ``LedgerService.record_opening_balance``): a liability account holds a
NEGATIVE balance equal to what is owed. A conversion moves debt from the card to a per-card EMI
liability account (``<card name> EMI``, subtype LOAN_PERSONAL); each instalment's principal moves
it back onto the card; interest and fees are ordinary expenses.
"""

import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.database import seed
from app.database.session import transaction
from app.finance import chart
from app.finance.ledger_service import LedgerService

EMI_CONVERSION = "CONVERSION"
EMI_PRINCIPAL = "PRINCIPAL"
EMI_INTEREST = "INTEREST"
EMI_FEE = "FEE"
EMI_KINDS = (EMI_CONVERSION, EMI_PRINCIPAL, EMI_INTEREST, EMI_FEE)

EMI_KEYWORDS: dict[str, tuple[str, ...]] = {
    EMI_CONVERSION: ("EMI CONVERSION", "CONVERTED TO EMI", "LOAN ON CARD BOOKED"),
    EMI_PRINCIPAL: ("EMI PRINCIPAL", "EMI AMT", "PRINCIPAL"),
    EMI_INTEREST: ("EMI INTEREST", "INTEREST"),
    EMI_FEE: ("PROCESSING FEE", "GST"),
}
EMI_DIRECTION = {EMI_CONVERSION: "CREDIT", EMI_PRINCIPAL: "DEBIT", EMI_INTEREST: "DEBIT", EMI_FEE: "DEBIT"}
FEES_CATEGORY_NAMES = ("fees & interest", "fees and interest", "interest & fees", "bank charges", "fees")
EMI_ACCOUNT_SUFFIX = " EMI"
EMI_SUBTYPE = "LOAN_PERSONAL"
LOAN_HINT_RE = re.compile(r"\b(?:EMI|LOAN)\b")
LOAN_EMI_HINT = "possible loan EMI"

_EMI_RES = {
    kind: re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b")
    for kind, words in EMI_KEYWORDS.items()
}


@dataclass(frozen=True)
class EmiClass:
    kind: str | None  # set only when the structure is unambiguous
    hint: str | None  # review hint when the row looks EMI-related but is ambiguous

    @property
    def ambiguous(self) -> bool:
        return self.kind is None and self.hint is not None


@dataclass(frozen=True)
class EmiRow:
    index: int
    direction: str
    amount_minor: int
    text: str


def classify_text(text: str, direction: str) -> EmiClass:
    """Keyword classification of one card narration; never decides on balances."""
    upper = text.upper()
    kinds = [kind for kind, pattern in _EMI_RES.items() if pattern.search(upper)]
    if not kinds:
        return EmiClass(None, None)
    if len(kinds) > 1:
        return EmiClass(None, f"Possible card EMI row with mixed signals ({', '.join(kinds)}); review it")
    kind = kinds[0]
    if EMI_DIRECTION[kind] != direction:
        return EmiClass(None, f"Possible card EMI {kind.lower()} row on the wrong side; review it")
    return EmiClass(kind, None)


def is_loan_emi_hint(text: str) -> bool:
    return LOAN_HINT_RE.search(text.upper()) is not None


# --------------------------------------------------------------- account helpers


def find_emi_account(conn: sqlite3.Connection, card_id: str) -> str | None:
    row = conn.execute("SELECT id FROM accounts WHERE emi_card_id = ?", (card_id,)).fetchone()
    return None if row is None else row["id"]


def ensure_emi_account(conn: sqlite3.Connection, card_id: str) -> str:
    """The card's EMI account, created on first use and reopened if it was closed."""
    with transaction(conn):
        existing = find_emi_account(conn, card_id)
        if existing is not None:
            conn.execute(
                "UPDATE accounts SET is_active = 1, version = version + 1, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ? AND is_active = 0",
                (existing,),
            )
            return existing
        card = conn.execute("SELECT name, institution FROM accounts WHERE id = ?", (card_id,)).fetchone()
        if card is None:
            raise ValueError("Unknown card account.")
        emi_id = chart.create_account(
            conn,
            name=card["name"] + EMI_ACCOUNT_SUFFIX,
            account_class="LIABILITY",
            account_subtype=EMI_SUBTYPE,
            institution=card["institution"],
            is_liquid=False,
        )
        conn.execute("UPDATE accounts SET emi_card_id = ? WHERE id = ?", (card_id, emi_id))
        return emi_id


def emi_owed_minor(conn: sqlite3.Connection, emi_account_id: str | None) -> int:
    """Amount still owed on the EMI account (the negated ledger balance)."""
    if emi_account_id is None:
        return 0
    return -LedgerService(conn).account_balance(emi_account_id)


def fees_category(conn: sqlite3.Connection) -> tuple[str, bool]:
    """(category id, is_dedicated): an existing fees/interest expense category, else uncategorised."""
    for name in FEES_CATEGORY_NAMES:
        row = conn.execute(
            "SELECT id FROM categories WHERE category_type = 'EXPENSE' AND lower(name) = ? "
            "ORDER BY id LIMIT 1",
            (name,),
        ).fetchone()
        if row is not None:
            return row["id"], True
    return seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID, False


# ------------------------------------------------------------------ staging


def classify_card_rows(conn: sqlite3.Connection, card_id: str, rows: Sequence[EmiRow]) -> dict[int, EmiClass]:
    """EMI classification of the rows of one card statement, keyed by row index.

    An instalment principal is only structured when the EMI liability (plus conversions earlier in
    the same statement) still owes at least that much; otherwise it is left for review.
    """
    owed = emi_owed_minor(conn, find_emi_account(conn, card_id))
    result: dict[int, EmiClass] = {}
    for row in rows:
        emi = classify_text(row.text, row.direction)
        if emi.kind == EMI_CONVERSION:
            owed += row.amount_minor
        elif emi.kind == EMI_PRINCIPAL:
            if owed >= row.amount_minor:
                owed -= row.amount_minor
            else:
                emi = EmiClass(None, "EMI principal instalment without a matching EMI conversion; review it")
        if emi.kind is not None or emi.hint is not None:
            result[row.index] = emi
    return result


# ------------------------------------------------------------------- commit


def post_emi_row(
    conn: sqlite3.Connection,
    ledger: LedgerService,
    *,
    card_id: str,
    kind: str,
    amount_minor: int,
    tx_date: date,
    key: str,
    meta: dict[str, Any],
) -> str:
    """Post one EMI-structured row and return its transaction id."""
    if kind in (EMI_INTEREST, EMI_FEE):
        category_id, _ = fees_category(conn)
        return ledger.record_expense(
            source_account_id=card_id, category_id=category_id, amount_minor=amount_minor,
            tx_date=tx_date, idempotency_key=key, **meta,
        )  # fmt: skip
    emi_id = ensure_emi_account(conn, card_id)
    from_id, to_id = (emi_id, card_id) if kind == EMI_CONVERSION else (card_id, emi_id)
    return ledger.record_transfer(
        from_account_id=from_id, to_account_id=to_id, amount_minor=amount_minor,
        tx_date=tx_date, idempotency_key=key, **meta,
    )  # fmt: skip
