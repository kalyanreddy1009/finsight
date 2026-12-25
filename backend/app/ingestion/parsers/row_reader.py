"""Walks the table lines of every page and collects rows and printed balances.

Every line is classified; a line carrying money that cannot be placed is refused, never skipped.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.ingestion.base_parser import StatementParseError
from app.ingestion.csv_parser import MAX_DATA_ROWS
from app.ingestion.normalizer import RawParsedRow
from app.ingestion.parsers.amounts import parse_amount, parse_balance
from app.ingestion.parsers.cells import LineCells, split_line
from app.ingestion.parsers.header import Header, find_header
from app.ingestion.parsers.layout import BankLayout
from app.ingestion.parsers.summary import PAGE_COUNTER_RE, SummaryReader
from app.ingestion.pdf_text import PdfPage, TextLine

CONTINUATION_ALIGN = 4.0
# Largest blank space, in line heights, between a row and its wrapped description.
CONTINUATION_GAP = 1.2
HEADER_GAP = 3.0


@dataclass
class _Row:
    number: int
    page: int
    cells: LineCells
    debit: int
    credit: int
    balance: int
    description: list[str]
    description_x0: float

    def build(self) -> RawParsedRow:
        return RawParsedRow(
            row_index=self.number - 1,
            page_number=self.page,
            tx_date=self.cells.date,
            raw_description=" ".join(self.description),
            debit_minor=self.debit,
            credit_minor=self.credit,
            stated_running_balance_minor=self.balance,
        )


@dataclass
class TableResult:
    rows: tuple[RawParsedRow, ...]
    opening_minor: int | None
    closing_minor: int | None


@dataclass
class _State:
    layout: BankLayout
    rows: list[_Row] = field(default_factory=list)
    summary: SummaryReader = field(default_factory=SummaryReader)
    opening: int | None = None
    closing: int | None = None
    ended: bool = False  # the closing special rows have been seen
    # Per page:
    page: int = 1
    header: Header | None = None
    open: bool = True
    bottom: float | None = None
    gap_limit: float = CONTINUATION_GAP


def _fail(code: str, state: _State, detail: str) -> StatementParseError:
    return StatementParseError(f"{code}: page {state.page} row {len(state.rows)} {detail}")


def _split(state: _State, line: TextLine) -> LineCells:
    centred_from = None
    if state.layout.centred_description:
        previous = state.rows[-1].cells.date_right if state.rows else None
        centred_from = previous or state.header.span("date").x1
    return split_line(line, state.header, state.layout.date_format, centred_from)


def _start_row(state: _State, cells: LineCells) -> None:
    number = len(state.rows) + 1
    where = f"page {state.page} row {number}"
    if number > MAX_DATA_ROWS:
        raise StatementParseError(f"PDF_TOO_MANY_ROWS: more than {MAX_DATA_ROWS} rows")
    if cells.ambiguous:
        raise StatementParseError(f"PDF_AMBIGUOUS_COLUMN: {where} has a value between columns")
    debit = parse_amount(cells.amounts.get("debit", ""), where)
    credit = parse_amount(cells.amounts.get("credit", ""), where)
    if (debit > 0) == (credit > 0):
        raise StatementParseError(
            f"PDF_BAD_ROW_AMOUNT: {where} must have exactly one of debit or credit above zero"
        )
    if "balance" not in cells.amounts:
        raise StatementParseError(f"PDF_MISSING_BALANCE: {where} has no balance")
    balance = parse_balance(cells.amounts["balance"], where)
    words = cells.description
    x0 = words[0].x0 if words else state.header.span("desc").x0
    row = _Row(number, state.page, cells, debit, credit, balance, [w.text for w in words], x0)
    state.rows.append(row)


def _special_label(state: _State, cells: LineCells) -> str | None:
    label = " ".join(word.text for word in cells.description).upper()
    specials = (state.layout.opening_row, state.layout.totals_row, state.layout.closing_row)
    return label if label and label in specials else None


def _take_special(state: _State, label: str, cells: LineCells) -> None:
    filled = set(cells.amounts)
    is_total = label == state.layout.totals_row
    expected = {"debit", "credit"} if is_total else {"balance"}
    misplaced = label == state.layout.opening_row and (state.rows or state.opening is not None)
    if filled != expected or cells.ambiguous or misplaced or (not is_total and state.closing is not None):
        raise _fail("PDF_BAD_ROW", state, "is followed by a malformed summary row")
    where = f"page {state.page} {label.lower()}"
    if is_total:
        for text in cells.amounts.values():
            parse_amount(text, where)
    elif label == state.layout.opening_row:
        state.opening = parse_balance(cells.amounts["balance"], where)
    else:
        state.closing = parse_balance(cells.amounts["balance"], where)
    state.ended = label != state.layout.opening_row


def _is_footer(state: _State, cells: LineCells) -> bool:
    if state.rows and abs(cells.words[0].x0 - state.rows[-1].description_x0) <= CONTINUATION_ALIGN:
        return False
    return any(p.search(cells.text) for p in state.layout.footer_patterns)


def _is_outside_table(state: _State, cells: LineCells) -> bool:
    """A footer, or text that is too far down or too far left to belong to the row above."""
    if _is_footer(state, cells):
        return True
    top = min(word.y0 for word in cells.words)
    height = max(word.y1 for word in cells.words) - top
    if state.bottom is not None and top - state.bottom > state.gap_limit * height:
        return True
    description_x0 = state.rows[-1].description_x0 if state.rows else state.header.span("desc").x0
    return cells.words[0].x0 < description_x0 - CONTINUATION_ALIGN


def _take_text_line(state: _State, cells: LineCells) -> None:
    """A line with no date and no money: a wrapped description, or the end of the table."""
    # A lone wrapped reference number sits in a column that is not read.
    lone_reference = len(cells.words) == 1 and cells.other and cells.date is None
    if _is_footer(state, cells):
        state.open = False
    elif lone_reference and cells.words[0].x0 > state.header.span("date").x1:
        state.bottom = max(word.y1 for word in cells.words)
    elif _is_outside_table(state, cells):
        state.open = False
    elif cells.amounts:
        raise _fail("PDF_BAD_AMOUNT", state, "is followed by text in an amount column")
    elif (
        state.rows
        and not state.ended
        and cells.description
        and not cells.ambiguous
        and abs(cells.description[0].x0 - state.rows[-1].description_x0) <= CONTINUATION_ALIGN
    ):
        state.rows[-1].description.extend(word.text for word in cells.description)
        state.bottom = max(word.y1 for word in cells.words)
        state.gap_limit = CONTINUATION_GAP
    else:
        raise _fail("PDF_BAD_ROW", state, "is followed by a line that cannot be placed")


def _take_line(state: _State, line: TextLine) -> None:
    cells = _split(state, line)
    if state.summary.take(state.layout, cells, state.header.span("desc").x0):
        return
    usable = state.open and not state.ended
    if cells.date is not None and usable:
        _start_row(state, cells)
    elif cells.date is None and state.open and (label := _special_label(state, cells)):
        _take_special(state, label, cells)
    elif cells.has_money:
        if cells.ambiguous and usable:
            raise _fail("PDF_AMBIGUOUS_COLUMN", state, "is followed by a value between columns")
        raise _fail("PDF_BAD_ROW", state, "is followed by amounts that belong to no row")
    else:
        if state.open:
            _take_text_line(state, cells)
        return
    state.bottom = max(word.y1 for word in cells.words)
    state.gap_limit = CONTINUATION_GAP


def _check_above_header(state: _State, lines: Sequence[TextLine], header: Header) -> None:
    """Lines above the column header must not look like rows."""
    for line in lines:
        cells = split_line(line, header, state.layout.date_format, None)
        if cells.date is not None and cells.has_money:
            raise _fail("PDF_MISSING_HEADER", state, "is followed by rows without a column header")


def _headerless_lines(state: _State, page: PdfPage, first: Header) -> Sequence[TextLine]:
    """A repeating layout allows a page without header only for the summary block or plain text."""
    marker = state.layout.summary_marker
    if state.summary.pending or (marker and any(marker.fullmatch(_text(line)) for line in page.lines)):
        state.open = False
        return page.lines
    if any(split_line(line, first, state.layout.date_format, None).has_money for line in page.lines):
        raise _fail("PDF_MISSING_HEADER", state, "is followed by a page without a column header")
    return ()


def _page_lines(state: _State, page: PdfPage, first: Header) -> Sequence[TextLine]:
    """Sets up the page state and returns the lines that belong to the table."""
    found = first if page.number == 1 else find_header(page, state.layout.columns)
    state.page, state.open = page.number, True
    if found is not None:
        _check_above_header(state, page.lines[: found.first_line], found)
        state.header, state.bottom, state.gap_limit = found, found.bottom, HEADER_GAP
        return page.lines[found.first_line + found.line_count :]
    state.header, state.bottom = first, None
    return _headerless_lines(state, page, first) if state.layout.header_repeated else page.lines


def _text(line: TextLine) -> str:
    return " ".join(word.text for word in line.words)


def _check_page_counters(pages: Sequence[PdfPage]) -> None:
    """A printed "Page x of y" that disagrees with the file means pages are missing or reordered."""
    for page in pages:
        for line in page.lines:
            match = PAGE_COUNTER_RE.match(_text(line))
            if match and (int(match[1]), int(match[2])) != (page.number, len(pages)):
                raise StatementParseError(f"PDF_INCOMPLETE: page {page.number} does not match its page count")


def read_table(pages: Sequence[PdfPage], layout: BankLayout, first: Header) -> TableResult:
    _check_page_counters(pages)
    state = _State(layout)
    for page in pages:
        for line in _page_lines(state, page, first):
            _take_line(state, line)
    state.summary.check_complete()
    if not state.rows:
        raise StatementParseError("PDF_NO_ROWS: the statement has no transaction rows")
    opening, closing = state.opening, state.closing
    if state.summary.balances is not None:
        opening, closing = state.summary.balances
    return TableResult(tuple(row.build() for row in state.rows), opening, closing)
