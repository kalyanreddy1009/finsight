"""Credit-card EMI conversions: no invented income, principal is not an expense, fees are."""

import pytest

from app.database import seed
from app.finance import chart
from app.ingestion import card_emi
from app.ingestion.pipeline import InvalidRowUpdateError, update_row
from tests.ingestion_fakes import InMemoryDocumentStore
from tests.test_transfer_matching import (
    assert_clean,
    balance,
    card_stage,
    commit,
    day,
    make_acct,
    rows_of,
    stage,
    totals,
)

PURCHASE = 3_000_000
EMI_ACCOUNT_NAME = "HDFC Card EMI"


@pytest.fixture
def store():
    return InMemoryDocumentStore()


@pytest.fixture
def card(conn):
    return make_acct(conn, "HDFC Card", "CREDIT_CARD", "XXXX1111")


def emi_account(conn):
    return conn.execute("SELECT * FROM accounts WHERE name = ?", (EMI_ACCOUNT_NAME,)).fetchone()


def convert(conn, store, card):
    rows = [(day(2), "IKEA PURCHASE", PURCHASE, 0), (day(4), "EMI CONVERSION IKEA", 0, PURCHASE)]
    result = card_stage(conn, store, card, rows, owed_open=0, owed_close=0)
    commit(conn, result.statement_id)
    return result


# ------------------------------------------------------------ classification


@pytest.mark.parametrize(
    ("text", "direction", "kind"),
    [
        ("EMI CONVERSION IKEA", "CREDIT", "CONVERSION"),
        ("txn converted to emi", "CREDIT", "CONVERSION"),
        ("LOAN ON CARD BOOKED", "CREDIT", "CONVERSION"),
        ("EMI PRINCIPAL 1/3", "DEBIT", "PRINCIPAL"),
        ("EMI AMT 1/3", "DEBIT", "PRINCIPAL"),
        ("EMI INTEREST 1/3", "DEBIT", "INTEREST"),
        ("INTEREST CHARGED", "DEBIT", "INTEREST"),
        ("PROCESSING FEE", "DEBIT", "FEE"),
        ("IGST GST", "DEBIT", "FEE"),
    ],
)
def test_emi_keywords_classify_when_the_direction_fits(text, direction, kind):
    assert card_emi.classify_text(text, direction).kind == kind


@pytest.mark.parametrize(
    ("text", "direction"),
    [
        ("EMI CONVERSION IKEA", "DEBIT"),  # a conversion is a credit
        ("INTEREST WAIVED", "CREDIT"),  # never auto-booked as income
        ("EMI AMT PRINCIPAL INTEREST", "DEBIT"),  # mixed signals
        ("EMI PRINCIPAL REVERSAL", "CREDIT"),
    ],
)
def test_ambiguous_emi_rows_have_a_hint_and_no_kind(text, direction):
    emi = card_emi.classify_text(text, direction)
    assert emi.kind is None and emi.ambiguous and emi.hint


def test_plain_purchases_are_not_emi_rows():
    assert card_emi.classify_text("AMAZON PURCHASE", "DEBIT") == card_emi.EmiClass(None, None)


# ------------------------------------------------------------------ booking


def test_conversion_credit_books_no_income_and_moves_the_debt(conn, store, card):
    result = convert(conn, store, card)
    purchase_row, conversion_row = rows_of(conn, result.statement_id)
    assert (purchase_row["emi_kind"], conversion_row["emi_kind"]) == (None, "CONVERSION")
    assert totals(conn) == (PURCHASE, 0)  # the purchase is the only expense; no income at all
    emi = emi_account(conn)
    assert (emi["account_class"], emi["account_subtype"]) == ("LIABILITY", "LOAN_PERSONAL")
    assert balance(conn, emi["id"]) == -PURCHASE  # the EMI loan owes the purchase
    assert balance(conn, card) == 0  # the card no longer does
    assert_clean(conn)


def test_instalments_book_principal_as_a_transfer_and_interest_and_fees_as_expenses(conn, store, card):
    convert(conn, store, card)
    rows = [
        (day(10), "EMI PRINCIPAL 1/3", 1_000_000, 0),
        (day(10), "EMI INTEREST 1/3", 45_000, 0),
        (day(10), "PROCESSING FEE", 50_000, 0),
        (day(10), "GST ON PROCESSING FEE", 9_000, 0),
    ]
    result = card_stage(conn, store, card, rows, owed_open=0, owed_close=1_104_000)
    kinds = [r["emi_kind"] for r in rows_of(conn, result.statement_id)]
    assert kinds == ["PRINCIPAL", "INTEREST", "FEE", "FEE"]
    assert result.auto_approved_count == 4
    commit(conn, result.statement_id)
    assert totals(conn) == (PURCHASE + 45_000 + 50_000 + 9_000, 0)  # principal is not an expense
    assert balance(conn, emi_account(conn)["id"]) == -(PURCHASE - 1_000_000)
    assert balance(conn, card) == -1_104_000
    assert_clean(conn)


def test_fees_use_an_existing_fees_category_when_there_is_one(conn, store, card):
    fees, _ = chart.create_category(conn, name="Fees & Interest", category_type="EXPENSE")
    assert card_emi.fees_category(conn) == (fees, True)
    result = card_stage(
        conn, store, card, [(day(10), "INTEREST CHARGED", 45_000, 0)], owed_open=0, owed_close=45_000
    )
    commit(conn, result.statement_id)
    category = conn.execute(
        "SELECT category_id FROM transactions WHERE transaction_type = 'EXPENSE'"
    ).fetchone()
    assert category[0] == fees


def test_fees_fall_back_to_uncategorised_when_no_fees_category_exists(conn, store, card):
    assert card_emi.fees_category(conn) == (seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID, False)


def test_emi_account_is_created_once_per_card(conn, store, card):
    convert(conn, store, card)
    again = card_emi.ensure_emi_account(conn, card)
    assert again == emi_account(conn)["id"]
    assert (
        conn.execute("SELECT COUNT(*) FROM accounts WHERE name = ?", (EMI_ACCOUNT_NAME,)).fetchone()[0] == 1
    )


# ---------------------------------------------------------------- ambiguity


def test_a_principal_instalment_without_a_conversion_goes_to_review(conn, store, card):
    result = card_stage(
        conn, store, card, [(day(10), "EMI PRINCIPAL 1/3", 1_000_000, 0)], owed_open=0, owed_close=1_000_000
    )
    (row,) = rows_of(conn, result.statement_id)
    assert row["emi_kind"] is None and row["row_status"] == "PENDING_REVIEW"
    assert "without a matching EMI conversion" in row["review_hint"]


def test_ambiguous_emi_rows_never_auto_book_income(conn, store, card):
    rows = [(day(10), "INTEREST WAIVED", 0, 20_000), (day(11), "EMI CONVERSION", 20_000, 0)]
    result = card_stage(conn, store, card, rows, owed_open=20_000, owed_close=20_000)
    waived, wrong_side = rows_of(conn, result.statement_id)
    assert (waived["row_status"], waived["emi_kind"]) == ("PENDING_REVIEW", None)
    assert (wrong_side["row_status"], wrong_side["emi_kind"]) == ("PENDING_REVIEW", None)
    assert waived["review_hint"] and wrong_side["review_hint"]
    assert result.auto_approved_count == 0


def test_user_can_settle_an_ambiguous_emi_row_through_the_review(conn, store, card):
    convert(conn, store, card)
    result = card_stage(
        conn,
        store,
        card,
        [(day(10), "EMI AMT PRINCIPAL INTEREST", 1_000_000, 0)],
        owed_open=0,
        owed_close=1_000_000,
    )
    (row,) = rows_of(conn, result.statement_id)
    assert row["emi_kind"] is None and row["row_status"] == "PENDING_REVIEW"
    update_row(conn, row["id"], emi_kind="PRINCIPAL")
    settled = rows_of(conn, result.statement_id)[0]
    assert (settled["emi_kind"], settled["row_status"]) == ("PRINCIPAL", "USER_APPROVED")
    commit(conn, result.statement_id)
    assert totals(conn) == (PURCHASE, 0)
    assert_clean(conn)


def test_emi_kind_must_fit_the_account_and_direction(conn, store, card):
    bank = make_acct(conn, "Bank")
    on_bank = stage(conn, store, bank, [(day(5), "SOMETHING", 1_000, 0)])
    on_card = card_stage(conn, store, card, [(day(5), "PURCHASE", 1_000, 0)], owed_open=0, owed_close=1_000)
    (bank_row,) = rows_of(conn, on_bank.statement_id)
    (card_row,) = rows_of(conn, on_card.statement_id)
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, bank_row["id"], emi_kind="FEE")
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, card_row["id"], emi_kind="CONVERSION")  # a debit cannot be a conversion credit
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, card_row["id"], emi_kind="FEE", transfer_decision="NOT_TRANSFER")


def test_bank_emi_rows_are_not_card_emi_rows(conn, store):
    bank = make_acct(conn, "Bank")
    result = stage(conn, store, bank, [(day(5), "EMI CONVERSION", 0, 1_000)])
    (row,) = rows_of(conn, result.statement_id)
    assert row["emi_kind"] is None


# ------------------------------------------------------- link by id (review fix 1 and 3)


def convert_again(conn, store, card):
    rows = [(day(6), "ZARA PURCHASE", PURCHASE, 0), (day(8), "EMI CONVERSION ZARA", 0, PURCHASE)]
    result = card_stage(conn, store, card, rows, owed_open=0, owed_close=0)
    commit(conn, result.statement_id)
    return result


def test_renaming_card_and_emi_account_keeps_the_same_emi_account(conn, store, card):
    convert(conn, store, card)
    emi_id = emi_account(conn)["id"]
    conn.execute("UPDATE accounts SET name = 'Renamed Card' WHERE id = ?", (card,))
    conn.execute("UPDATE accounts SET name = 'Loan Renamed' WHERE id = ?", (emi_id,))
    assert card_emi.find_emi_account(conn, card) == emi_id
    assert card_emi.ensure_emi_account(conn, card) == emi_id
    assert card_emi.emi_owed_minor(conn, emi_id) == PURCHASE
    convert_again(conn, store, card)
    assert balance(conn, emi_id) == -2 * PURCHASE
    count = conn.execute("SELECT COUNT(*) FROM accounts WHERE emi_card_id = ?", (card,)).fetchone()[0]
    assert count == 1
    assert_clean(conn)


def test_ensure_reopens_a_closed_emi_account_so_the_next_conversion_commits(conn, store, card):
    convert(conn, store, card)
    emi_id = emi_account(conn)["id"]
    conn.execute("UPDATE accounts SET is_active = 0 WHERE id = ?", (emi_id,))
    before = conn.execute("SELECT version FROM accounts WHERE id = ?", (emi_id,)).fetchone()[0]
    assert card_emi.ensure_emi_account(conn, card) == emi_id
    reopened = conn.execute(
        "SELECT is_active, version, updated_at FROM accounts WHERE id = ?", (emi_id,)
    ).fetchone()
    assert reopened["is_active"] == 1
    assert reopened["version"] == before + 1
    assert reopened["updated_at"] is not None
    convert_again(conn, store, card)
    assert balance(conn, emi_id) == -2 * PURCHASE
    assert_clean(conn)
