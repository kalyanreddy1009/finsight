"""The table engine shared by every bank PDF parser, driven by a BankLayout."""

import re
from collections.abc import Sequence
from typing import NoReturn

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.parsers.header import Header, find_header
from app.ingestion.parsers.layout import BankLayout
from app.ingestion.parsers.row_reader import read_table
from app.ingestion.parsers.statement import assemble
from app.ingestion.pdf_text import PdfPage, extract_first_page, extract_pages

PDF_PREFIX = b"%PDF-"


def _preamble(page: PdfPage, header: Header) -> str:
    """The text above the table, one printed line per line."""
    return "\n".join(" ".join(w.text for w in line.words) for line in page.lines[: header.first_line])


def _recognise(page: PdfPage, layout: BankLayout) -> tuple[Header, str] | None:
    """The header and preamble when page 1 is this bank's layout; only the preamble names the bank."""
    header = find_header(page, layout.columns)
    if header is None:
        return None
    preamble = _preamble(page, header)
    identity = rf"\b{layout.ifsc_prefix}[A-Z0-9]{{6}}\b|\b{re.escape(layout.bank_name)}\b"
    return (header, preamble) if re.search(identity, preamble, re.IGNORECASE) else None


class BankPdfParser:
    name: str
    version = "1"
    layout: BankLayout

    def can_parse(self, content: bytes, filename: str) -> bool:
        if not content.startswith(PDF_PREFIX):
            return False
        try:
            page = extract_first_page(content)
        except StatementParseError:
            # UnrecognisedPdfParser raises the specific code for the user.
            return False
        return _recognise(page, self.layout) is not None

    def recognises(self, page: PdfPage) -> bool:
        return _recognise(page, self.layout) is not None

    def parse(self, content: bytes, filename: str) -> ParsedStatement:
        return self.parse_pages(extract_pages(content))

    def parse_pages(self, pages: Sequence[PdfPage]) -> ParsedStatement:
        recognised = _recognise(pages[0], self.layout)
        if recognised is None:
            raise StatementParseError("PDF_UNKNOWN_LAYOUT: this is not a recognised statement layout")
        header, preamble = recognised
        table = read_table(pages, self.layout, header)
        return assemble(self.name, self.version, self.layout, header, preamble, table)


class UnrecognisedPdfParser:
    """Last in line: tells the user why a PDF no bank parser accepted cannot be read."""

    name = "pdf_unknown"
    version = "1"

    def can_parse(self, content: bytes, filename: str) -> bool:
        return content.startswith(PDF_PREFIX)

    def parse(self, content: bytes, filename: str) -> NoReturn:
        extract_pages(content)
        raise StatementParseError("PDF_UNKNOWN_LAYOUT: this is not a recognised statement layout")
