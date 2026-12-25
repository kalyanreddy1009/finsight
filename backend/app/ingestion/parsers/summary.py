"""The summary block printed after the last row, and the page counter pattern."""

import re
from dataclasses import dataclass

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers.amounts import parse_balance
from app.ingestion.parsers.cells import LineCells, is_money
from app.ingestion.parsers.layout import BankLayout

PAGE_COUNTER_RE = re.compile(r"^page (\d+) of (\d+)$", re.IGNORECASE)
_LABELS = "opening balance dr count cr count debits credits closing bal"
_SUFFIX_RE = re.compile(r"\s+(?=(?:Dr|Cr)\b)", re.IGNORECASE)
_VALUE_COUNT = 6


@dataclass
class SummaryReader:
    stage: str = "none"  # none -> labels -> values -> done
    balances: tuple[int, int] | None = None

    @property
    def pending(self) -> bool:
        return self.stage in ("labels", "values")

    def take(self, layout: BankLayout, cells: LineCells, description_x0: float) -> bool:
        """True when the line belongs to the summary block or follows it harmlessly."""
        if layout.summary_marker is None:
            return False
        if self.stage == "none":
            starts_left = cells.words[0].x0 < description_x0
            if not (starts_left and layout.summary_marker.fullmatch(cells.text)):
                return False
            self.stage = "labels"
        elif self.pending and cells.date is not None:
            raise StatementParseError("PDF_BAD_SUMMARY: a dated line interrupts the statement summary")
        elif self.stage == "labels":
            if " ".join(cells.text.lower().split()) == _LABELS:
                self.stage = "values"
        elif self.stage == "values" and any(is_money(w.text) for w in cells.words):
            self.balances = _read_values(cells.text)
            self.stage = "done"
        elif self.stage == "done" and any(is_money(w.text) for w in cells.words):
            raise StatementParseError("PDF_BAD_ROW: amounts follow the statement summary")
        return True

    def check_complete(self) -> None:
        if self.pending:
            raise StatementParseError("PDF_BAD_SUMMARY: the statement summary is incomplete")


def _read_values(text: str) -> tuple[int, int]:
    """(opening, closing) from "opening, dr count, cr count, debits, credits, closing"."""
    values = _SUFFIX_RE.sub("", text).split()
    if len(values) != _VALUE_COUNT or not (values[1].isdigit() and values[2].isdigit()):
        raise StatementParseError("PDF_BAD_SUMMARY: the statement summary values are not recognised")
    return parse_balance(values[0], "summary"), parse_balance(values[-1], "summary")
