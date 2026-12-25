"""Positioned text lines of a text-based PDF, refusing files whose text cannot be trusted.

Error messages never contain statement text.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import fitz  # PyMuPDF

from app.ingestion.base_parser import StatementParseError

MAX_PAGES = 100
MIN_PAGE_CHARS = 40
BASELINE_TOLERANCE = 3.0

_FITZ_ERRORS = (fitz.FileDataError, fitz.mupdf.FzErrorBase)

# MuPDF would otherwise write file details straight to stderr.
fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class TextLine:
    words: tuple[Word, ...]


@dataclass(frozen=True)
class PdfPage:
    number: int
    width: float
    height: float
    lines: tuple[TextLine, ...]


def _group_lines(words: list[Word]) -> tuple[TextLine, ...]:
    groups: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.y1, w.x0)):
        if groups and word.y1 - groups[-1][0].y1 <= BASELINE_TOLERANCE:
            groups[-1].append(word)
        else:
            groups.append([word])
    return tuple(TextLine(tuple(sorted(group, key=lambda w: w.x0))) for group in groups)


def _read_page(page: fitz.Page, number: int) -> PdfPage:
    if page.rotation:
        raise StatementParseError(f"PDF_ROTATED_PAGE: page {number} is rotated")
    words = [Word(text, x0, y0, x1, y1) for x0, y0, x1, y1, text, *_ in page.get_text("words")]
    if sum(len(word.text) for word in words) < MIN_PAGE_CHARS and page.get_image_info():
        raise StatementParseError(f"PDF_SCANNED: page {number} is an image without selectable text")
    return PdfPage(number, page.rect.width, page.rect.height, _group_lines(words))


def _check_document(doc: fitz.Document, max_pages: int) -> None:
    if doc.needs_pass:
        raise StatementParseError("PDF_PASSWORD_REQUIRED: the file needs a password to open")
    # A repaired file may have silently lost pages or rows.
    if doc.is_repaired:
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    if doc.page_count == 0:
        raise StatementParseError("PDF_NO_PAGES: the file has no pages")
    if doc.page_count > max_pages:
        raise StatementParseError(f"PDF_TOO_MANY_PAGES: more than {max_pages} pages")


@contextmanager
def _open_document(content: bytes, max_pages: int) -> Iterator[fitz.Document]:
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            _check_document(doc, max_pages)
            yield doc
            if doc.is_repaired:
                raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    except _FITZ_ERRORS as exc:
        raise StatementParseError("PDF_UNREADABLE: the file is not a readable PDF") from exc


def extract_pages(content: bytes, max_pages: int = MAX_PAGES) -> tuple[PdfPage, ...]:
    with _open_document(content, max_pages) as doc:
        return tuple(_read_page(page, number) for number, page in enumerate(doc, start=1))


def extract_first_page(content: bytes) -> PdfPage:
    with _open_document(content, MAX_PAGES) as doc:
        return _read_page(doc[0], 1)
