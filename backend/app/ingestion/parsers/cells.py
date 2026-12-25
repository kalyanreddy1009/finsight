"""Splits one table line into its cells, using the header's column spans."""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime

from app.ingestion.parsers.header import AMOUNT_ROLES, ColumnSpan, Header
from app.ingestion.pdf_text import TextLine, Word

ALIGN_TOLERANCE = 3.0
DATE_START_TOLERANCE = 6.0
SUFFIX_GAP = 6.0
# An amount over two headers is ambiguous unless one overlap is more than twice the other.
CLEAR_OVERLAP_RATIO = 2.0

_MONEY_RE = re.compile(r"^-?\d[\d,]*\.\d+\s?(?:Dr|Cr)?\.?$", re.IGNORECASE)
_SUFFIX_RE = re.compile(r"^(?:Dr|Cr)\.?$", re.IGNORECASE)
# Also money glued to other text ("Rs.50.00"); dates and percentages are not money.
_HOLDS_MONEY_RE = re.compile(r"\d\.\d{2}(?![\d.%])")
_DIGIT_RE = re.compile(r"\d")


@dataclass(frozen=True)
class LineCells:
    words: tuple[Word, ...]
    date: date | None
    date_right: float | None
    amounts: dict[str, str]  # role -> cell text, only for non-empty cells
    description: tuple[Word, ...]
    other: tuple[Word, ...]  # text columns that are not read, and unreadable date cells
    ambiguous: tuple[Word, ...]
    has_money: bool  # a money-shaped word sits where an amount could be

    @property
    def text(self) -> str:
        return " ".join(word.text for word in self.words)

    @property
    def has_figures(self) -> bool:
        """A digit sits in an amount column or where no column is."""
        texts = [*self.amounts.values(), *(word.text for word in self.ambiguous)]
        return any(_DIGIT_RE.search(text) for text in texts)


def is_money(text: str) -> bool:
    return _MONEY_RE.match(text) is not None


def holds_money(text: str) -> bool:
    return is_money(text) or _HOLDS_MONEY_RE.search(text) is not None


def _join_suffixes(words: tuple[Word, ...]) -> list[Word]:
    joined: list[Word] = []
    for word in words:
        last = joined[-1] if joined else None
        if last and _SUFFIX_RE.match(word.text) and is_money(last.text) and word.x0 - last.x1 <= SUFFIX_GAP:
            joined[-1] = replace(last, text=f"{last.text} {word.text}", x1=word.x1)
        else:
            joined.append(word)
    return joined


def _date_cell(
    words: list[Word], header: Header, date_format: str
) -> tuple[date | None, float | None, list[Word]]:
    """Returns (date, right edge of the date cell, the remaining words)."""
    column = header.span("date")
    start = next(
        (i for i, w in enumerate(words) if column.x0 - DATE_START_TOLERANCE <= w.x0 <= column.x1), None
    )
    if start is None:
        return None, None, words
    next_x0 = min((s.x0 for s in header.spans if s.x0 > column.x0), default=float("inf"))
    cell = [w for w in words[start : start + len(date_format.split())] if w.x0 < next_x0 - 1]
    try:
        parsed = datetime.strptime(" ".join(w.text for w in cell), date_format).date()
    except ValueError:
        return None, None, words
    return parsed, cell[-1].x1, words[:start] + words[start + len(cell) :]


def _overlapped(word: Word, header: Header) -> list[tuple[float, str]]:
    found = [
        (min(word.x1, span.x1) - max(word.x0, span.x0), span.role)
        for span in header.spans
        if span.role in AMOUNT_ROLES
    ]
    return sorted((pair for pair in found if pair[0] > 0), reverse=True)


def _text_column(word: Word, header: Header, centred_from: float | None) -> ColumnSpan | None:
    """The column a word outside every amount header starts in; None when left of them all."""
    description = header.span("desc")
    if centred_from is not None:
        following = min((s.x0 for s in header.spans if s.x0 > description.x0), default=float("inf"))
        if centred_from < word.x0 < following - ALIGN_TOLERANCE:
            return description
    return next((s for s in reversed(header.spans) if s.x0 <= word.x0 + ALIGN_TOLERANCE), None)


def split_line(line: TextLine, header: Header, date_format: str, centred_from: float | None) -> LineCells:
    """``centred_from`` is set for a centred description: its text may start right of this x."""
    words = _join_suffixes(line.words)
    tx_date, date_right, rest = _date_cell(words, header, date_format)
    if centred_from is not None and date_right is not None:
        centred_from = date_right
    amounts: dict[str, list[str]] = {}
    found: dict[str, list[Word]] = {"desc": [], "other": [], "ambiguous": []}
    has_money = False
    description_x0 = header.span("desc").x0
    for word in rest:
        overlaps = _overlapped(word, header)
        if overlaps:
            has_money = has_money or is_money(word.text)
            if len(overlaps) > 1 and overlaps[0][0] <= CLEAR_OVERLAP_RATIO * overlaps[1][0]:
                found["ambiguous"].append(word)
            else:
                amounts.setdefault(overlaps[0][1], []).append(word.text)
            continue
        column = _text_column(word, header, centred_from)
        role = column.role if column else "other"
        stray_money = is_money(word.text) and column is not None and column.x0 > description_x0
        if role in AMOUNT_ROLES or stray_money:
            has_money = has_money or is_money(word.text)
            found["ambiguous"].append(word)
        else:
            found["desc" if role == "desc" else "other"].append(word)
    return LineCells(
        words=line.words,
        date=tx_date,
        date_right=date_right,
        amounts={role: " ".join(texts) for role, texts in amounts.items()},
        description=tuple(found["desc"]),
        other=tuple(found["other"]),
        ambiguous=tuple(found["ambiguous"]),
        has_money=has_money,
    )
