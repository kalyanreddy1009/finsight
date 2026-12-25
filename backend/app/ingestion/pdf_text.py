"""Positioned text lines of a text-based PDF, refusing files whose text cannot be trusted.

Error messages never contain statement text.
"""

import re
from collections import Counter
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
_AMOUNT = re.compile(r"\d\.\d{2}(?!\d)")
# A page covered by an image at least this much may be a scan.
_SCAN_IMAGE_SHARE = 0.5
_INVISIBLE_TEXT = 3  # the text render mode scanners use for the text they recognised themselves
_WHOLE_PAGE_FLAGS = fitz.TEXTFLAGS_WORDS & ~fitz.TEXT_MEDIABOX_CLIP

# PyMuPDF raises a plain RuntimeError or ValueError for some damaged files.
FITZ_ERRORS = (fitz.FileDataError, fitz.mupdf.FzErrorBase, RuntimeError, ValueError)

# MuPDF would otherwise write file details straight to stderr.
fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)


# Set for the rest of the process, so only the one-file PDF worker asks: see ran_out_of_memory.
_allocation_failed = False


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
    unread: tuple[float, ...] = ()  # heights at which a scan shows text that could not be read


def group_lines(words: list[Word]) -> tuple[TextLine, ...]:
    groups: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.y1, w.x0)):
        if groups and word.y1 - groups[-1][0].y1 <= BASELINE_TOLERANCE:
            groups[-1].append(word)
        else:
            groups.append([word])
    return tuple(TextLine(tuple(sorted(group, key=lambda w: w.x0))) for group in groups)


def page_area(page: fitz.Page) -> fitz.Rect:
    """The page as its images are placed on it: before a sideways page is turned for display."""
    return (page.rect * page.derotation_matrix).normalize()


def _image_share(page: fitz.Page, images: list[dict]) -> float:
    area = page_area(page)
    covered = sum(abs(fitz.Rect(image["bbox"]) & area) for image in images)
    return min(covered / abs(area), 1.0)


def _amounts(words: list[tuple]) -> Counter[str]:
    return Counter(word[4] for word in words if _AMOUNT.search(word[4]))


def _is_scan(page: fitz.Page, words: list[tuple], images: list[dict]) -> bool:
    """Whether the page is a picture, also when a scanner laid its own unchecked reading under it."""
    if not images:
        return False
    if sum(len(word[4]) for word in words) < MIN_PAGE_CHARS:
        return True
    if _image_share(page, images) <= _SCAN_IMAGE_SHARE:
        return False
    hidden = any(s["type"] == _INVISIBLE_TEXT or s["opacity"] == 0 for s in page.get_texttrace())
    return hidden or _is_painted_over(page, images)


def _is_painted_over(page: fitz.Page, images: list[dict]) -> bool:
    """Whether images, one or in strips, are drawn over text and hide it; a see-through watermark does not."""
    solid = {tuple(image["bbox"]) for image in images if not image["has-mask"]}
    see_through = {tuple(image["bbox"]) for image in images} - solid
    area = page_area(page)
    text_drawn = False
    covered = 0.0
    for kind, bbox in page.get_bboxlog():
        text_drawn = text_drawn or kind.endswith("-text")
        if text_drawn and kind == "fill-image" and tuple(bbox) not in see_through:
            covered += abs(fitz.Rect(bbox) & area)
    return covered > _SCAN_IMAGE_SHARE * abs(area)


def _read_page(page: fitz.Page, number: int) -> tuple[PdfPage, int]:
    """Returns the page and its word count."""
    found = page.get_text("words")
    if len(found) > MAX_PAGE_WORDS:
        raise StatementParseError(f"PDF_TOO_COMPLEX: page {number} has too many words")
    images = page.get_image_info()
    if _is_scan(page, found, images):
        raise StatementParseError(f"PDF_SCANNED: page {number} is an image without selectable text")
    if page.rotation:
        raise StatementParseError(f"PDF_ROTATED_PAGE: page {number} is rotated")
    # Text beyond the page edge is dropped without a warning; an amount there means a lost row.
    everywhere = page.get_text("words", clip=fitz.INFINITE_RECT(), flags=_WHOLE_PAGE_FLAGS)
    if _amounts(everywhere) != _amounts(found):
        raise StatementParseError(f"PDF_TEXT_OFF_PAGE: page {number} has amounts outside its edges")
    words = [Word(text, x0, y0, x1, y1) for x0, y0, x1, y1, text, *_ in found]
    # A page whose data went missing looks blank, and its rows would be lost without a trace.
    if not words:
        raise StatementParseError(f"PDF_BLANK_PAGE: page {number} has no text")
    lines = group_lines(words)
    share = _image_share(page, images)
    return PdfPage(number, page.rect.width, page.rect.height, lines, share), len(words)


def library_failure(exc: Exception, otherwise: str) -> StatementParseError:
    """Running out of memory is not damage, and must not be reported as such."""
    _note_allocation_failure(str(exc))  # can_parse swallows the refusal
    if "alloc" in str(exc):
        return StatementParseError("PDF_TOO_COMPLEX: the file needs too much memory to read safely")
    return StatementParseError(otherwise)


def check_document(doc: fitz.Document, max_pages: int = MAX_PAGES) -> None:
    # A repaired file may have silently lost pages or rows.
    if doc.is_repaired:
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    if doc.page_count == 0:
        raise StatementParseError("PDF_NO_PAGES: the file has no pages")
    if doc.page_count > max_pages:
        raise StatementParseError(f"PDF_TOO_MANY_PAGES: more than {max_pages} pages")


def take_warnings() -> str:
    """MuPDF's warnings since the last call.

    PyMuPDF's own reset leaves "repeated N times" counts behind, which would then blame the next file.
    """
    warnings = fitz.TOOLS.mupdf_warnings(reset=True)
    _note_allocation_failure(warnings)
    return warnings


def _note_allocation_failure(message: str) -> None:
    global _allocation_failed
    if "alloc" in message:
        _allocation_failed = True


def ran_out_of_memory() -> bool:
    """Whether the library ever reported a failed allocation, also where the report was discarded."""
    return _allocation_failed


def check_page_data(doc: fitz.Document, page_count: int | None = None) -> None:
    """Refuses damaged page data, which MuPDF would cut short and read as a page with fewer rows.

    Only the streams that draw text are decoded, so its harmless warnings about fonts do not count.
    """
    streams: set[int] = set()
    for number, page in enumerate(doc.pages(0, page_count), start=1):
        contents = page.get_contents()
        if not contents:
            raise StatementParseError(f"PDF_BLANK_PAGE: page {number} has no text")
        streams.update(contents)
        streams.update(form[0] for form in page.get_xobjects())
    if not all(0 < xref < doc.xref_length() and doc.xref_is_stream(xref) for xref in streams):
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    take_warnings()
    for xref in streams:
        doc.xref_stream(xref)
    if take_warnings():
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")


@contextmanager
def open_document(content: bytes, max_pages: int) -> Iterator[fitz.Document]:
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass:
                raise StatementParseError("PDF_PASSWORD_REQUIRED: the file needs a password to open")
            check_document(doc, max_pages)
            yield doc
            if doc.is_repaired:
                raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    except FITZ_ERRORS as exc:
        raise library_failure(exc, "PDF_UNREADABLE: the file is not a readable PDF") from exc


def extract_pages(content: bytes, max_pages: int = MAX_PAGES) -> tuple[PdfPage, ...]:
    pages: list[PdfPage] = []
    total = 0
    with open_document(content, max_pages) as doc:
        check_page_data(doc)
        for number, source in enumerate(doc, start=1):
            page, words = _read_page(source, number)
            total += words
            if total > MAX_DOCUMENT_WORDS:
                raise StatementParseError("PDF_TOO_COMPLEX: the file has too many words")
            pages.append(page)
        # MuPDF may carry on after a failed allocation and leave text out.
        if "alloc" in take_warnings():
            raise StatementParseError("PDF_TOO_COMPLEX: the file needs too much memory to read safely")
    return tuple(pages)


def extract_first_page(content: bytes) -> PdfPage:
    with open_document(content, MAX_PAGES) as doc:
        check_page_data(doc, 1)
        return _read_page(doc[0], 1)[0]
