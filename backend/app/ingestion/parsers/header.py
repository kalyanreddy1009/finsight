"""Finds a bank's column header (one to three text lines) and the x span of every column."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.ingestion.pdf_text import PdfPage, TextLine, Word

MAX_HEADER_LINES = 3
MAX_HEADER_LINE_GAP = 6.0
MAX_WORD_GAP = 6.0
# A PDF may split a label word in two; more pieces than this is not a header.
MAX_PIECES_PER_WORD = 2

AMOUNT_ROLES = ("debit", "credit", "balance")


@dataclass(frozen=True)
class Column:
    role: str  # "date", "desc", "debit", "credit", "balance" or "other"
    label: str


@dataclass(frozen=True)
class ColumnSpan:
    role: str
    label: str
    x0: float
    x1: float


@dataclass(frozen=True)
class Header:
    spans: tuple[ColumnSpan, ...]  # left to right
    first_line: int
    line_count: int
    bottom: float

    def span(self, role: str) -> ColumnSpan:
        return next(span for span in self.spans if span.role == role)


_Placed = tuple[int, Word]


def _next_word(chain: list[_Placed], free: list[_Placed], remaining: str) -> _Placed | None:
    """The word continuing a header label: just right of the last one, or stacked under the label."""
    line, last = chain[-1]
    fits = [(i, w) for i, w in free if remaining.startswith(w.text.lower())]
    for i, word in fits:
        if i == line and -1 <= word.x0 - last.x1 <= MAX_WORD_GAP:
            return i, word
    left, right = min(w.x0 for _, w in chain), max(w.x1 for _, w in chain)
    return next(((i, w) for i, w in fits if i > line and w.x0 < right and w.x1 > left), None)


def _match_label(label: str, free: list[_Placed]) -> list[_Placed] | None:
    target = "".join(label.split()).lower()
    for start in sorted(free, key=lambda placed: placed[1].x0):
        if not target.startswith(start[1].text.lower()):
            continue
        chain = [start]
        done = len(start[1].text)
        while done < len(target):
            following = _next_word(chain, [p for p in free if p not in chain], target[done:])
            if following is None:
                break
            chain.append(following)
            done += len(following[1].text)
        if done == len(target):
            return chain
    return None


def _match_window(lines: Sequence[TextLine], columns: Sequence[Column]) -> tuple[ColumnSpan, ...] | None:
    """Every column label must be found and no word may be left over (an unknown column)."""
    free = [(i, word) for i, line in enumerate(lines) for word in line.words]
    spans: list[ColumnSpan] = []
    for column in sorted(columns, key=lambda c: len(c.label), reverse=True):
        chain = _match_label(column.label, free)
        if chain is None:
            return None
        free = [placed for placed in free if placed not in chain]
        x0, x1 = min(w.x0 for _, w in chain), max(w.x1 for _, w in chain)
        spans.append(ColumnSpan(column.role, column.label, x0, x1))
    return None if free else tuple(sorted(spans, key=lambda s: s.x0))


def _same_letters(lines: Sequence[TextLine], columns: Sequence[Column]) -> bool:
    """A match uses every word and spells every label, so other letters rule it out cheaply."""
    found = "".join(word.text for line in lines for word in line.words).lower()
    wanted = "".join("".join(column.label.split()) for column in columns).lower()
    return len(found) == len(wanted) and sorted(found) == sorted(wanted)


def _is_contiguous(lines: Sequence[TextLine]) -> bool:
    return all(
        min(w.y0 for w in below.words) - max(w.y1 for w in above.words) <= MAX_HEADER_LINE_GAP
        for above, below in zip(lines, lines[1:], strict=False)
    )


def find_header(page: PdfPage, columns: Sequence[Column]) -> Header | None:
    most_words = MAX_PIECES_PER_WORD * sum(len(column.label.split()) for column in columns)
    for first in range(len(page.lines)):
        for count in range(1, MAX_HEADER_LINES + 1):
            window = page.lines[first : first + count]
            too_long = sum(len(line.words) for line in window) > most_words
            if len(window) < count or too_long or not _is_contiguous(window):
                break
            spans = _match_window(window, columns) if _same_letters(window, columns) else None
            if spans is not None:
                bottom = max(word.y1 for line in window for word in line.words)
                return Header(spans, first, count, bottom)
    return None
