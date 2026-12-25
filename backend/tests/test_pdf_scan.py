"""Scan recognition helpers: text cleaning, row layout and page limits. No recognition engine runs here."""

import math

import fitz
import numpy as np
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_scan import _Box, clean_text, read_scanned_pages, to_page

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
