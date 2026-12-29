"""Draws the printed row of a bank statement as a PNG. Worker only: this module imports the PDF library."""

import fitz

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.normalizer import RawParsedRow
from app.ingestion.pdf_protocol import MAX_PICTURE_SIDE, RowSpot
from app.ingestion.pdf_text import MAX_PAGES, open_document

BAND_MARGIN = 3.0
# Pixel edges are rounded outwards, which can add a pixel on each side: the target leaves room for that.
PICTURE_TARGET_SIDE = MAX_PICTURE_SIDE - 2
_NOT_FOUND = "PDF_ROW_NOT_FOUND: the row could not be found in the file"


def _row(parsed: ParsedStatement, spot: RowSpot) -> RawParsedRow:
    row = next((r for r in parsed.rows if r.row_index == spot.row_index), None)
    if row is None or row.band is None:
        raise StatementParseError(_NOT_FOUND)
    if row.page_number != spot.page_number or row.stated_running_balance_minor != spot.stated_balance_minor:
        raise StatementParseError(_NOT_FOUND)
    return row


def _clip(page: fitz.Page, band: tuple[float, float]) -> fitz.Rect:
    top, bottom = band
    clip = fitz.Rect(page.rect.x0, top - BAND_MARGIN, page.rect.x1, bottom + BAND_MARGIN) & page.rect
    if clip.is_empty:
        raise StatementParseError(_NOT_FOUND)
    return clip


def draw_row(content: bytes, parsed: ParsedStatement, spot: RowSpot) -> bytes:
    """The PNG of the printed row named by spot, drawn from the unlocked file content."""
    row = _row(parsed, spot)
    with open_document(content, MAX_PAGES) as doc:
        page = doc[spot.page_number - 1]
        clip = _clip(page, row.band)
        scale = min(PICTURE_TARGET_SIDE / clip.width, PICTURE_TARGET_SIDE / clip.height)
        pixmap = page.get_pixmap(
            matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csRGB, alpha=False, annots=False
        )
        return pixmap.tobytes("png")
