"""Turns the rows and the text above the table into a ParsedStatement."""

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.drift_guard import compute_layout_fingerprint
from app.ingestion.normalizer import RawParsedRow
from app.ingestion.parsers.amounts import parse_balance
from app.ingestion.parsers.header import Header
from app.ingestion.parsers.layout import BankLayout
from app.ingestion.parsers.row_reader import TableResult


def _breaks(rows: Sequence[RawParsedRow]) -> int:
    """How many adjacent rows do not add up when read in this order."""
    return sum(
        before.stated_running_balance_minor + row.credit_minor - row.debit_minor
        != row.stated_running_balance_minor
        for before, row in zip(rows, rows[1:], strict=False)
    )


def _oldest_first(rows: Sequence[RawParsedRow], newest_first: bool) -> list[RawParsedRow]:
    printed, backwards = list(rows), list(rows[::-1])
    dates = [row.tx_date for row in printed]
    pairs = list(zip(dates, dates[1:], strict=False))
    if dates[0] < dates[-1] and all(a <= b for a, b in pairs):
        ordered = printed
    elif dates[0] > dates[-1] and all(a >= b for a, b in pairs):
        ordered = backwards
    elif _breaks(printed) == 0 and _breaks(backwards):
        ordered = printed
    elif _breaks(backwards) == 0 and _breaks(printed):
        ordered = backwards
    else:
        ordered = backwards if newest_first else printed
    return [replace(row, row_index=index) for index, row in enumerate(ordered)]


def _printed_period(layout: BankLayout, preamble: str) -> tuple[date, date] | None:
    found = [match for p in layout.period_patterns if (match := p.search(preamble))]
    if not found:
        return None
    texts = [text for match in found for text in match.groups()]
    try:
        start, end = (datetime.strptime(t, layout.period_date_format).date() for t in texts)
    except ValueError as exc:
        raise StatementParseError("PDF_BAD_PERIOD: the statement period cannot be read") from exc
    if start > end:
        raise StatementParseError("PDF_BAD_PERIOD: the statement period ends before it starts")
    return start, end


def _period(layout: BankLayout, preamble: str, rows: Sequence[RawParsedRow]) -> tuple[date, date]:
    dates = [row.tx_date for row in rows]
    printed = _printed_period(layout, preamble)
    if printed is None:
        return min(dates), max(dates)
    start, end = printed
    for row in rows:
        if not start <= row.tx_date <= end:
            raise StatementParseError(
                f"PDF_DATE_OUTSIDE_PERIOD: page {row.page_number} row {row.row_index + 1} "
                "is dated outside the statement period"
            )
    return start, end


def _masked_account(pattern: re.Pattern[str], preamble: str) -> str | None:
    match = pattern.search(preamble)
    if not match:
        return None
    last_four = match[1].replace(" ", "")[-4:]
    return f"XXXX{last_four}" if len(last_four) == 4 and last_four.isdigit() else None


def _balances(
    layout: BankLayout, preamble: str, table: TableResult, rows: Sequence[RawParsedRow]
) -> tuple[int, int]:
    """Printed balances when present; a disagreement with the rows is left for review."""
    opening, closing = table.opening_minor, table.closing_minor
    if opening is None and layout.opening_pattern and (match := layout.opening_pattern.search(preamble)):
        opening = parse_balance(match[1].strip(), "opening balance")
    if opening is None:
        first = rows[0]
        opening = first.stated_running_balance_minor - first.credit_minor + first.debit_minor
    if closing is None:
        closing = rows[-1].stated_running_balance_minor
    return opening, closing


def assemble(
    name: str, version: str, layout: BankLayout, header: Header, preamble: str, table: TableResult
) -> ParsedStatement:
    rows = _oldest_first(table.rows, layout.newest_first)
    start, end = _period(layout, preamble, rows)
    opening, closing = _balances(layout, preamble, table, rows)
    spans = [(round(s.x0), round(s.x1)) for s in header.spans]
    return ParsedStatement(
        parser_name=name,
        parser_version=version,
        institution=layout.institution,
        account_number_masked=_masked_account(layout.account_pattern, preamble),
        statement_start_date=start,
        statement_end_date=end,
        opening_balance_minor=opening,
        closing_balance_minor=closing,
        layout_fingerprint=compute_layout_fingerprint([s.label for s in header.spans], spans),
        rows=tuple(rows),
    )
