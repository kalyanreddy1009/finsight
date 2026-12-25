"""Scanned statements: the running balance must hold on every row, or the scan is refused.

The end-to-end tests start real processes and recognise real scans, so there are only two of them.
"""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from functools import cache

import anyio
import fitz
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.parsers.hdfc_parser import HdfcPdfParser
from app.ingestion.parsers.header import find_header
from app.ingestion.parsers.pdf_table import BankPdfParser
from app.ingestion.parsers.scanned import parse_scanned_pages
from app.ingestion.pdf_protocol import ReadRequest, ReadResult
from app.ingestion.pdf_reader import PdfReader
from app.ingestion.pdf_text import PdfPage, TextLine, Word, extract_pages
from tests.scanned_pdfs import locked, scan_of
from tests.statement_pdfs import StatementSpec, format_inr, make_statement_pdf, sample_rows

START, END = date(2026, 1, 1), date(2026, 1, 31)
PASSWORD = "Statement-Pass 2026"
BANKS = ("SBI", "HDFC", "ICICI", "AXIS")
AMOUNT = re.compile(r"\d{1,3}(,\d{2,3})*\.\d{2}(Dr)?")


def _spec(bank: str, rows: int = 6, password: str | None = None) -> StatementSpec:
    return StatementSpec(
        bank=bank,
        rows=sample_rows(rows, START, seed=3),
        opening_minor=1_000_000,
        start=START,
        end=END,
        password=password,
    )


@cache
def _pdf(bank: str = "HDFC", rows: int = 6) -> bytes:
    return make_statement_pdf(_spec(bank, rows))


def _text_rows(bank: str) -> tuple:
    parsed = next(p for p in BANK_PDF_PARSERS if p.name.startswith(bank.lower()))
    return parsed.parse(_pdf(bank), "statement.pdf").rows


def _misread(pages: tuple[PdfPage, ...], which: int) -> tuple[PdfPage, ...]:
    """The pages with one amount misread in the first digit, as recognition can misread a digit."""
    spots = [
        (p, li, w)
        for p, page in enumerate(pages)
        for li, line in enumerate(page.lines)
        for w, word in enumerate(line.words)
        if AMOUNT.fullmatch(word.text)
    ]
    p, li, w = spots[which]
    word = pages[p].lines[li].words[w]
    text = re.sub(r"\d", lambda m: str((int(m[0]) + 1) % 10), word.text, count=1)
    changed = list(pages)
    lines = list(pages[p].lines)
    words = list(lines[li].words)
    words[w] = replace(word, text=text)
    lines[li] = replace(lines[li], words=tuple(words))
    changed[p] = replace(pages[p], lines=tuple(lines))
    return tuple(changed)


@pytest.mark.parametrize("bank", BANKS)
def test_a_scan_of_each_bank_gives_the_same_rows_marked_as_scanned(bank: str) -> None:
    parsed = parse_scanned_pages(extract_pages(_pdf(bank)))

    assert parsed.from_scan is True
    assert parsed.rows == _text_rows(bank)


def test_a_misread_amount_is_refused() -> None:
    pages = _misread(extract_pages(_pdf("HDFC")), which=5)

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).split(":")[0] in {"PDF_SCAN_MISMATCH", "PDF_TOTALS_MISMATCH"}


def test_a_page_that_is_no_bank_statement_is_refused() -> None:
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((50, 80), "A letter about nothing in particular, paid 12.50 today", fontsize=11)
        pages = extract_pages(doc.tobytes())
    finally:
        doc.close()

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def _read(request: ReadRequest) -> ReadResult:
    return anyio.run(PdfReader().read, request)


def _expected_rows(spec: StatementSpec) -> list[tuple[date, int, int]]:
    return [(row.tx_date, row.debit_minor, row.credit_minor) for row in spec.rows]


def _actual_rows(result: ReadResult) -> list[tuple[date, int, int]]:
    return [(row.tx_date, row.debit_minor, row.credit_minor) for row in result.parsed.rows]


def test_a_tilted_and_noisy_hdfc_scan_is_read_end_to_end() -> None:
    spec = _spec("HDFC")
    scan = scan_of(make_statement_pdf(spec), tilt=0.6, noise=8)

    result = _read(ReadRequest(scan, "scan.pdf", None, False))

    assert result.was_locked is False
    assert result.parsed.from_scan is True
    assert _actual_rows(result) == _expected_rows(spec)


def test_a_locked_sbi_scan_opens_with_the_password_and_is_read_end_to_end() -> None:
    spec = _spec("SBI")
    scan = locked(scan_of(make_statement_pdf(spec)), PASSWORD)

    result = _read(ReadRequest(scan, "scan.pdf", PASSWORD, False))

    assert result.was_locked is True
    assert result.parsed.from_scan is True
    assert _actual_rows(result) == _expected_rows(spec)


def _rewrite_line(pages: tuple[PdfPage, ...], contains: str, rewrite: Callable[[list[Word]], list[Word]]):
    """The pages with the first line on page 1 that holds ``contains`` rewritten; no such line is a bug."""
    first = pages[0]
    for number, line in enumerate(first.lines):
        if contains.lower() in " ".join(w.text for w in line.words).lower():
            lines = list(first.lines)
            lines[number] = TextLine(tuple(rewrite(list(line.words))))
            return (replace(first, lines=tuple(lines)), *pages[1:])
    raise AssertionError(f"no line holds {contains!r}")


def _misread_text(pages: tuple[PdfPage, ...], text: str) -> tuple[PdfPage, ...]:
    """The pages with the first word equal to ``text`` misread in its first digit."""
    for number, page in enumerate(pages):
        for li, line in enumerate(page.lines):
            for wi, word in enumerate(line.words):
                if word.text == text:
                    bumped = re.sub(r"\d", lambda m: str((int(m[0]) + 1) % 10), text, count=1)
                    words = list(line.words)
                    words[wi] = replace(word, text=bumped)
                    lines = list(page.lines)
                    lines[li] = TextLine(tuple(words))
                    changed = list(pages)
                    changed[number] = replace(page, lines=tuple(lines))
                    return tuple(changed)
    raise AssertionError(f"no word {text!r}")


def _header_bottom(page: PdfPage, parser: BankPdfParser) -> float:
    return find_header(page, parser.layout.columns).bottom


def test_unread_text_below_the_table_header_is_refused() -> None:
    pages = extract_pages(_pdf("HDFC"))
    below = _header_bottom(pages[0], HdfcPdfParser()) + 5
    pages = (replace(pages[0], unread=(below,)), *pages[1:])

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def test_unread_text_above_the_table_header_is_accepted() -> None:
    pages = extract_pages(_pdf("HDFC"))
    pages = (replace(pages[0], unread=(1.0,)), *pages[1:])

    assert parse_scanned_pages(pages).rows == _text_rows("HDFC")


def test_unread_text_on_a_page_without_a_header_is_refused() -> None:
    pages = extract_pages(_pdf("ICICI", rows=70))
    assert len(pages) >= 2
    pages = (pages[0], replace(pages[1], unread=(5.0,)), *pages[2:])

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def test_a_misread_balance_label_is_refused_with_a_misread_first_amount() -> None:
    pages = extract_pages(_pdf("SBI"))

    def drop_as_on(words: list[Word]) -> list[Word]:
        index = next(i for i, word in enumerate(words) if word.text == "Balance")
        merged = replace(words[index], text="Balanceason")
        return [*words[:index], merged, *words[index + 3 :]]

    pages = _rewrite_line(pages, "balance as on", drop_as_on)
    pages = _misread_text(
        pages, format_inr(_spec("SBI").rows[0].debit_minor or _spec("SBI").rows[0].credit_minor)
    )

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def test_a_misread_period_label_is_refused() -> None:
    pages = _rewrite_line(
        extract_pages(_pdf("HDFC")),
        "statement from",
        lambda words: [replace(w, text="frorn") if w.text.lower() == "from" else w for w in words],
    )

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


@pytest.mark.parametrize("bank", ["HDFC", "SBI"])
def test_a_date_later_than_the_next_row_is_refused(bank: str) -> None:
    rows = list(_spec(bank).rows)
    rows[2], rows[3] = replace(rows[2], tx_date=rows[3].tx_date), replace(rows[3], tx_date=rows[2].tx_date)
    spec = replace(_spec(bank), rows=tuple(rows))

    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(extract_pages(make_statement_pdf(spec)))

    assert str(refused.value).startswith("PDF_SCAN_DATE_ORDER: ")


@pytest.mark.parametrize("bank", BANKS)
@pytest.mark.parametrize("index", range(6))
def test_a_misread_amount_on_any_row_is_refused(bank: str, index: int) -> None:
    row = _spec(bank).rows[index]
    amount = row.debit_minor or row.credit_minor
    pages = _misread_text(extract_pages(_pdf(bank)), format_inr(amount))

    if bank == "ICICI" and index == 0:
        # Known limit: ICICI prints no opening balance, so the oldest row sets its own opening figure.
        # A misread there keeps the running balance consistent and is not caught by this check.
        parsed = parse_scanned_pages(pages)
        assert parsed.opening_balance_minor != _spec(bank).opening_minor
        return
    with pytest.raises(StatementParseError) as refused:
        parse_scanned_pages(pages)

    assert str(refused.value).split(":")[0] in {"PDF_SCAN_MISMATCH", "PDF_TOTALS_MISMATCH"}
