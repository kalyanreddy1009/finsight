"""Walks the table lines of every page and collects rows and printed balances.

Every line from the column header to the end of the file is classified. Money, dates or figures that
cannot be placed are refused, never skipped.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.ingestion.base_parser import StatementParseError
from app.ingestion.csv_parser import MAX_DATA_ROWS
from app.ingestion.normalizer import RawParsedRow
from app.ingestion.parsers.amounts import parse_amount, parse_balance
from app.ingestion.parsers.cells import LineCells, holds_money, split_line
from app.ingestion.parsers.header import Header, find_header
from app.ingestion.parsers.layout import BankLayout
from app.ingestion.parsers.summary import LONG_COUNTER_RE, PAGE_COUNTER_RE, SummaryReader
from app.ingestion.pdf_text import PdfPage, TextLine

CONTINUATION_ALIGN = 4.0
# Largest blank space, in line heights, between a row and its wrapped description.
CONTINUATION_GAP = 1.2
HEADER_GAP = 3.0
# A page mostly covered by an image and yielding no row is taken to be a scanned page of rows.
IMAGE_PAGE_SHARE = 0.3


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
    top: float
    bottom: float

    def build(self) -> RawParsedRow:
        return RawParsedRow(
            row_index=self.number - 1,
            page_number=self.page,
            tx_date=self.cells.date,
            raw_description=" ".join(self.description),
            debit_minor=self.debit,
            credit_minor=self.credit,
            stated_running_balance_minor=self.balance,
            band=(self.top, self.bottom),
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
    totals: tuple[int, int] | None = None  # printed (debits, credits)
    ended: bool = False  # the closing block has started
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
    top = min(word.y0 for word in cells.words)
    bottom = max(word.y1 for word in cells.words)
    row = _Row(number, state.page, cells, debit, credit, balance, [w.text for w in words], x0, top, bottom)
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
    seen = state.totals if is_total else state.closing
    misplaced = misplaced or (label != state.layout.opening_row and seen is not None)
    if filled != expected or cells.ambiguous or misplaced or any(holds_money(w.text) for w in cells.other):
        raise _fail("PDF_BAD_ROW", state, "is followed by a malformed summary row")
    where = f"page {state.page} {label.lower()}"
    if is_total:
        state.totals = tuple(parse_amount(cells.amounts[role], where) for role in ("debit", "credit"))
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


def _require_inert(state: _State, cells: LineCells) -> None:
    """A line that is not part of the table may be dropped only if it cannot be a lost row."""
    if any(holds_money(word.text) for word in cells.words):
        raise _fail("PDF_BAD_ROW", state, "is followed by amounts that belong to no row")
    if any(p.search(cells.text) for p in state.layout.footer_patterns):
        return
    if cells.date is not None or cells.has_figures:
        raise _fail("PDF_BAD_ROW", state, "is followed by a date or figure that belongs to no row")


def _widen_band(state: _State, cells: LineCells) -> None:
    """Takes a wrapped line into the printed band; one on the next page stays out of it."""
    row = state.rows[-1] if state.rows else None
    if row is not None and row.page == state.page:
        row.top = min(row.top, min(word.y0 for word in cells.words))
        row.bottom = max(row.bottom, max(word.y1 for word in cells.words))


def _stitch(state: _State, cells: LineCells) -> None:
    """Adds a wrapped description line to the row above; anything else here is refused."""
    aligned = (
        state.rows
        and cells.description
        and not cells.ambiguous
        and abs(cells.description[0].x0 - state.rows[-1].description_x0) <= CONTINUATION_ALIGN
    )
    if not aligned:
        raise _fail("PDF_BAD_ROW", state, "is followed by a line that cannot be placed")
    if any(holds_money(word.text) for word in cells.other):
        raise _fail("PDF_BAD_ROW", state, "is followed by amounts outside the description")
    state.rows[-1].description.extend(word.text for word in cells.description)
    _widen_band(state, cells)
    state.gap_limit = CONTINUATION_GAP


def _take_text_line(state: _State, cells: LineCells) -> None:
    """A line inside the table with no date and no money in an amount column."""
    # A lone wrapped reference number sits in a column that is not read.
    lone_reference = (
        len(cells.words) == 1
        and cells.other
        and cells.date is None
        and cells.words[0].x0 > state.header.span("date").x1
    )
    if _is_footer(state, cells) or (not lone_reference and _is_outside_table(state, cells)):
        state.open = False
        _require_inert(state, cells)
        return
    if lone_reference:
        _require_inert(state, cells)
        _widen_band(state, cells)
    elif cells.amounts:
        raise _fail("PDF_BAD_AMOUNT", state, "is followed by text in an amount column")
    else:
        _stitch(state, cells)
    state.bottom = max(word.y1 for word in cells.words)


def _take_line(state: _State, line: TextLine) -> None:
    cells = _split(state, line)
    usable = state.open and not state.ended
    if state.summary.take(state.layout, cells, state.header.span("desc").x0):
        state.ended = True
    elif cells.date is not None and usable:
        _start_row(state, cells)
    elif cells.date is None and state.open and (label := _special_label(state, cells)):
        _take_special(state, label, cells)
    elif cells.has_money:
        if cells.ambiguous and usable:
            raise _fail("PDF_AMBIGUOUS_COLUMN", state, "is followed by a value between columns")
        raise _fail("PDF_BAD_ROW", state, "is followed by amounts that belong to no row")
    else:
        if usable:
            _take_text_line(state, cells)
        else:
            _require_inert(state, cells)
        return
    state.bottom = max(word.y1 for word in cells.words)
    state.gap_limit = CONTINUATION_GAP


def _check_above_header(state: _State, lines: Sequence[TextLine], header: Header) -> None:
    """Lines above a repeated column header must not hide rows."""
    for line in lines:
        cells = split_line(line, header, state.layout.date_format, None)
        if cells.date is not None and cells.has_money:
            raise _fail("PDF_MISSING_HEADER", state, "is followed by rows without a column header")
        if state.page > 1:  # page 1 prints the account details and balances there
            _require_inert(state, cells)


def _headerless_lines(state: _State, page: PdfPage, first: Header) -> Sequence[TextLine]:
    """A repeating layout allows a page without header only for the summary block or plain text."""
    marker = state.layout.summary_marker
    summary = state.summary.pending or (marker and any(marker.fullmatch(_text(line)) for line in page.lines))
    date_format = state.layout.date_format
    if not summary and any(split_line(line, first, date_format, None).has_money for line in page.lines):
        raise _fail("PDF_MISSING_HEADER", state, "is followed by a page without a column header")
    state.open = False
    return page.lines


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
            text = _text(line)
            match = PAGE_COUNTER_RE.match(text)
            wrong = match and (int(match[1]), int(match[2])) != (page.number, len(pages))
            if wrong or LONG_COUNTER_RE.match(text):
                raise StatementParseError(f"PDF_INCOMPLETE: page {page.number} does not match its page count")


def _check_closing_block(state: _State) -> None:
    """Where the layout prints a closing block it must be there, and its totals must match the rows."""
    layout = state.layout
    required = (
        (layout.summary_marker, state.summary.totals),
        (layout.opening_row, state.opening),
        (layout.totals_row, state.totals),
        (layout.closing_row, state.closing),
    )
    if any(expected and found is None for expected, found in required):
        raise StatementParseError("PDF_INCOMPLETE: the closing lines of the statement are missing")
    debits = [row.debit for row in state.rows if row.debit]
    credits = [row.credit for row in state.rows if row.credit]
    summed = sum(debits), sum(credits)
    counted = (len(debits), len(credits), *summed)
    if state.summary.totals not in (None, counted) or state.totals not in (None, summed):
        raise StatementParseError("PDF_TOTALS_MISMATCH: the printed totals do not match the rows")


def read_table(pages: Sequence[PdfPage], layout: BankLayout, first: Header) -> TableResult:
    _check_page_counters(pages)
    state = _State(layout)
    for page in pages:
        rows_before = len(state.rows)
        for line in _page_lines(state, page, first):
            _take_line(state, line)
        if page.image_share > IMAGE_PAGE_SHARE and len(state.rows) == rows_before:
            raise StatementParseError(f"PDF_SCANNED: page {page.number} is an image without rows")
    state.summary.check_complete()
    if not state.rows:
        raise StatementParseError("PDF_NO_ROWS: the statement has no transaction rows")
    _check_closing_block(state)
    opening, closing = state.opening, state.closing
    if state.summary.balances is not None:
        opening, closing = state.summary.balances
    return TableResult(tuple(row.build() for row in state.rows), opening, closing)
