"""Unit tests for subscription price-creep detection: pure assessment and the latest-charge read (no HTTP)."""

import sqlite3
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest

from app.database.seed import UNCATEGORIZED_EXPENSE_ACCOUNT_ID, UNCATEGORIZED_EXPENSE_CATEGORY_ID
from app.finance import price_creep
from app.finance.ledger_service import LedgerService

BANK_ID = "acct-test-bank"
EXPECTED = 10_000  # Rs 100.00


def _bank(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO accounts (id, name, account_class, account_subtype) "
        "VALUES (?, 'Bank', 'ASSET', 'BANK_SAVINGS')",
        (BANK_ID,),
    )


def _rule(conn: sqlite3.Connection, merchant_name: str) -> dict[str, Any]:
    merchant_id = str(uuid.uuid4())
    conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, merchant_name))
    rule_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO recurring_rules (id, merchant_id, category_id, expected_amount_minor, "
        "moving_avg_amount_minor, frequency, next_expected_date) "
        "VALUES (?, ?, ?, ?, ?, 'MONTHLY', '2026-12-01')",
        (rule_id, merchant_id, UNCATEGORIZED_EXPENSE_CATEGORY_ID, EXPECTED, EXPECTED),
    )
    return {"id": rule_id, "merchant_id": merchant_id, "merchant_name": merchant_name}


def _expense(
    conn: sqlite3.Connection,
    amount: int,
    day: str,
    *,
    merchant_id: str | None = None,
    description: str = "Expense",
) -> str:
    """Post a POSTED expense through the ledger; returns the transaction id."""
    return LedgerService(conn).record_expense(
        source_account_id=BANK_ID,
        category_id=UNCATEGORIZED_EXPENSE_CATEGORY_ID,
        amount_minor=amount,
        tx_date=date.fromisoformat(day),
        idempotency_key=str(uuid.uuid4()),
        merchant_id=merchant_id,
        description=description,
    )


def _journal_entry_of(conn: sqlite3.Connection, transaction_id: str) -> str:
    row = conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
    return row["journal_entry_id"]


# ------------------------------------------------------------ pure assessment


@pytest.mark.parametrize(
    ("latest", "change_bps", "is_creep"),
    [
        (10_499, 499, False),  # +4.99%, under the 5% default
        (10_500, 500, False),  # exactly +5%: at the threshold is not creep
        (10_501, 501, True),  # +5.01%: just over the threshold
        (11_200, 1_200, True),  # +12%
        (8_000, -2_000, False),  # a price drop is never creep
    ],
)
def test_assess_flags_increases_only_above_the_default_five_percent_threshold(
    latest: int, change_bps: int, is_creep: bool
) -> None:
    assessed = price_creep.assess(EXPECTED, latest, 5.0)
    assert assessed == {
        "latest_charge_minor": latest,
        "price_change_bps": change_bps,
        "is_price_creep": is_creep,
    }


def test_assess_uses_the_rule_threshold() -> None:
    assert price_creep.assess(EXPECTED, 10_400, 3.0)["is_price_creep"] is True  # +4% over 3%
    assert price_creep.assess(EXPECTED, 10_299, 3.0)["is_price_creep"] is False  # +2.99% under 3%
    assert price_creep.assess(EXPECTED, 10_300, 3.0)["is_price_creep"] is False  # exactly 3%


def test_assess_without_a_charge_returns_nulls_and_no_creep() -> None:
    assert price_creep.assess(EXPECTED, None, 5.0) == {
        "latest_charge_minor": None,
        "price_change_bps": None,
        "is_price_creep": False,
    }


def test_assess_with_non_positive_expected_has_no_change_percentage() -> None:
    assert price_creep.assess(0, 500, 5.0) == {
        "latest_charge_minor": 500,
        "price_change_bps": None,
        "is_price_creep": False,
    }


# ------------------------------------------------------------ latest charges


def test_latest_charges_with_no_rules_returns_empty_dict(conn: sqlite3.Connection) -> None:
    assert price_creep.latest_charges(conn, []) == {}


def test_latest_charges_omits_rules_without_counted_charges(conn: sqlite3.Connection) -> None:
    rule = _rule(conn, "Netflix")
    assert price_creep.latest_charges(conn, [rule]) == {}


def test_latest_charges_prefers_merchant_id_match_over_description_match(conn: sqlite3.Connection) -> None:
    _bank(conn)
    rule = _rule(conn, "Netflix")
    _expense(conn, 649, "2026-10-01", merchant_id=rule["merchant_id"], description="Netflix")
    _expense(conn, 799, "2026-11-01", description="NETFLIX.COM")  # description only, newer
    assert price_creep.latest_charges(conn, [rule])[rule["id"]] == (649, "2026-10-01")


def test_latest_charges_falls_back_to_description_with_literal_wildcards(conn: sqlite3.Connection) -> None:
    _bank(conn)
    rule = _rule(conn, "Ace_Gym 50%")
    _expense(conn, 1_500, "2026-11-01", description="ACE_GYM 50% PAYMENT")
    # Matches only if % and _ act as wildcards.
    _expense(conn, 999, "2026-11-10", description="ACEXGYM 50X PAYMENT")
    assert price_creep.latest_charges(conn, [rule])[rule["id"]] == (1_500, "2026-11-01")


@pytest.mark.parametrize("blank_name", ["", "   "])
def test_latest_charges_skips_description_fallback_for_blank_merchant_name(
    conn: sqlite3.Connection, blank_name: str
) -> None:
    _bank(conn)
    rule = _rule(conn, blank_name)
    # Unskipped, "%%" matches any text and "%   %" matches this three-space description.
    _expense(conn, 500, "2026-09-01", description="Any   expense")
    assert price_creep.latest_charges(conn, [rule]) == {}


def test_latest_charges_takes_the_most_recent_date(conn: sqlite3.Connection) -> None:
    _bank(conn)
    rule = _rule(conn, "Gym")
    _expense(conn, 2_000, "2026-08-01", merchant_id=rule["merchant_id"])
    _expense(conn, 2_200, "2026-09-01", merchant_id=rule["merchant_id"])
    assert price_creep.latest_charges(conn, [rule])[rule["id"]] == (2_200, "2026-09-01")


def test_latest_charges_breaks_date_ties_by_later_created_at(conn: sqlite3.Connection) -> None:
    _bank(conn)
    rule = _rule(conn, "Gym")
    first = _expense(conn, 2_000, "2026-09-01", merchant_id=rule["merchant_id"])
    second = _expense(conn, 2_200, "2026-09-01", merchant_id=rule["merchant_id"])
    conn.execute("UPDATE transactions SET created_at = '2026-09-01T12:00:00.000Z' WHERE id = ?", (first,))
    conn.execute("UPDATE transactions SET created_at = '2026-09-01T09:00:00.000Z' WHERE id = ?", (second,))
    assert price_creep.latest_charges(conn, [rule])[rule["id"]] == (2_000, "2026-09-01")


def _reversed(conn: sqlite3.Connection, merchant_id: str) -> None:
    tx = _expense(conn, 9_000, "2026-11-20", merchant_id=merchant_id)
    LedgerService(conn).reverse_entry(
        journal_entry_id=_journal_entry_of(conn, tx),
        entry_date=date(2026, 11, 21),
        idempotency_key=str(uuid.uuid4()),
    )


def _superseded(conn: sqlite3.Connection, merchant_id: str) -> None:
    tx = _expense(conn, 9_000, "2026-11-20", merchant_id=merchant_id)
    conn.execute("UPDATE transactions SET review_status = 'SUPERSEDED' WHERE id = ?", (tx,))


def _draft(conn: sqlite3.Connection, merchant_id: str) -> None:
    entry_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO journal_entries (id, entry_date, entry_type, status, idempotency_key) "
        "VALUES (?, '2026-11-20', 'STANDARD', 'DRAFT', ?)",
        (entry_id, str(uuid.uuid4())),
    )
    conn.execute(
        "INSERT INTO transactions (id, journal_entry_id, account_id, counterparty_account_id, merchant_id, "
        "transaction_date, description, clean_description, dedup_fingerprint, amount_minor, "
        "user_share_minor, direction, transaction_type, review_status) "
        "VALUES (?, ?, ?, ?, ?, '2026-11-20', 'Gym', 'Gym', ?, 9000, 9000, 'DEBIT', 'EXPENSE', "
        "'USER_APPROVED')",
        (
            str(uuid.uuid4()),
            entry_id,
            BANK_ID,
            UNCATEGORIZED_EXPENSE_ACCOUNT_ID,
            merchant_id,
            str(uuid.uuid4()),
        ),
    )


def _credit(conn: sqlite3.Connection, merchant_id: str) -> None:
    tx = _expense(conn, 9_000, "2026-11-20", merchant_id=merchant_id)
    conn.execute("UPDATE transactions SET direction = 'CREDIT' WHERE id = ?", (tx,))


@pytest.mark.parametrize("ignored", [_reversed, _superseded, _draft, _credit], ids=lambda f: f.__name__)
def test_latest_charges_ignores_reversed_superseded_draft_and_non_debit_rows(
    conn: sqlite3.Connection, ignored: Callable[[sqlite3.Connection, str], None]
) -> None:
    _bank(conn)
    rule = _rule(conn, "Gym")
    _expense(conn, 500, "2026-09-01", merchant_id=rule["merchant_id"])  # the only counted charge
    ignored(conn, rule["merchant_id"])  # newer, but not counted
    assert price_creep.latest_charges(conn, [rule])[rule["id"]] == (500, "2026-09-01")
