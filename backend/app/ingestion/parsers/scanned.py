"""Reads the pages of a scanned statement and refuses any that do not add up.

Recognition can misread a digit, so every row must carry the running balance printed beside it.
"""

from collections.abc import Sequence
from dataclasses import replace

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.parsers.pdf_table import BankPdfParser
from app.ingestion.pdf_text import PdfPage

_UNREADABLE = "PDF_SCAN_UNREADABLE: the scan does not show a statement layout that can be read"


def _bank_parser(pages: Sequence[PdfPage]) -> BankPdfParser:
    if pages:
        for parser in BANK_PDF_PARSERS:
            if isinstance(parser, BankPdfParser) and parser.recognises(pages[0]):
                return parser
    raise StatementParseError(_UNREADABLE)


def _check_running_balance(parsed: ParsedStatement) -> None:
    """Each row must follow from the one before it, and the last must give the closing balance."""
    balance = parsed.opening_balance_minor
    for row in parsed.rows:
        balance += row.credit_minor - row.debit_minor
        if row.stated_running_balance_minor != balance:
            raise StatementParseError(
                f"PDF_SCAN_MISMATCH: page {row.page_number} row {row.row_index + 1} "
                "does not add up with the running balance"
            )
    if balance != parsed.closing_balance_minor:
        raise StatementParseError("PDF_SCAN_MISMATCH: the closing balance does not match the last row")


def parse_scanned_pages(pages: Sequence[PdfPage]) -> ParsedStatement:
    parsed = _bank_parser(pages).parse_pages(pages)
    _check_running_balance(parsed)
    return replace(parsed, from_scan=True)
