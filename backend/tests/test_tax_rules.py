import sqlite3
import uuid
from datetime import date

import pytest

from app.finance import chart, plan_queries
from app.finance.ledger_service import LedgerService
from app.finance.tax_rules import suggest_section
from app.ingestion import card_emi

DAY = date(2026, 11, 12)
YEAR_START = date(2026, 1, 1)
YEAR_END = date(2026, 12, 31)


@pytest.mark.parametrize(
    ("text", "section"),
    [
        ("Health Insurance premium", "80D"),
        ("MEDICLAIM renewal", "80D"),
        ("medical-insurance", "80D"),
        ("STAR  HEALTH", "80D"),
        ("star health", "80D"),
        ("STAR HEALTH AND ALLIED INSURANCE", "80D"),
        ("Niva Bupa", "80D"),
        ("care_health", "80D"),
        ("CARE HEALTH INSURANCE LTD", "80D"),
        ("Aditya Birla Health", "80D"),
        ("ADITYA BIRLA HEALTH INSURANCE", "80D"),
        ("preventive health checkup", "80D"),
        ("Preventive Health Check-Up", "80D"),
        ("nps-contribution", "80CCD"),
        ("NPS CONTRIBUTION TIER 1", "80CCD"),
        ("NPS TRUST", "80CCD"),
        ("ENPS", "80CCD"),
        ("National Pension System", "80CCD"),
        ("PPF", "80C"),
        ("PPF deposit", "80C"),
        ("public provident fund", "80C"),
        ("ELSS", "80C"),
        ("Sukanya Samriddhi", "80C"),
        ("life insurance", "80C"),
        ("term insurance", "80C"),
        ("MAX LIFE INSURANCE", "80C"),
        ("max life", "80C"),
        ("LIC PREMIUM", "80C"),
        ("lic-premium", "80C"),
        ("lic  premium", "80C"),
        ("LIC OF INDIA", "80C"),
        ("SBI Life", "80C"),
        ("HDFC Life", "80C"),
        ("ICICI Pru Life", "80C"),
        ("ICICI Prudential Life", "80C"),
        ("tuition fee", "80C"),
        ("TUITION FEE Q2", "80C"),
        ("Tuition-Fees", "80C"),
        ("house rent", "HRA"),
        ("Home Rent", "HRA"),
        ("flat rent", "HRA"),
        ("HOUSE RENT MARCH", "HRA"),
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
        "NPS SCHOOL FEE TERM 2",
        "NATIONAL PUBLIC SCHOOL NPS-BUS FEE",
        "NPS",
        "NPS FUELS",
        "NPS TOLL PLAZA",
        "NPS SURVEY TOOL",
        "ECS RETURN CHARGES HDFC LIFE",
        "NACH RTN CHG SBI LIFE",
        "GST ON EMI INTEREST HDFC LIFE",
        "PROCESSING FEE HDFC LIFE",
        "LIC OF INDIA LOAN INTEREST",
        "SBI LIFE LOAN REPAYMENT",
        "STAR HEALTH CARE PHARMACY",
        "CITY CARE HEALTH CLINIC",
        "NEW STAR HEALTH CLUB GYM",
        "MAX LIFE CARE HOSPITAL",
        "APOLLO HOSPITAL ROOM RENT CHARGES",
        "MONTHLY RENT FURNITURE",
        "MONTHLY RENT LAPTOP",
        "FLAT RENT DEPOSIT",
        "HOUSE RENT DEPOSITS",
        "HOME RENT APPLIANCES",
        "FLAT RENT BROKERAGE",
        "PPF STUDIO",
        "GARWARE PPF COATING",
        "XPEL PPF DETAILING",
        "IGST ON HDFC LIFE",
        "CGST SGST SBI LIFE",
        "LIC OF INDIA POLICY INT",
        "SURCHARGE SBI LIFE",
        "HDFC LIFE LATE PAYMENT FEE",
        "HDFC LIFE CANCELLATION FEE",
        "LONG TERM INSURANCE TWO WHEELER",
        "SHORT TERM INSURANCE TRAVEL",
        "MEDICAL INSURANCE TRAVEL",
        "PET HEALTH INSURANCE",
        "DRIVING SCHOOL FEE",
        "MUSIC TUITION FEE",
        "SCHOOL FEE BUS TRANSPORT",
    ],
)
def test_near_miss_text_is_not_tagged(text: str) -> None:
    assert suggest_section([text]) == "NONE"


def test_one_blocked_word_in_any_text_blocks_the_whole_call() -> None:
    assert suggest_section(["PPF", "interest"]) == "NONE"
    assert suggest_section(["star health", "pharmacy"]) == "NONE"


def test_deposit_does_not_block_a_clear_80c_phrase() -> None:
    assert suggest_section(["PPF deposit"]) == "80C"


def test_deposit_furniture_or_appliance_suppresses_an_hra_match() -> None:
    assert suggest_section(["house rent", "deposit"]) == "NONE"
    assert suggest_section(["rent", "appliance"]) == "NONE"
    assert suggest_section(["rent", "furniture"]) == "NONE"


def test_80d_wins_over_80c_when_they_appear_in_different_texts() -> None:
    assert suggest_section(["PPF deposit", "star health"]) == "80D"


def test_section_order_is_80d_then_80ccd_then_80c_then_hra() -> None:
    assert suggest_section(["house rent", "PPF", "NPS contribution"]) == "80CCD"
    assert suggest_section(["house rent", "PPF"]) == "80C"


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


def entry_of(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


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


def test_expense_is_tagged_from_its_clean_description_alone(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    tx = record(ledger, accounts, dining, "k1", description="UPI/4471/payment", clean_description="PPF")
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


def test_emi_interest_row_naming_a_life_insurer_stays_none(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    card = chart.create_account(
        conn, name="Card", account_class="LIABILITY", account_subtype="CREDIT_CARD", credit_limit_minor=10**7
    )
    tx = card_emi.post_emi_row(
        conn,
        ledger,
        card_id=card,
        kind=card_emi.EMI_INTEREST,
        amount_minor=4_000,
        tx_date=DAY,
        key="emi1",
        meta={"description": "EMI INTEREST HDFC LIFE"},
    )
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


def test_reversal_row_takes_only_the_category_default(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    # A reversal row (SUPERSEDED) takes its category's default section and is never text-tagged.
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


def test_reversing_an_expense_in_a_rent_category_gives_a_none_reversal_row(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    rent = make_category(conn, "Rent")
    original = record(ledger, accounts, rent, "k1", description="March")
    assert tax_of(conn, original) == "HRA"
    reversal = ledger.reverse_entry(
        journal_entry_id=entry_of(conn, original), entry_date=DAY, idempotency_key="r1"
    )
    assert tax_of(conn, reversal) == "NONE"


def test_reversed_auto_tagged_expense_is_absent_from_totals_and_items(
    conn: sqlite3.Connection, ledger: LedgerService, accounts: tuple[str, str]
) -> None:
    dining = make_category(conn, "Dining")
    tx = record(ledger, accounts, dining, "k1", description="PPF deposit")
    assert plan_queries.tax_section_totals(conn, YEAR_START, YEAR_END) == [
        {"tax_section": "80C", "total_minor": 50_000, "transaction_count": 1}
    ]
    ledger.reverse_entry(journal_entry_id=entry_of(conn, tx), entry_date=DAY, idempotency_key="r1")
    assert plan_queries.tax_section_totals(conn, YEAR_START, YEAR_END) == []
    assert plan_queries.tax_items(conn, YEAR_START, YEAR_END) == []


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
