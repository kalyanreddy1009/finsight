import sqlite3
import uuid
from datetime import date

import pytest

from app.finance import chart
from app.finance.ledger_service import LedgerService
from app.finance.tax_rules import suggest_section

DAY = date(2026, 11, 12)


@pytest.mark.parametrize(
    ("text", "section"),
    [
        ("Health Insurance premium", "80D"),
        ("MEDICLAIM renewal", "80D"),
        ("medical-insurance", "80D"),
        ("STAR  HEALTH", "80D"),
        ("Niva Bupa", "80D"),
        ("care_health policy", "80D"),
        ("Aditya Birla Health", "80D"),
        ("preventive health checkup", "80D"),
        ("Preventive Health Check-Up", "80D"),
        ("NPS", "80CCD"),
        ("nps-contribution", "80CCD"),
        ("National Pension System", "80CCD"),
        ("PPF", "80C"),
        ("public provident fund", "80C"),
        ("ELSS", "80C"),
        ("Tax Saver FD", "80C"),
        ("Sukanya Samriddhi", "80C"),
        ("life insurance", "80C"),
        ("term insurance", "80C"),
        ("LIC PREMIUM", "80C"),
        ("lic-premium", "80C"),
        ("lic  premium", "80C"),
        ("LIC OF INDIA", "80C"),
        ("SBI Life", "80C"),
        ("HDFC Life", "80C"),
        ("Max Life", "80C"),
        ("ICICI Pru Life", "80C"),
        ("ICICI Prudential Life", "80C"),
        ("tuition fee", "80C"),
        ("Tuition Fees", "80C"),
        ("school fee", "80C"),
        ("School-Fees", "80C"),
        ("house rent", "HRA"),
        ("Home Rent", "HRA"),
        ("flat rent", "HRA"),
        ("ROOM RENT", "HRA"),
        ("monthly rent", "HRA"),
        ("rent", "HRA"),
        ("RENT", "HRA"),
        ("Rent!", "HRA"),
    ],
)
def test_positive_phrase_gets_its_section(text: str, section: str) -> None:
    assert suggest_section([text]) == section


@pytest.mark.parametrize(
    "text",
    [
        "LIC HOUSING FINANCE",
        "CAR RENT",
        "BIKE RENTAL",
        "APOLLO PHARMACY",
        "HOSPITAL BILL",
        "CURRENT BILL",
        "MOTOR INSURANCE",
        "INSURANCE",
    ],
)
def test_near_miss_text_is_not_tagged(text: str) -> None:
    assert suggest_section([text]) == "NONE"


def test_80d_wins_over_80c_when_they_appear_in_different_texts() -> None:
    assert suggest_section(["PPF deposit", "star health"]) == "80D"


def test_section_order_is_80d_then_80ccd_then_80c_then_hra() -> None:
    assert suggest_section(["monthly rent", "PPF", "NPS"]) == "80CCD"
    assert suggest_section(["monthly rent", "PPF"]) == "80C"


def test_phrase_split_across_two_texts_does_not_match() -> None:
    assert suggest_section(["LIC", "premium"]) == "NONE"
    assert suggest_section(["health", "insurance"]) == "NONE"


def test_none_and_empty_texts_are_skipped() -> None:
    assert suggest_section([None, "", "   ", None]) == "NONE"
    assert suggest_section([None, "PPF"]) == "80C"


def test_no_texts_gives_none() -> None:
    assert suggest_section([]) == "NONE"


@pytest.fixture
def ledger(conn: sqlite3.Connection) -> LedgerService:
    return LedgerService(conn)


@pytest.fixture
def accounts(conn: sqlite3.Connection) -> tuple[str, str]:
    bank_a = chart.create_account(conn, name="Bank A", account_class="ASSET", account_subtype="BANK_SAVINGS")
    bank_b = chart.create_account(conn, name="Bank B", account_class="ASSET", account_subtype="BANK_CURRENT")
    return bank_a, bank_b


def make_category(
    conn: sqlite3.Connection, name: str, category_type: str = "EXPENSE", tax: str = "NONE"
) -> str:
    category_id, _ = chart.create_category(
        conn, name=name, category_type=category_type, default_tax_section=tax
    )
    return category_id


def make_merchant(conn: sqlite3.Connection, canonical_name: str) -> str:
    merchant_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, canonical_name)
    )
    return merchant_id


def tax_of(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT tax_section FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def record(
    ledger: LedgerService,
    accounts: tuple[str, str],
    category_id: str,
    key: str,
    **kw: str | None,
) -> str:
    return ledger.record_expense(
        source_account_id=accounts[0],
        category_id=category_id,
        amount_minor=50_000,
        tx_date=DAY,
        idempotency_key=key,
        **kw,
    )


def test_expense_is_tagged_from_its_description(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    tx = record(ledger, accounts, dining, "k1", description="PPF deposit")
    assert tax_of(conn, tx) == "80C"


def test_expense_is_tagged_from_its_merchant_name(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    merchant = make_merchant(conn, "Star Health Insurance Co")
    tx = record(ledger, accounts, dining, "k1", merchant_id=merchant, description="UPI payment")
    assert tax_of(conn, tx) == "80D"


def test_expense_in_a_category_named_rent_is_tagged_hra(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    rent = make_category(conn, "Rent")
    tx = record(ledger, accounts, rent, "k1", description="March")
    assert tax_of(conn, tx) == "HRA"


def test_category_default_beats_a_rule(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    insurance = make_category(conn, "Insurance", tax="80D")
    tx = record(ledger, accounts, insurance, "k1", description="PPF deposit")
    assert tax_of(conn, tx) == "80D"


def test_unmatched_expense_is_none(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    tx = record(ledger, accounts, dining, "k1", description="APOLLO PHARMACY", clean_description="Apollo")
    assert tax_of(conn, tx) == "NONE"


def test_income_with_tax_text_is_none(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    salary = make_category(conn, "Salary", category_type="INCOME")
    tx = ledger.record_income(
        dest_account_id=accounts[0],
        category_id=salary,
        amount_minor=50_000,
        tx_date=DAY,
        idempotency_key="k1",
        description="PPF",
    )
    assert tax_of(conn, tx) == "NONE"


def test_transfer_with_tax_text_is_none(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    tx = ledger.record_transfer(
        from_account_id=accounts[0],
        to_account_id=accounts[1],
        amount_minor=50_000,
        tx_date=DAY,
        idempotency_key="k1",
        description="PPF",
    )
    assert tax_of(conn, tx) == "NONE"


def test_reversal_row_takes_the_category_default_as_before(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    # Before this change a reversal row got its category's default_tax_section, and nothing else.
    # The reversal carries no description or merchant, so a text rule cannot tag it.
    dining = make_category(conn, "Dining")
    insurance = make_category(conn, "Insurance", tax="80D")
    tagged = record(ledger, accounts, dining, "k1", description="PPF deposit")
    plain = record(ledger, accounts, insurance, "k2", description="PPF deposit")
    rev_tagged = ledger.reverse_entry(
        journal_entry_id=entry_of(conn, tagged), entry_date=DAY, idempotency_key="r1"
    )
    rev_plain = ledger.reverse_entry(
        journal_entry_id=entry_of(conn, plain), entry_date=DAY, idempotency_key="r2"
    )
    assert tax_of(conn, tagged) == "80C"
    assert tax_of(conn, rev_tagged) == "NONE"
    assert tax_of(conn, rev_plain) == "80D"


def entry_of(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def test_replay_keeps_a_tag_the_user_set_to_none(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    tx = record(ledger, accounts, dining, "k1", description="PPF deposit")
    assert tax_of(conn, tx) == "80C"
    conn.execute("UPDATE transactions SET tax_section = 'NONE' WHERE id = ?", (tx,))
    replay = record(ledger, accounts, dining, "k1", description="PPF deposit")
    assert replay == tx
    assert tax_of(conn, tx) == "NONE"
