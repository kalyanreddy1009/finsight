"""Positioned text lines of a scanned PDF, recognised on this computer.

Runs only inside the PDF worker process. Recognition can misread, so nothing from here may be trusted
without the running balance check in parsers/scanned.py and a person's review.
"""

import math
import re
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import onnxruntime
import rapidocr
from rapidocr.utils.process_img import get_rotate_crop_image

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_text import (
    MAX_PAGE_WORDS,
    MAX_PAGES,
    PdfPage,
    Word,
    group_lines,
    open_document,
    take_warnings,
)

MAX_SCANNED_PAGES = 10
# A page is drawn so that its long side has this many pixels: about 200 dots per inch for A4.
PAGE_PIXELS = 2340
# Scanners give pages any size; the table reader's tolerances are meant for A4 in points.
PAGE_POINTS = 842.0
MIN_CONFIDENCE = 0.5
MAX_SKEW_DEGREES = 5.0
READERS = 3
_DETECTION_PIXELS = 1600
_BINS_PER_LINE = 4

_MODELS = Path(rapidocr.__file__).with_name("models")
_DETECTION_MODEL = _MODELS / "PP-OCRv6_det_small.onnx"
_READING_MODEL = _MODELS / "PP-OCRv6_rec_small.onnx"

_NUMERIC = re.compile(r"[-~\d., ]+(?:\s?[DC]r\.?)?", re.IGNORECASE)
_SPACED_SEPARATOR = re.compile(r"(?<=\d) *([.,]) *(?=\d)")
# Commas and full stops look alike in a scan, but their places in an amount are fixed.
_AMOUNT = re.compile(r"([-~]?)(\d{1,2}(?:[.,]\d{2})*[.,]\d{3}|\d{1,3})[.,](\d{2})([DC]r\.?)?", re.IGNORECASE)
_UPI = re.compile(r"^UP[I1l|]?[V/]?/?(?=(?:DR|CR)/\d)")
_GLUED_DATE = re.compile(r"\b(\d{1,2}) ?([A-Z][a-z]{2}) ?(\d{4})\b")

onnxruntime.disable_telemetry_events()


@dataclass(frozen=True)
class _Box:
    """One recognised piece of text; corners run clockwise from the top left, in pixels."""

    text: str
    corners: np.ndarray


def _engine(threads: int, *, detect: bool) -> rapidocr.RapidOCR:
    # Naming both model files keeps the library from ever looking for them online.
    return rapidocr.RapidOCR(
        params={
            "Global.log_level": "critical",
            "Global.use_det": detect,
            "Global.use_cls": False,
            "Global.use_rec": not detect,
            "Global.max_side_len": PAGE_PIXELS,
            "Det.model_path": str(_DETECTION_MODEL),
            "Det.limit_side_len": _DETECTION_PIXELS,
            "Det.limit_type": "max",
            "Rec.model_path": str(_READING_MODEL),
            "Rec.rec_batch_num": 1,
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
    )


class _Recogniser:
    """Finds text with all threads, then reads the pieces side by side, one thread each."""

    def __init__(self) -> None:
        self._finder = _engine(READERS, detect=True)
        self._local = threading.local()

    def _read(self, image: np.ndarray, corners: np.ndarray) -> _Box | None:
        if not hasattr(self._local, "reader"):
            self._local.reader = _engine(1, detect=False)
        found = self._local.reader(get_rotate_crop_image(image, corners.astype(np.float32)))
        if not found.txts or found.scores[0] < MIN_CONFIDENCE or not found.txts[0].strip():
            return None
        return _Box(found.txts[0].strip(), corners)

    def __call__(self, image: np.ndarray, pool: ThreadPoolExecutor) -> list[_Box]:
        corners = self._finder(image).boxes
        if corners is None:
            return []
        if len(corners) > MAX_PAGE_WORDS:
            raise StatementParseError("PDF_TOO_COMPLEX: a page has too many words")
        return [box for box in pool.map(partial(self._read, image), corners) if box is not None]


def _draw(page: fitz.Page) -> np.ndarray:
    take_warnings()
    scale = PAGE_PIXELS / max(page.rect.width, page.rect.height)
    drawn = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
    # A damaged image is drawn as far as it goes, and the rows below would be lost.
    if take_warnings():
        raise StatementParseError("PDF_UNREADABLE: the file is damaged")
    pixels = np.frombuffer(drawn.samples, np.uint8).reshape(drawn.h, drawn.stride)
    return pixels[:, : drawn.w * 3].reshape(drawn.h, drawn.w, 3)[:, :, ::-1].copy()


def _rows_line_up(points: np.ndarray, degrees: np.ndarray, bin_height: float) -> np.ndarray:
    """For every angle, how sharply the points gather into rows once the page is turned back by it."""
    radians = np.radians(degrees)
    levels = points[:, 1, None] * np.cos(radians) - points[:, 0, None] * np.sin(radians)
    bins = np.floor((levels - levels.min(axis=0)) / bin_height).astype(int)
    return np.array([np.square(np.bincount(column)).sum() for column in bins.T])


def _tilt(boxes: Sequence[_Box]) -> float:
    """The angle of the text rows in radians; positive runs downhill.

    One box is too short to show a slight tilt, but over the page width it moves a cell into the next
    row, so the angle is the one that makes all boxes line up best.
    """
    corners = np.array([box.corners for box in boxes], dtype=float)
    ends = np.concatenate([corners[:, [0, 3]].mean(axis=1), corners[:, [1, 2]].mean(axis=1)])
    bin_height = max(float(np.median(corners[:, 3, 1] - corners[:, 0, 1])) / _BINS_PER_LINE, 1.0)
    limit = MAX_SKEW_DEGREES + 1
    best = 0.0
    for reach, step in ((limit, 0.1), (0.2, 0.02)):
        angles = best + np.arange(-reach, reach + step / 2, step)
        scores = _rows_line_up(ends, angles, bin_height)
        # Several angles can tie; the middle one is the safest, and an untilted page stays at zero.
        best = float(np.median(angles[scores == scores.max()]))
    return math.radians(best)


def clean_text(text: str) -> str:
    """Repairs what a scan blurs in a known way; digits are never touched."""
    if _NUMERIC.fullmatch(text):
        text = _SPACED_SEPARATOR.sub(r"\1", text)
    return " ".join(_clean_word(word) for word in _GLUED_DATE.sub(r"\1 \2 \3", text).split())


def _clean_word(word: str) -> str:
    match = _AMOUNT.fullmatch(word)
    if match is None:
        return _UPI.sub("UPI/", word)
    minus = "-" if match[1] else ""
    return f"{minus}{match[2].replace('.', ',')}.{match[3]}{match[4] or ''}"


def _words(box: _Box, turn: np.ndarray, scale: float) -> list[Word]:
    """The box as single words; a word's place inside it follows from its share of the letters."""
    top_left, top_right, bottom_right, bottom_left = box.corners @ turn.T * scale
    x0, x1 = (top_left[0] + bottom_left[0]) / 2, (top_right[0] + bottom_right[0]) / 2
    y0, y1 = (top_left[1] + top_right[1]) / 2, (bottom_left[1] + bottom_right[1]) / 2
    text = clean_text(box.text)
    step = (x1 - x0) / max(len(text), 1)
    return [
        Word(m[0], float(x0 + m.start() * step), float(y0), float(x0 + m.end() * step), float(y1))
        for m in re.finditer(r"\S+", text)
    ]


def to_page(boxes: Sequence[_Box], number: int, width: int, height: int) -> PdfPage:
    """The recognised pieces as an upright page of A4 size."""
    if not boxes:
        raise StatementParseError(f"PDF_SCAN_UNREADABLE: no text was recognised on page {number}")
    tilt = _tilt(boxes)
    if abs(math.degrees(tilt)) > MAX_SKEW_DEGREES:
        raise StatementParseError(f"PDF_SCAN_UNREADABLE: page {number} is not upright")
    turn = np.array([[math.cos(tilt), math.sin(tilt)], [-math.sin(tilt), math.cos(tilt)]])
    scale = PAGE_POINTS / max(width, height)
    words = [word for box in boxes for word in _words(box, turn, scale)]
    return PdfPage(number, width * scale, height * scale, group_lines(words))


def read_scanned_pages(
    content: bytes, recognise: Callable[[np.ndarray, ThreadPoolExecutor], list[_Box]] | None = None
) -> tuple[PdfPage, ...]:
    """Every page is recognised, also those with selectable text: a scanner may have put it there."""
    pages: list[PdfPage] = []
    with open_document(content, MAX_PAGES) as doc, ThreadPoolExecutor(READERS) as pool:
        if doc.page_count > MAX_SCANNED_PAGES:
            raise StatementParseError(f"PDF_SCAN_TOO_LONG: a scan may have at most {MAX_SCANNED_PAGES} pages")
        recognise = recognise or _Recogniser()
        for number, source in enumerate(doc, start=1):
            image = _draw(source)
            pages.append(to_page(recognise(image, pool), number, image.shape[1], image.shape[0]))
    return tuple(pages)
