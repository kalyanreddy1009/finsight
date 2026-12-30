"""Reads a CAS from its text layer. Runs only in the PDF worker process."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from app.ingestion.base_parser import StatementParseError
from app.ingestion.cas import layout
from app.ingestion.cas.errors import does_not_add_up, refusal, unknown_line, unreadable
from app.ingestion.cas.flows import RawRow, read_flows
from app.ingestion.cas.models import CasScheme, CasStatement
from app.ingestion.cas.values import MICRO_PLACES, NUMBER_RE, parse_date, scaled
from app.ingestion.pdf_text import TextLine, extract_pages

MAX_SCHEMES = 500
_COLUMNS = 4
# How far a wrapped description may start from the description above it, in points.
_WRAP_SLACK = 3.0
# A closing line is printed on one line or a few.
_CLOSING_LINES = 4
_DEPOSITORY = ("national securities depository", "central depository services", "nsdl", "cdsl")


def _check_kind(text: str) -> None:
    """Refuses everything but a detailed CAS."""
    if "consolidated account statement" in text and "opening unit balance" in text:
        return
    if any(word in text for word in _DEPOSITORY):
        message = "demat account statements from NSDL or CDSL are not supported"
        raise refusal("CAS_DEMAT_NOT_SUPPORTED", message)
    summary = "consolidated account" in text and "folio" in text and "market value" in text
    if "consolidated account summary" in text or summary:
        message = "this is a summary without transactions; ask for the detailed statement"
        raise refusal("CAS_SUMMARY_ONLY", message)
    raise refusal("CAS_NOT_A_CAS", "this is not a CAMS or KFintech consolidated account statement")


def _cells(words: list[str]) -> int:
    """How many number columns end the line."""
    count = 0
    while count < len(words) and NUMBER_RE.fullmatch(words[-1 - count]):
        count += 1
    return count


@dataclass
class _Block:
    """One scheme while it is being read."""

    name: str
    isin: str | None
    folio: str
    opening: int
    rows: list[RawRow] = field(default_factory=list)
    closing: list[str] = field(default_factory=list)
    wrap_x: float | None = None  # where a wrapped description of the last row would start

    def add_line(self, line: TextLine, text: str, period_end: date) -> None:
        dated = layout.DATED_RE.match(text)
        words = [word.text for word in line.words]
        if dated:
            self._add_row(line, words, parse_date(dated[1]))
            return
        wraps = self.wrap_x is not None and abs(line.words[0].x0 - self.wrap_x) <= _WRAP_SLACK
        self.wrap_x = None
        if wraps and not any(NUMBER_RE.fullmatch(word) for word in words):
            last = self.rows[-1]
            self.rows[-1] = RawRow(last.on, f"{last.text} {text}", last.cells)
        elif any(NUMBER_RE.fullmatch(word) for word in words):
            raise unknown_line(self.name, self.rows[-1].on if self.rows else period_end)

    def _add_row(self, line: TextLine, words: list[str], on: date) -> None:
        count = _cells(words[1:])
        if count in (2, 3):
            raise unknown_line(self.name, on)
        count = min(count, _COLUMNS)
        cells = tuple(words[len(words) - count :])
        self.rows.append(RawRow(on, " ".join(words[1 : len(words) - count]), cells))
        self.wrap_x = line.words[1].x0 if len(line.words) > 1 else None

    def scheme(self) -> CasScheme:
        closing = layout.read_closing(" ".join(self.closing), self.name)
        flows, reversed_flows, balance = read_flows(self.rows, self.opening, self.name)
        if balance != closing.units_micro:
            raise does_not_add_up(self.name, closing.nav_date)
        return CasScheme(
            self.name, self.isin, self.folio, self.opening, closing.units_micro, closing.nav_micro,
            closing.nav_date, closing.cost_minor, flows, reversed_flows,
        )  # fmt: skip


class _Reader:
    """Walks the lines: folio, scheme heading, opening balance, rows, closing figures."""

    def __init__(self, period_end: date) -> None:
        self.period_end = period_end
        self.folio: str | None = None
        self.heading: list[str] = []
        self.block: _Block | None = None
        self.schemes: list[CasScheme] = []

    def feed(self, line: TextLine) -> None:
        text = " ".join(word.text for word in line.words)
        if layout.is_furniture(text):
            return
        if self.block is None:
            self._outside(line, text)
        elif self.block.closing or layout.CLOSING_START_RE.match(text):
            self.block.closing.append(text)
            self._finish_if_complete()
        elif layout.OPENING_RE.match(text):
            raise unreadable("a scheme has no closing balance")
        else:
            self.block.add_line(line, text, self.period_end)

    def _outside(self, line: TextLine, text: str) -> None:
        folio = layout.folio_of(text)
        opening = layout.OPENING_RE.match(text)
        if folio is not None:
            self.folio, self.heading = folio, []
        elif opening:
            if self.folio is None:
                raise unreadable("a scheme has no folio")
            name, isin = layout.scheme_of(self.heading)
            self.block = _Block(name, isin, self.folio, scaled(opening[1], MICRO_PLACES))
        elif layout.CLOSING_START_RE.match(text) or (
            layout.DATED_RE.match(text) and _cells([w.text for w in line.words]) >= _COLUMNS
        ):
            raise unreadable("a transaction is outside any scheme")
        else:
            self.heading.append(text)

    def _finish_if_complete(self) -> None:
        lines = self.block.closing
        if not layout.closing_is_complete(" ".join(lines)):
            if len(lines) >= _CLOSING_LINES:
                raise unreadable("a closing line is incomplete")
            return
        self.schemes.append(self.block.scheme())
        if len(self.schemes) > MAX_SCHEMES:
            raise refusal("PDF_TOO_COMPLEX", "the statement has too many schemes")
        self.block, self.heading = None, []

    def finish(self) -> tuple[CasScheme, ...]:
        if self.block is not None or any("ISIN" in text for text in self.heading) or not self.schemes:
            raise unreadable("the last scheme is incomplete")
        keys = [(s.isin or s.name, s.folio) for s in self.schemes]
        if len(set(keys)) != len(keys):
            raise refusal("CAS_REPEATED_SCHEME", "the statement lists the same scheme and folio twice")
        return tuple(self.schemes)


def _period(texts: Iterable[str]) -> tuple[date, date]:
    found = next((m for text in texts if (m := layout.PERIOD_RE.search(text))), None)
    if found is None:
        raise unreadable("the statement period is missing")
    return parse_date(found[1]), parse_date(found[2])


def read_cas(content: bytes) -> CasStatement:
    """``content`` is an unlocked PDF. Raises StatementParseError with the reason for a refusal."""
    try:
        pages = extract_pages(content)
    except StatementParseError as refused:
        if str(refused).startswith("PDF_SCANNED:"):
            raise refusal("CAS_SCANNED", "this is a scan; upload the statement as it was sent") from None
        raise
    lines = [line for page in pages for line in page.lines]
    texts = [" ".join(word.text for word in line.words) for line in lines]
    _check_kind(" ".join(texts).lower())
    start, end = _period(texts)
    reader = _Reader(end)
    for line in lines:
        reader.feed(line)
    return CasStatement(start, end, reader.finish())
