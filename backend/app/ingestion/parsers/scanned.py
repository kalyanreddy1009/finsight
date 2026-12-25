"""Reads the pages of a scanned statement and refuses any that do not add up.

Recognition can misread or miss text, so every check that a printed statement allows must hold, and
nothing visible below the column header may be left unread.
"""

from collections.abc import Sequence
from dataclasses import replace

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.parsers.header import find_header
from app.ingestion.parsers.layout import BankLayout
from app.ingestion.parsers.pdf_table import BankPdfParser
from app.ingestion.pdf_text import PdfPage

_UNREADABLE = "PDF_SCAN_UNREADABLE"


def _bank_parser(pages: Sequence[PdfPage]) -> BankPdfParser:
    if pages:
        for parser in BANK_PDF_PARSERS:
            if isinstance(parser, BankPdfParser) and parser.recognises(pages[0]):
                return parser
    raise StatementParseError(f"{_UNREADABLE}: the scan does not show a statement layout that can be read")


def _check_nothing_unread(pages: Sequence[PdfPage], layout: BankLayout) -> None:
    """Logos and stamps above the table do no harm; anything below its header may be a lost row."""
    for page in pages:
        header = find_header(page, layout.columns)
        top = header.bottom if header else 0.0
        if any(height > top for height in page.unread):
            raise StatementParseError(f"{_UNREADABLE}: page {page.number} has text that could not be read")


def _check_preamble(page: PdfPage, layout: BankLayout) -> None:
    """Without the printed period and opening balance, the first row and the dates go unchecked."""
    header = find_header(page, layout.columns)
    lines = page.lines[: header.first_line] if header else ()
    text = "\n".join(" ".join(word.text for word in line.words) for line in lines)
    expected = [*layout.period_patterns, *([layout.opening_pattern] if layout.opening_pattern else [])]
    if not all(pattern.search(text) for pattern in expected):
        raise StatementParseError(f"{_UNREADABLE}: the period or opening balance could not be read")


def _check_rows(parsed: ParsedStatement) -> None:
    """Each row must follow from the one before it, and the last must give the closing balance."""
    balance = parsed.opening_balance_minor
    latest = parsed.rows[0].tx_date
    for row in parsed.rows:
        where = f"page {row.page_number} row {row.row_index + 1}"
        balance += row.credit_minor - row.debit_minor
        if row.stated_running_balance_minor != balance:
            raise StatementParseError(f"PDF_SCAN_MISMATCH: {where} does not add up with the running balance")
        if row.tx_date < latest:
            raise StatementParseError(f"PDF_SCAN_DATE_ORDER: {where} has a date that is out of order")
        latest = row.tx_date
    if balance != parsed.closing_balance_minor:
        raise StatementParseError("PDF_SCAN_MISMATCH: the closing balance does not match the last row")


def parse_scanned_pages(pages: Sequence[PdfPage]) -> ParsedStatement:
    parser = _bank_parser(pages)
    _check_nothing_unread(pages, parser.layout)
    _check_preamble(pages[0], parser.layout)
    parsed = parser.parse_pages(pages)
    _check_rows(parsed)
    return replace(parsed, from_scan=True)
