"""Checks the synthetic statement PDF generator against docs/STATEMENT_LAYOUTS.md."""

from datetime import date

import fitz
import pytest

from tests.statement_pdfs import (
    StatementSpec,
    TxRow,
    balances,
    format_inr,
    make_statement_pdf,
    sample_rows,
)

START = date(2026, 1, 1)
END = date(2026, 1, 31)

BANK_TEXT = {
    "SBI": ("State Bank of India", "SBIN0", ["Txn Date", "Value Date", "Description", "Ref No./Cheque No."]),
    "HDFC": ("HDFC BANK", "HDFC0", ["Date", "Narration", "Chq./Ref.No.", "Value Dt"]),
    "ICICI": ("ICICI Bank", "ICIC0", ["S No.", "Value Date", "Transaction Date", "Transaction Remarks"]),
    "AXIS": ("AXIS BANK", "UTIB0", ["Tran Date", "Chq No", "Particulars", "Init. Br"]),
}

# Amount columns as documented: (left edge, right edge) in points.
AMOUNT_COLUMNS = {
    "SBI": {"debit": (370, 430), "credit": (435, 495), "balance": (500, 565)},
    "HDFC": {"debit": (375, 440), "credit": (445, 505), "balance": (510, 575)},
    "ICICI": {"debit": (370, 430), "credit": (435, 495), "balance": (500, 570)},
    "AXIS": {"debit": (335, 400), "credit": (405, 470), "balance": (475, 540)},
}

DISTINCT_ROWS = (
    TxRow(date(2026, 1, 5), "ALPHA", debit_minor=1_234_500),
    TxRow(date(2026, 1, 9), "BRAVO", credit_minor=2_345_600),
    TxRow(date(2026, 1, 20), "CHARLIE", debit_minor=345_600),
)


Word = tuple[float, float, float, float, str]


def _spec(
    bank: str,
    rows: tuple[TxRow, ...] = DISTINCT_ROWS,
    *,
    opening_minor: int = 5_000_000,
    swap_debit_credit: bool = False,
    skip_row: int | None = None,
) -> StatementSpec:
    return StatementSpec(
        bank=bank,
        rows=rows,
        opening_minor=opening_minor,
        start=START,
        end=END,
        swap_debit_credit=swap_debit_credit,
        skip_row=skip_row,
    )


def _open(pdf: bytes) -> fitz.Document:
    return fitz.open(stream=pdf, filetype="pdf")


def _page_text(pdf: bytes, index: int = 0) -> str:
    with _open(pdf) as doc:
        return doc[index].get_text()


def _words(pdf: bytes, index: int = 0) -> list[Word]:
    with _open(pdf) as doc:
        return [(w[0], w[1], w[2], w[3], w[4]) for w in doc[index].get_text("words")]


def _inside(word: Word, left: float, right: float) -> bool:
    return left - 0.01 <= word[0] and word[2] <= right + 0.01


def test_format_inr_groups_indian_style_with_two_decimals() -> None:
    assert format_inr(12_000_000) == "1,20,000.00"
    assert format_inr(5) == "0.05"
    assert format_inr(100_000) == "1,000.00"
    assert format_inr(0) == "0.00"
    assert format_inr(1_000_000_000) == "1,00,00,000.00"
    assert format_inr(-125_000) == "-1,250.00"


def test_balances_are_running_totals_after_each_row() -> None:
    spec = _spec("SBI")

    result = balances(spec)

    assert result == [3_765_500, 6_111_100, 5_765_500]


@pytest.mark.parametrize("bank", ["SBI", "HDFC", "ICICI", "AXIS"])
def test_page_one_has_bank_name_ifsc_prefix_and_every_header(bank: str) -> None:
    name, prefix, headers = BANK_TEXT[bank]
    spec = _spec(bank)

    text = _page_text(make_statement_pdf(spec))

    assert name in text
    assert prefix in text
    for header in headers:
        assert header in text
    assert "ASHA TEST" in text
    assert "001201512345" in text


@pytest.mark.parametrize("bank", ["SBI", "HDFC", "ICICI", "AXIS"])
def test_long_statement_has_several_pages_and_correct_page_numbers(bank: str) -> None:
    spec = _spec(bank, rows=sample_rows(120, START), opening_minor=1_000_000)

    with _open(make_statement_pdf(spec)) as doc:
        count = doc.page_count
        first = doc[0].get_text()
        last = doc[count - 1].get_text()

    assert count >= 3
    assert f"Page 1 of {count}" in first
    assert f"Page {count} of {count}" in last


@pytest.mark.parametrize(
    ("bank", "repeats"),
    [("SBI", True), ("HDFC", True), ("ICICI", False), ("AXIS", True)],
)
def test_header_repeats_only_for_banks_that_repeat_it(bank: str, repeats: bool) -> None:
    spec = _spec(bank, rows=sample_rows(120, START), opening_minor=1_000_000)
    header = BANK_TEXT[bank][2][2]

    with _open(make_statement_pdf(spec)) as doc:
        second = doc[1].get_text()

    assert (header in second) is repeats


@pytest.mark.parametrize("bank", ["SBI", "HDFC", "ICICI", "AXIS"])
def test_amount_words_sit_inside_their_documented_columns(bank: str) -> None:
    spec = _spec(bank)
    words = _words(make_statement_pdf(spec))
    bounds = AMOUNT_COLUMNS[bank]
    expected = {
        "debit": format_inr(1_234_500),
        "credit": format_inr(2_345_600),
    }
    running = balances(spec)

    # The top-most match is the table row; totals and summary lines repeat the amount lower down.
    for key, text in expected.items():
        first = min((w for w in words if w[4] == text), key=lambda w: w[1])
        assert _inside(first, *bounds[key]), f"{bank} {key} amount {text} is outside its column"
    balance_word = min((w for w in words if w[4] == format_inr(running[0])), key=lambda w: w[1])
    assert _inside(balance_word, *bounds["balance"])


def test_icici_prints_rows_newest_first() -> None:
    words = _words(make_statement_pdf(_spec("ICICI")))

    newest = next(w for w in words if w[4] == "CHARLIE")
    oldest = next(w for w in words if w[4] == "ALPHA")

    assert newest[1] < oldest[1]


def test_swap_prints_credit_under_the_debit_slot_with_headers() -> None:
    words = _words(make_statement_pdf(_spec("SBI", swap_debit_credit=True)))

    credit_header = next(w for w in words if w[4] == "Credit")
    debit_header = next(w for w in words if w[4] == "Debit")
    credit_amount = next(w for w in words if w[4] == format_inr(2_345_600))

    assert _inside(credit_header, 370, 430)
    assert _inside(debit_header, 435, 495)
    assert _inside(credit_amount, 370, 430)


def test_skip_row_drops_the_row_but_keeps_its_balance_in_later_rows() -> None:
    spec = _spec("SBI", skip_row=1)

    text = _page_text(make_statement_pdf(spec))

    assert "BRAVO" not in text
    assert "ALPHA" in text
    assert format_inr(balances(spec)[2]) in text


def test_password_encrypts_the_file() -> None:
    spec = StatementSpec(
        bank="HDFC",
        rows=DISTINCT_ROWS,
        opening_minor=5_000_000,
        start=START,
        end=END,
        password="secret-pw",
    )

    pdf = make_statement_pdf(spec)

    with fitz.open(stream=pdf, filetype="pdf") as doc:
        assert doc.needs_pass
        assert doc.authenticate("wrong") == 0
        assert doc.authenticate("secret-pw") != 0
        assert "HDFC BANK" in doc[0].get_text()


@pytest.mark.parametrize(
    ("style", "expected"),
    [("Dr", "1,250.00Dr"), (" Dr", "1,250.00 Dr"), ("-", "-1,250.00")],
)
def test_negative_balance_uses_the_requested_style(style: str, expected: str) -> None:
    spec = StatementSpec(
        bank="AXIS",
        rows=(TxRow(date(2026, 1, 5), "OVERDRAW", debit_minor=125_000),),
        opening_minor=0,
        start=START,
        end=END,
        negative_style=style,
    )

    text = _page_text(make_statement_pdf(spec))

    assert expected in text


def test_same_spec_gives_the_same_page_text() -> None:
    spec = _spec("ICICI", rows=sample_rows(40, START))

    first = _page_text(make_statement_pdf(spec))
    second = _page_text(make_statement_pdf(spec))

    assert first == second


def test_sample_rows_are_deterministic_ordered_and_mixed() -> None:
    rows = sample_rows(60, START)

    assert rows == sample_rows(60, START)
    dates = [row.tx_date for row in rows]
    assert dates == sorted(dates)
    assert all(0 <= (day - START).days <= 28 for day in dates)
    assert all((row.debit_minor > 0) != (row.credit_minor > 0) for row in rows)
    assert any(row.debit_minor for row in rows) and any(row.credit_minor for row in rows)


def test_unknown_bank_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown bank"):
        make_statement_pdf(_spec("NOPE"))


def test_row_with_both_amounts_is_rejected() -> None:
    bad = (TxRow(date(2026, 1, 5), "BOTH", debit_minor=100, credit_minor=100),)

    with pytest.raises(ValueError, match="exactly one"):
        make_statement_pdf(_spec("SBI", rows=bad))


def test_row_with_no_amount_is_rejected() -> None:
    bad = (TxRow(date(2026, 1, 5), "NEITHER"),)

    with pytest.raises(ValueError, match="exactly one"):
        make_statement_pdf(_spec("SBI", rows=bad))
