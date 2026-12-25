"""The column header search must stay cheap on crafted lines."""

import random
import time

import pytest

from app.ingestion.parsers.header import find_header
from app.ingestion.parsers.sbi_parser import SBI_LAYOUT
from app.ingestion.pdf_text import PdfPage, TextLine, Word

LINES = 80
LABEL_LETTERS = "".join("".join(column.label.split()) for column in SBI_LAYOUT.columns).lower()


def _page(texts: list[str]) -> PdfPage:
    """The same crafted line repeated, its words overlapping so that every one can follow another."""
    lines = tuple(
        TextLine(tuple(Word(text, 30 + n * 0.01, y, 31 + n * 0.01, y + 1) for n, text in enumerate(texts)))
        for y in range(0, LINES * 20, 20)
    )
    return PdfPage(1, 595, 842, lines)


@pytest.mark.parametrize(
    "texts",
    [
        ["r"] * 46 + list("efno./chequeno"),
        sorted(LABEL_LETTERS, reverse=True),
        random.Random(1).sample(LABEL_LETTERS, len(LABEL_LETTERS)),
    ],
    ids=["repeated-letter", "sorted-label-letters", "shuffled-label-letters"],
)
def test_crafted_header_lines_are_rejected_quickly(texts: list[str]) -> None:
    started = time.perf_counter()

    assert find_header(_page(texts), SBI_LAYOUT.columns) is None

    assert time.perf_counter() - started < 1.0
