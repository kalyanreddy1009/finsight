"""Scan recognition helpers: text cleaning, row layout and page limits. No recognition engine runs here."""

import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from types import SimpleNamespace

import fitz
import numpy as np
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_scan import (
    MIN_CONFIDENCE,
    _Box,
    _Recogniser,
    clean_text,
    read_scanned_pages,
    to_page,
    unread_ink,
)
from tests.scanned_pdfs import rendered_words, with_marks
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH = 1654, 2339
ROWS, COLUMNS = 6, 5
CELL_X, CELL_Y = 260, 300
HALF_WIDTH, HALF_HEIGHT = 60, 20


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("~1.76.720.21", "-1,76,720.21"),
        ("80.716.49", "80,716.49"),
        ("1,81.644.60Dr", "1,81,644.60Dr"),
        ("1, 234 .56 Dr", "1,234.56 Dr"),
        ("1Jan2026", "1 Jan 2026"),
        ("UPVCR/534", "UPI/CR/534"),
        ("01.01.26", "01.01.26"),
        ("50,000", "50,000"),
        ("10.5", "10.5"),
        ("99.60", "99.60"),
        ("UPI/DR/12", "UPI/DR/12"),
    ],
)
def test_clean_text_repairs_known_blurs_and_leaves_other_text(raw: str, cleaned: str) -> None:
    assert clean_text(raw) == cleaned


def _grid(angle_degrees: float) -> list[_Box]:
    """Boxes laid out in rows, with the whole page turned by the angle."""
    radians = math.radians(angle_degrees)
    turn = np.array([[math.cos(radians), -math.sin(radians)], [math.sin(radians), math.cos(radians)]])
    corners = np.array(
        [
            [-HALF_WIDTH, -HALF_HEIGHT],
            [HALF_WIDTH, -HALF_HEIGHT],
            [HALF_WIDTH, HALF_HEIGHT],
            [-HALF_WIDTH, HALF_HEIGHT],
        ],
        dtype=float,
    )
    boxes = []
    for row in range(ROWS):
        for column in range(COLUMNS):
            base = np.array([200 + column * CELL_X, 300 + row * CELL_Y], dtype=float)
            centre = turn @ base
            boxes.append(_Box(f"R{row}C{column}", corners @ turn.T + centre))
    return boxes


def _layout(angle_degrees: float) -> list[list[str]]:
    page = to_page(_grid(angle_degrees), 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)
    return [[word.text for word in line.words] for line in page.lines]


EXPECTED_ROWS = [[f"R{row}C{column}" for column in range(COLUMNS)] for row in range(ROWS)]


@pytest.mark.parametrize("angle", [0.4, -0.4, 1.2, -1.2, 3.0, -3.0])
def test_tilted_rows_are_put_back_into_rows_in_order(angle: float) -> None:
    page = to_page(_grid(angle), 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    assert [[word.text for word in line.words] for line in page.lines] == EXPECTED_ROWS
    for line in page.lines:
        tops = [word.y0 for word in line.words]
        assert max(tops) - min(tops) <= 1.5


def test_an_upright_page_keeps_its_positions() -> None:
    scale = 842.0 / max(PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)
    page = to_page(_grid(0.0), 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    first = page.lines[0].words[0]
    assert [[word.text for word in line.words] for line in page.lines] == EXPECTED_ROWS
    assert first.x0 == pytest.approx((200 - HALF_WIDTH) * scale)
    assert first.y0 == pytest.approx((300 - HALF_HEIGHT) * scale)


def test_a_page_turned_more_than_five_degrees_is_refused() -> None:
    with pytest.raises(StatementParseError) as refused:
        to_page(_grid(8.0), 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def test_a_page_with_no_boxes_is_refused() -> None:
    with pytest.raises(StatementParseError) as refused:
        to_page([], 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


def _blank_pdf(pages: int) -> bytes:
    doc = fitz.open()
    try:
        for _ in range(pages):
            doc.new_page()
        return doc.tobytes()
    finally:
        doc.close()


def _must_not_recognise(image: np.ndarray, pool: object) -> list[_Box]:
    raise AssertionError("a page was recognised before the length was checked")


def test_a_scan_of_more_than_ten_pages_is_refused_before_recognition() -> None:
    with pytest.raises(StatementParseError) as refused:
        read_scanned_pages(_blank_pdf(11), recognise=_must_not_recognise)

    assert str(refused.value).startswith("PDF_SCAN_TOO_LONG: ")


def test_each_page_is_drawn_and_its_boxes_become_the_page_text() -> None:
    pages = read_scanned_pages(_blank_pdf(1), recognise=lambda image, pool: _grid(0.0))

    assert len(pages) == 1
    assert pages[0].number == 1
    assert [[word.text for word in line.words] for line in pages[0].lines] == EXPECTED_ROWS


STATEMENT_START = date(2026, 1, 1)
AMOUNT_WORD = re.compile(r"\d[\d,]*\.\d{2}")


def _statement() -> bytes:
    spec = StatementSpec(
        bank="HDFC",
        rows=sample_rows(6, STATEMENT_START, seed=3),
        opening_minor=1_000_000,
        start=STATEMENT_START,
        end=date(2026, 1, 31),
    )
    return make_statement_pdf(spec)


def _missing_last_row(pairs: list[tuple]) -> tuple[list[_Box], list[_Box]]:
    """The boxes without the last table row, and that row's boxes."""
    last_amount = [key for key, box in pairs if AMOUNT_WORD.fullmatch(box.text)][-1]
    kept = [box for key, box in pairs if key != last_amount]
    missed = [box for key, box in pairs if key == last_amount]
    return kept, missed


@pytest.mark.parametrize("tilt", [0.0, 0.4])
def test_a_page_with_every_word_boxed_has_no_unread_ink(tilt: float) -> None:
    image, pairs = rendered_words(_statement(), tilt=tilt)

    assert unread_ink(image, [box for _, box in pairs]) == []


@pytest.mark.parametrize("contrast", [1.0, 0.2, 0.1])
@pytest.mark.parametrize("tilt", [0.0, 0.4])
def test_a_row_without_boxes_is_pointed_at(contrast: float, tilt: float) -> None:
    image, pairs = rendered_words(_statement(), tilt=tilt, contrast=contrast)
    kept, missed = _missing_last_row(pairs)

    points = unread_ink(image, kept)

    row_y = float(np.mean([box.corners[:, 1].mean() for box in missed]))
    row_height = float(np.median([box.corners[3, 1] - box.corners[0, 1] for box in missed]))
    assert any(abs(point[1] - row_y) <= row_height for point in points)


def test_ruled_lines_and_a_filled_circle_are_not_unread_ink() -> None:
    image, pairs = rendered_words(with_marks(_statement()))

    assert unread_ink(image, [box for _, box in pairs]) == []


def test_a_box_without_text_is_unread_at_its_height_and_is_no_word() -> None:
    blank = _Box("", np.array([[100, 500], [200, 500], [200, 540], [100, 540]], dtype=float))
    boxes = [*_grid(0.0), blank]

    page = to_page(boxes, 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    scale = 842.0 / max(PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)
    assert page.unread == pytest.approx((520 * scale,))
    assert "" not in [word.text for line in page.lines for word in line.words]


def test_a_page_with_only_textless_boxes_is_unreadable() -> None:
    blank = _Box("", np.array([[100, 500], [200, 500], [200, 540], [100, 540]], dtype=float))

    with pytest.raises(StatementParseError) as refused:
        to_page([blank], 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")


class _FakeReader:
    """Stands in for the text reader of one piece: its reading and its confidence."""

    def __init__(self, text: str, score: float) -> None:
        self._found = SimpleNamespace(txts=(text,), scores=(score,))

    def __call__(self, crop: np.ndarray) -> SimpleNamespace:
        return self._found


def _recogniser_reading(text: str, score: float) -> _Recogniser:
    recogniser = _Recogniser.__new__(_Recogniser)
    recogniser._local = threading.local()
    recogniser._local.reader = _FakeReader(text, score)
    return recogniser


CORNERS = np.array([[10, 10], [60, 10], [60, 30], [10, 30]], dtype=float)


@pytest.mark.parametrize(("text", "score"), [("Opening", MIN_CONFIDENCE - 0.01), ("   ", 0.99)])
def test_a_piece_read_unsurely_or_as_nothing_is_kept_as_unread(text: str, score: float) -> None:
    recogniser = _recogniser_reading(text, score)

    box = recogniser._read(np.zeros((40, 80, 3), np.uint8), CORNERS)

    assert box.text == ""
    assert np.array_equal(box.corners, CORNERS)


def test_a_confident_reading_is_kept_as_text() -> None:
    recogniser = _recogniser_reading("Opening", MIN_CONFIDENCE)

    assert recogniser._read(np.zeros((40, 80, 3), np.uint8), CORNERS).text == "Opening"


def test_a_page_with_a_thousand_boxes_is_too_complex() -> None:
    recogniser = _Recogniser.__new__(_Recogniser)
    recogniser._finder = lambda image: SimpleNamespace(boxes=np.zeros((1000, 4, 2)))

    with (
        ThreadPoolExecutor(1) as pool,
        pytest.raises(StatementParseError) as refused,
    ):
        recogniser(np.zeros((40, 80, 3), np.uint8), pool)

    assert str(refused.value).startswith("PDF_TOO_COMPLEX: ")


def _picture_pdf(rotation: int, overhang: float, text: str = "") -> bytes:
    """One page whose picture is the whole page, stuck out past the bottom edge by overhang points."""
    doc = fitz.open()
    try:
        page = doc.new_page(width=595, height=842)
        if text:
            page.insert_text((40, 100), text, fontsize=10)
            page.insert_text((40, 400), text, fontsize=10)
            return doc.tobytes()
        pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
        pixmap.clear_with(128)
        rect = page.rect
        page.insert_image(
            fitz.Rect(rect.x0, rect.y0, rect.x1, rect.y1 + overhang), pixmap=pixmap, keep_proportion=False
        )
        page.set_rotation(rotation)  # last, as a scanner stores it: the picture itself stays upright
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_an_image_reaching_past_the_page_edge_is_cut_off(rotation: int) -> None:
    with pytest.raises(StatementParseError) as refused:
        read_scanned_pages(_picture_pdf(rotation, overhang=20), recognise=_must_not_recognise)

    assert str(refused.value).startswith("PDF_SCAN_UNREADABLE: ")
    assert "cut off" in str(refused.value)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_an_image_exactly_on_the_page_is_read(rotation: int) -> None:
    pages = read_scanned_pages(_picture_pdf(rotation, overhang=0), recognise=lambda image, pool: _grid(0.0))

    assert len(pages) == 1


def test_a_row_without_a_box_is_listed_as_unread() -> None:
    pdf = _picture_pdf(0, overhang=0, text="Opening balance 1000.00")
    image, pairs = rendered_words(pdf)
    first_block = pairs[0][0][0]
    boxes = [box for key, box in pairs if key[0] == first_block]

    pages = read_scanned_pages(pdf, recognise=lambda picture, pool: boxes)

    assert pages[0].unread
    assert any(380 < point < 410 for point in pages[0].unread)


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("Balance as on1 Jan 2026 : 10,000.00", "Balance as on 1 Jan 2026 : 10,000.00"),
        ("Page1of 2", "Page 1 of 2"),
        ("Ref 12,34", "Ref 12,34"),
        ("Closing 1.234.56", "Closing 1,234.56"),
        ("Chg No", "Chq No"),
        ("Chg./Ref.No.", "Chq./Ref.No."),
        ("SMS Chg", "SMS Chg"),
        ("ATM WDL Chg 12Jan", "ATM WDL Chg 12Jan"),
        ("Chg No 000123", "Chg No 000123"),
    ],
)
def test_clean_text_repairs_labels_and_leaves_short_amounts_among_words(raw: str, cleaned: str) -> None:
    assert clean_text(raw) == cleaned


def test_a_page_of_dots_is_checked_for_unread_text_within_seconds() -> None:
    """Dotted paper has thousands of letter-sized shapes; comparing each with all others took minutes."""
    image = np.full((2340, 1654, 3), 255, np.uint8)
    for y in range(10, 2330, 20):
        for x in range(10, 1640, 14):
            image[y : y + 12, x : x + 8] = 0
    corners = np.array([[100, 500], [200, 500], [200, 520], [100, 520]], dtype=float)

    started = time.perf_counter()
    found = unread_ink(image, [_Box("one", corners)])

    assert len(found) > 1000
    assert time.perf_counter() - started < 20


def test_missed_ink_is_placed_like_the_text_beside_it_on_a_tilted_page() -> None:
    boxes = _grid(2.0)
    beside = boxes[COLUMNS - 1].corners.mean(axis=0)

    page = to_page(boxes, 1, PAGE_PIXELS_WIDE, PAGE_PIXELS_HIGH, missed=[beside])

    first_line = page.lines[0].words
    assert min(w.y0 for w in first_line) < page.unread[0] < max(w.y1 for w in first_line)
