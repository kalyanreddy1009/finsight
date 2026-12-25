"""The summary block printed after the last row, and the page counter pattern."""

import re
from dataclasses import dataclass

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers.amounts import parse_amount, parse_balance
from app.ingestion.parsers.cells import LineCells, is_money
from app.ingestion.parsers.layout import BankLayout

PAGE_COUNTER_RE = re.compile(r"^page (\d{1,4}) of (\d{1,4})$", re.IGNORECASE)
LONG_COUNTER_RE = re.compile(r"^page (?:\d{5,} of \d+|\d+ of \d{5,})$", re.IGNORECASE)
_COUNT_RE = re.compile(r"[0-9]{1,6}")
_LABELS = "opening balance dr count cr count debits credits closing bal"
_SUFFIX_RE = re.compile(r"\s+(?=(?:Dr|Cr)\b)", re.IGNORECASE)
_VALUE_COUNT = 6


@dataclass
class SummaryReader:
    stage: str = "none"  # none -> labels -> values -> done
    balances: tuple[int, int] | None = None
    totals: tuple[int, int, int, int] | None = None  # debit count, credit count, debits, credits

    @property
    def pending(self) -> bool:
        return self.stage in ("labels", "values")

    def take(self, layout: BankLayout, cells: LineCells, description_x0: float) -> bool:
        """True only for the title, label and value lines of the block."""
        if layout.summary_marker is None or self.stage == "done":
            return False
        if self.stage == "none":
            starts_left = cells.words[0].x0 < description_x0
            if not (starts_left and layout.summary_marker.fullmatch(cells.text)):
                return False
            self.stage = "labels"
            return True
        if cells.date is not None:
            raise StatementParseError("PDF_BAD_SUMMARY: a dated line interrupts the statement summary")
        if self.stage == "labels" and " ".join(cells.text.lower().split()) == _LABELS:
            self.stage = "values"
            return True
        if self.stage == "values" and any(is_money(w.text) for w in cells.words):
            self._read_values(cells.text)
            self.stage = "done"
            return True
        return False

    def check_complete(self) -> None:
        if self.pending:
            raise StatementParseError("PDF_BAD_SUMMARY: the statement summary is incomplete")

    def _read_values(self, text: str) -> None:
        """Reads "opening, dr count, cr count, debits, credits, closing"."""
        values = _SUFFIX_RE.sub("", text).split()
        if len(values) != _VALUE_COUNT or not all(_COUNT_RE.fullmatch(v) for v in values[1:3]):
            raise StatementParseError("PDF_BAD_SUMMARY: the statement summary values are not recognised")
        self.balances = parse_balance(values[0], "summary"), parse_balance(values[-1], "summary")
        debits, credits = (parse_amount(v, "summary") for v in values[3:5])
        self.totals = int(values[1]), int(values[2]), debits, credits
