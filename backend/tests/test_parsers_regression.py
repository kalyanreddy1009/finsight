"""Synthetic PDF corpus: statements drawn from known rows must come back as exactly those rows.

tests/statement_pdfs.py and the parsers were written separately from docs/STATEMENT_LAYOUTS.md, so a
misreading on either side fails here.
"""

import sqlite3
from dataclasses import replace
from datetime import date, timedelta

import fitz
import pytest

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.normalizer import IndianBankingNormalizer
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pipeline import get_review, ingest_statement
from tests.ingestion_fakes import InMemoryDocumentStore, make_account, verify_layout
from tests.statement_pdfs import StatementSpec, TxRow, balances, make_statement_pdf, sample_rows

BANKS = ("SBI", "HDFC", "ICICI", "AXIS")
PARSER_NAMES = {"SBI": "sbi_pdf", "HDFC": "hdfc_pdf", "ICICI": "icici_pdf", "AXIS": "axis_pdf"}
START, END = date(2026, 1, 1), date(2026, 1, 31)
FILENAME = "statement.pdf"


def _spec(bank: str, count: int = 25, seed: int = 1, **changes: object) -> StatementSpec:
    spec = StatementSpec(
        bank=bank, rows=sample_rows(count, START, seed), opening_minor=1_000_000, start=START, end=END
    )
    return replace(spec, **changes)


def _parse(content: bytes) -> ParsedStatement:
    parser = next(parser for parser in BANK_PDF_PARSERS if parser.can_parse(content, FILENAME))
    return parser.parse(content, FILENAME)


def _joined(text: str) -> str:
    # A word broken across lines comes back with a space inside it, so only the characters are compared.
    return "".join(text.split())


def _assert_same_rows(parsed: ParsedStatement, spec: StatementSpec) -> None:
    got = [
        (r.tx_date, _joined(r.raw_description), r.debit_minor, r.credit_minor, r.stated_running_balance_minor)
        for r in parsed.rows
    ]
    want = [
        (row.tx_date, _joined(row.description), row.debit_minor, row.credit_minor, balance)
        for row, balance in zip(spec.rows, balances(spec), strict=True)
    ]
    assert got == want
    assert [row.row_index for row in parsed.rows] == list(range(len(spec.rows)))


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize(("count", "seed"), [(1, 1), (2, 2), (25, 3), (60, 4), (61, 5), (62, 6), (150, 7)])
def test_every_row_comes_back_exactly(bank: str, count: int, seed: int) -> None:
    spec = _spec(bank, count, seed)

    parsed = _parse(make_statement_pdf(spec))

    _assert_same_rows(parsed, spec)
    assert parsed.parser_name == PARSER_NAMES[bank]
    assert (parsed.opening_balance_minor, parsed.closing_balance_minor) == (1_000_000, balances(spec)[-1])
    assert (parsed.statement_start_date, parsed.statement_end_date) == (START, END)
    assert parsed.account_number_masked == "XXXX2345"


@pytest.mark.parametrize("bank", BANKS)
def test_page_numbers_follow_the_file(bank: str) -> None:
    pages = [row.page_number for row in _parse(make_statement_pdf(_spec(bank, 150))).rows]

    assert set(pages) == set(range(1, max(pages) + 1))
    assert max(pages) > 1
    assert pages == sorted(pages, reverse=bank == "ICICI")


@pytest.mark.parametrize("bank", BANKS)
def test_swapped_amount_columns_are_read_by_their_headers(bank: str) -> None:
    spec = _spec(bank, swap_debit_credit=True)

    parsed = _parse(make_statement_pdf(spec))

    _assert_same_rows(parsed, spec)
    assert parsed.layout_fingerprint != _parse(make_statement_pdf(_spec(bank))).layout_fingerprint


@pytest.mark.parametrize("bank", BANKS)
def test_fingerprint_does_not_depend_on_the_rows(bank: str) -> None:
    first = _parse(make_statement_pdf(_spec(bank, 5, 1)))
    second = _parse(make_statement_pdf(_spec(bank, 90, 2, account_number="998877665544")))

    assert first.layout_fingerprint == second.layout_fingerprint


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize("style", ["Dr", " Dr", "-"])
def test_overdrawn_balances_are_negative(bank: str, style: str) -> None:
    rows = (TxRow(START, "RENT", debit_minor=12_000_050), TxRow(END, "SALARY", credit_minor=500))
    spec = _spec(bank, rows=rows, opening_minor=100, negative_style=style)

    _assert_same_rows(_parse(make_statement_pdf(spec)), spec)


@pytest.mark.parametrize("bank", BANKS)
def test_other_banks_dates_and_amounts_in_a_description_stay_text(bank: str) -> None:
    others = " ".join(("HDFC BANK", "ICIC0000007", "SBIN0001234", "AXIS BANK", "05/01/2026", "1,250.00"))
    rows = tuple(TxRow(START + timedelta(days=n), f"{others} NO {n}", debit_minor=100 + n) for n in range(6))
    spec = _spec(bank, rows=rows)

    parsed = _parse(make_statement_pdf(spec))

    _assert_same_rows(parsed, spec)
    assert parsed.parser_name == PARSER_NAMES[bank]


@pytest.mark.parametrize("bank", BANKS)
def test_rows_all_on_one_day_keep_their_order(bank: str) -> None:
    rows = tuple(TxRow(START, f"ROW {n}", debit_minor=n * 100) for n in range(1, 9))
    spec = _spec(bank, rows=rows)

    _assert_same_rows(_parse(make_statement_pdf(spec)), spec)


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize("skipped", [0, 12, 24])
def test_a_missing_row_never_reconciles(bank: str, skipped: int) -> None:
    if bank == "ICICI" and skipped in (0, 24):
        pytest.skip("ICICI prints no opening or closing balance, so a missing end row leaves no trace")
    if bank == "SBI" and skipped == 24:
        pytest.skip("SBI prints no closing balance, so a missing last row leaves no trace")
    content = make_statement_pdf(_spec(bank, skip_row=skipped))
    if bank in ("HDFC", "AXIS"):
        with pytest.raises(StatementParseError, match="^PDF_TOTALS_MISMATCH"):
            _parse(content)
        return

    parsed = _parse(content)
    result = IndianBankingNormalizer.normalize_and_verify_rows(
        "account", parsed.opening_balance_minor, parsed.closing_balance_minor, list(parsed.rows)
    )

    assert result.mismatches or not result.closing_balance_matches


@pytest.mark.parametrize("bank", BANKS)
def test_password_protected_statement_says_so(bank: str) -> None:
    with pytest.raises(StatementParseError, match="^PDF_PASSWORD_REQUIRED"):
        _parse(make_statement_pdf(_spec(bank, password="made-up")))


@pytest.mark.parametrize("bank", BANKS)
def test_statement_imports_with_every_balance_verified(conn: sqlite3.Connection, bank: str) -> None:
    result = ingest_statement(
        conn,
        account_id=make_account(conn),
        filename=FILENAME,
        content=make_statement_pdf(_spec(bank, 40)),
        statement_kind="BANK_PDF",
        parsers=BANK_PDF_PARSERS,
        document_store=InMemoryDocumentStore(),
        verify_layout=verify_layout,
    )

    assert (result.row_count, result.mismatch_count, result.reconciliation_diff_minor) == (40, 0, 0)
    assert all(row["balance_verified"] for row in get_review(conn, result.statement_id).rows)


def _short_rows(count: int) -> tuple[TxRow, ...]:
    return tuple(
        TxRow(START + timedelta(days=n * 28 // count), f"ROW {n}", debit_minor=100 + n) for n in range(count)
    )


@pytest.mark.parametrize("bank", BANKS)
def test_a_page_of_rows_replaced_by_an_image_is_refused(bank: str) -> None:
    doc = fitz.open(stream=make_statement_pdf(_spec(bank, rows=_short_rows(150))), filetype="pdf")
    assert doc.page_count == 3
    doc.delete_page(2)
    page = doc.new_page(width=595, height=842)
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
    pixmap.clear_with(200)
    page.insert_image(fitz.Rect(30, 40, 565, 770), pixmap=pixmap, keep_proportion=False)
    footer = ["Page 3 of 3", "This is a computer generated statement. All names and numbers are synthetic."]
    if bank == "HDFC":
        footer += ["HDFC BANK LIMITED", "*Closing balance includes funds earmarked for hold"]
    for index, text in enumerate(footer):
        page.insert_text((30, 792 + 11 * index), text, fontsize=7)

    with pytest.raises(StatementParseError, match="^PDF_SCANNED: page 3"):
        _parse(doc.tobytes())
