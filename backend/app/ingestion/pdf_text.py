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
# Bounds the cost of a hostile file; real statement pages hold a few hundred words.
MAX_PAGE_WORDS = 5_000
MAX_DOCUMENT_WORDS = 100_000
BASELINE_TOLERANCE = 3.0

# PyMuPDF raises a plain RuntimeError or ValueError for some damaged files.
FITZ_ERRORS = (fitz.FileDataError, fitz.mupdf.FzErrorBase, RuntimeError, ValueError)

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
    image_share: float = 0.0  # fraction of the page area covered by images


def _group_lines(words: list[Word]) -> tuple[TextLine, ...]:
    groups: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.y1, w.x0)):
        if groups and word.y1 - groups[-1][0].y1 <= BASELINE_TOLERANCE:
            groups[-1].append(word)
        else:
            groups.append([word])
    return tuple(TextLine(tuple(sorted(group, key=lambda w: w.x0))) for group in groups)


def _image_share(page: fitz.Page, images: list[dict]) -> float:
    covered = sum(abs(fitz.Rect(image["bbox"]) & page.rect) for image in images)
    return min(covered / abs(page.rect), 1.0)


def _read_page(page: fitz.Page, number: int) -> tuple[PdfPage, int]:
    """Returns the page and its word count."""
    if page.rotation:
        raise StatementParseError(f"PDF_ROTATED_PAGE: page {number} is rotated")
    found = page.get_text("words")
    if len(found) > MAX_PAGE_WORDS:
        raise StatementParseError(f"PDF_TOO_COMPLEX: page {number} has too many words")
    words = [Word(text, x0, y0, x1, y1) for x0, y0, x1, y1, text, *_ in found]
    images = page.get_image_info()
    if sum(len(word.text) for word in words) < MIN_PAGE_CHARS and images:
        raise StatementParseError(f"PDF_SCANNED: page {number} is an image without selectable text")
    lines = _group_lines(words)
    share = _image_share(page, images)
    return PdfPage(number, page.rect.width, page.rect.height, lines, share), len(words)


def check_document(doc: fitz.Document, max_pages: int = MAX_PAGES) -> None:
    # A repaired file may have silently lost pages or rows.
    if doc.is_repaired:
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    if doc.page_count == 0:
        raise StatementParseError("PDF_NO_PAGES: the file has no pages")
    if doc.page_count > max_pages:
        raise StatementParseError(f"PDF_TOO_MANY_PAGES: more than {max_pages} pages")


def check_page_data(doc: fitz.Document, page_count: int | None = None) -> None:
    """Refuses damaged page data, which MuPDF would cut short and read as a page with fewer rows.

    Only the streams that draw text are decoded, so its harmless warnings about fonts do not count.
    """
    streams: set[int] = set()
    for page in doc.pages(0, page_count):
        streams.update(page.get_contents())
        streams.update(form[0] for form in page.get_xobjects())
    fitz.TOOLS.reset_mupdf_warnings()
    for xref in streams - {0}:
        doc.xref_stream(xref)
    if fitz.TOOLS.mupdf_warnings():
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")


@contextmanager
def _open_document(content: bytes, max_pages: int) -> Iterator[fitz.Document]:
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass:
                raise StatementParseError("PDF_PASSWORD_REQUIRED: the file needs a password to open")
            check_document(doc, max_pages)
            yield doc
            if doc.is_repaired:
                raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    except FITZ_ERRORS as exc:
        raise StatementParseError("PDF_UNREADABLE: the file is not a readable PDF") from exc


def extract_pages(content: bytes, max_pages: int = MAX_PAGES) -> tuple[PdfPage, ...]:
    pages: list[PdfPage] = []
    total = 0
    with _open_document(content, max_pages) as doc:
        check_page_data(doc)
        for number, source in enumerate(doc, start=1):
            page, words = _read_page(source, number)
            total += words
            if total > MAX_DOCUMENT_WORDS:
                raise StatementParseError("PDF_TOO_COMPLEX: the file has too many words")
            pages.append(page)
    return tuple(pages)


def extract_first_page(content: bytes) -> PdfPage:
    with _open_document(content, MAX_PAGES) as doc:
        check_page_data(doc, 1)
        return _read_page(doc[0], 1)[0]
