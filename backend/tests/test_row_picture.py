"""Pictures of the printed row behind a running-balance error: drawn by the PDF worker, served by the API."""

import random
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import anyio
import fitz
import pytest

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.pdf_picture import draw_row
from app.ingestion.pdf_protocol import ReadRequest, RowSpot
from app.ingestion.pdf_reader import PdfReader
from tests.api_helpers import API, ApiEnv, build_env
from tests.statement_pdfs import (
    BODY_SIZE,
    FONT,
    StatementSpec,
    balances,
    format_inr,
    make_statement_pdf,
    sample_rows,
)
from tests.test_api_statements import MASTER_KEY, statement_csv, upload_ok
from tests.test_pdf_parsers import COLUMNS, build_pdf, closing_block, cont, parse, standard_rows

START, END = date(2026, 1, 1), date(2026, 1, 31)
PASSWORD = "Statement-Pass 2026"
MAX_SIDE = 1600
# The text lines of a row are at most this far apart; a neighbour's balance lies outside the band.
LINE_TOLERANCE = 3.0
LINE_MARGIN = 3.0  # the picture's margin above and below the row, in points
DESCENT = 0.207  # the descent of the font, as a share of its size
DATE_WORD = re.compile(r"\d{2}/\d{2}/\d{2}(\d{2})?")
# Every running balance of the sample rows stays positive, so each one prints in the same form.
POSITIVE_OPENING_MINOR = 50_000_000
ERROR_INDEX = 2  # 0-based, oldest first: the row whose printed balance is changed
NOT_FOUND = "PDF_ROW_NOT_FOUND"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key=MASTER_KEY, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


def _spec(bank: str = "HDFC", password: str | None = None) -> StatementSpec:
    return StatementSpec(
        bank=bank,
        rows=sample_rows(6, START, seed=3),
        opening_minor=POSITIVE_OPENING_MINOR,
        start=START,
        end=END,
        password=password,
    )


def _tampered(bank: str = "HDFC", password: str | None = None) -> tuple[bytes, str, str]:
    """A statement whose printed balance of ERROR_INDEX has its last digit moved on.

    Returns the file, the balance text it prints for that row now, and the balance it printed before.
    """
    spec = _spec(bank)
    original = format_inr(balances(spec)[ERROR_INDEX])
    doc = fitz.open(stream=make_statement_pdf(spec), filetype="pdf")
    hits = [(page, rect) for page in doc for rect in page.search_for(original)]
    assert len(hits) == 1, original
    page, rect = hits[0]
    printed = original[:-1] + str((int(original[-1]) + 1) % 10)
    page.add_redact_annot(rect)
    page.apply_redactions()
    # All digits are equally wide, so the column does not move; the baseline sits above the box bottom.
    page.insert_text(
        fitz.Point(rect.x0, rect.y1 - DESCENT * BODY_SIZE), printed, fontname=FONT, fontsize=BODY_SIZE
    )
    content = doc.tobytes()
    if password is not None:
        content = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password)
    doc.close()
    return content, printed, original


def _neighbour_texts() -> list[str]:
    running = balances(_spec())
    return [format_inr(running[index]) for index in (ERROR_INDEX - 1, ERROR_INDEX + 1)]


def _upload(env: ApiEnv, content: bytes, account_id: str | None = None, **form: str) -> Any:
    data = {"statement_kind": "BANK_PDF", **form}
    if account_id is not None:
        data["account_id"] = account_id
    return env.client.post(
        f"{API}/statements/upload",
        data=data,
        files={"file": ("statement.pdf", content, "application/pdf")},
    )


def _statement_with_error(env: ApiEnv, content: bytes, account_id: str | None = None, **form: str) -> str:
    response = _upload(env, content, account_id, **form)
    assert response.status_code == 201, response.text
    return response.json()["data"]["statement_id"]


def _error_id(env: ApiEnv, statement_id: str, row_index: int = ERROR_INDEX) -> str:
    errors = env.client.get(f"{API}/statements/{statement_id}/review").json()["data"]["import_errors"]
    matching = [error["id"] for error in errors if error["row_index"] == row_index]
    assert len(matching) == 1, errors
    return matching[0]


def _picture(env: ApiEnv, statement_id: str, error_id: str) -> Any:
    return env.client.get(f"{API}/statements/{statement_id}/import-errors/{error_id}/picture")


def _open(content: bytes, password: str | None = None) -> fitz.Document:
    doc = fitz.open(stream=content, filetype="pdf")
    if password is not None:
        assert doc.authenticate(password)
    return doc


def _clip_of(page: fitz.Page, printed: str) -> fitz.Rect:
    """The full page width, from the line that carries the balance down to the next row's date, with a margin.

    The row's wrapped description lines lie between the two, so they are inside the clip.
    """
    words = page.get_text("words")
    first = page.search_for(printed)[0].y1
    starts = [word[3] for word in words if DATE_WORD.fullmatch(word[4]) and word[3] > first + LINE_TOLERANCE]
    limit = min(starts) - LINE_TOLERANCE if starts else page.rect.y1
    lines = [word for word in words if first - LINE_TOLERANCE <= word[3] < limit]
    top, bottom = min(word[1] for word in lines), max(word[3] for word in lines)
    return fitz.Rect(page.rect.x0, top - LINE_MARGIN, page.rect.x1, bottom + LINE_MARGIN) & page.rect


def _expected_png(content: bytes, printed: str, password: str | None = None) -> tuple[int, int, bytes]:
    """The pixels of the row's clip, drawn here by the same renderer with the same scale."""
    doc = _open(content, password)
    try:
        page = next(p for p in doc if p.search_for(printed))
        clip = _clip_of(page, printed)
        scale = min(1598 / clip.width, 1598 / clip.height)
        pixmap = page.get_pixmap(
            matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csRGB, alpha=False, annots=False
        )
        return pixmap.width, pixmap.height, pixmap.samples
    finally:
        doc.close()


def _assert_is_the_printed_row(png: bytes, content: bytes, printed: str, password: str | None = None) -> None:
    decoded = fitz.Pixmap(png)
    width, height, samples = _expected_png(content, printed, password)
    assert (decoded.width, decoded.height) == (width, height)
    assert decoded.samples == samples
    doc = _open(content, password)
    try:
        page = next(p for p in doc if p.search_for(printed))
        clip = _clip_of(page, printed)
        assert clip.contains(page.search_for(printed)[0])
        for neighbour in _neighbour_texts():
            # Glyphs sit on the baseline; the font box around them may touch the margin.
            for rect in page.search_for(neighbour):
                assert not clip.y0 <= rect.y1 - DESCENT * BODY_SIZE <= clip.y1
    finally:
        doc.close()


# ------------------------------------------------------------------ the endpoint


def test_picture_shows_the_printed_row_of_the_wrong_balance(env: ApiEnv) -> None:
    content, printed, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))

    response = _picture(env, statement_id, _error_id(env, statement_id))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == "inline"
    _assert_is_the_printed_row(response.content, content, printed)


def test_newest_first_layout_picks_the_printed_row(env: ApiEnv) -> None:
    content, printed, _ = _tampered("ICICI")
    statement_id = _statement_with_error(env, content, env.account("ICICI"))

    response = _picture(env, statement_id, _error_id(env, statement_id))

    assert response.status_code == 200, response.text
    _assert_is_the_printed_row(response.content, content, printed)


def test_locked_statement_is_drawn_with_the_saved_password(env: ApiEnv) -> None:
    content, printed, _ = _tampered("HDFC", password=PASSWORD)
    account_id = env.account("HDFC")
    statement_id = _statement_with_error(
        env, content, account_id, pdf_password=PASSWORD, remember_pdf_password="true"
    )

    response = _picture(env, statement_id, _error_id(env, statement_id))

    assert response.status_code == 200, response.text
    _assert_is_the_printed_row(response.content, content, printed, PASSWORD)


def test_locked_statement_without_a_saved_password_asks_for_one(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC", password=PASSWORD)
    statement_id = _statement_with_error(env, content, pdf_password=PASSWORD)

    response = _picture(env, statement_id, _error_id(env, statement_id))

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "PDF_PASSWORD_REQUIRED"


def test_csv_statement_has_no_picture(env: ApiEnv) -> None:
    rows = [
        "02/11/2026,Salary,,5000.00,15000.00",
        "03/11/2026,Grocery,1200.50,,13000.00",
    ]
    statement_id = upload_ok(env, env.account("HDFC"), statement_csv(rows))
    error_id = _error_id(env, statement_id, row_index=1)

    response = _picture(env, statement_id, error_id)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "PICTURE_UNAVAILABLE"


def test_unknown_error_is_not_found(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))

    response = _picture(env, statement_id, "missing-error")

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_error_of_another_statement_is_not_found(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))
    other = upload_ok(env, env.account("HDFC"), statement_csv())
    error_id = _error_id(env, statement_id)

    response = _picture(env, other, error_id)

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_picture_requires_sign_in(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))
    error_id = _error_id(env, statement_id)

    response = env.anon.get(f"{API}/statements/{statement_id}/import-errors/{error_id}/picture")

    assert response.status_code == 401, response.text


def test_missing_stored_file_is_unavailable(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))
    stored = env.sql("SELECT storage_path FROM statements WHERE id = ?", (statement_id,))[0][0]
    (Path(env.settings.docs_dir) / stored).unlink()

    response = _picture(env, statement_id, _error_id(env, statement_id))

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "DOCUMENT_UNAVAILABLE"


def test_changed_balance_in_the_record_is_not_found(env: ApiEnv) -> None:
    content, _, _ = _tampered("HDFC")
    statement_id = _statement_with_error(env, content, env.account("HDFC"))
    error_id = _error_id(env, statement_id)
    with env.db() as conn:
        conn.execute(
            "UPDATE import_errors SET actual_running_balance_minor = actual_running_balance_minor + 1 "
            "WHERE id = ?",
            (error_id,),
        )

    response = _picture(env, statement_id, error_id)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == NOT_FOUND


def test_worker_refuses_a_picture_without_a_row() -> None:
    content, _, _ = _tampered("HDFC")

    with pytest.raises(StatementParseError, match="^PDF_READER_FAILED: "):
        anyio.run(PdfReader().draw_row, ReadRequest(content, "s.pdf", None, password_is_saved=False))


# ------------------------------------------------------------------ the drawing


def _spot_of(parsed: ParsedStatement, index: int = ERROR_INDEX) -> RowSpot:
    row = parsed.rows[index]
    return RowSpot(row.row_index, row.page_number, row.stated_running_balance_minor)


@pytest.mark.parametrize(
    "change",
    [
        lambda spot: replace(spot, stated_balance_minor=spot.stated_balance_minor + 1),
        lambda spot: replace(spot, page_number=spot.page_number + 1),
        lambda spot: replace(spot, row_index=99),
    ],
    ids=["balance changed", "page changed", "row missing"],
)
def test_spot_that_does_not_match_the_row_is_not_found(change) -> None:
    content, _, _ = _tampered("HDFC")
    parsed = parse(content)

    with pytest.raises(StatementParseError, match=f"^{NOT_FOUND}: "):
        draw_row(content, parsed, change(_spot_of(parsed)))


def test_row_without_a_band_is_not_found() -> None:
    content, _, _ = _tampered("HDFC")
    parsed = parse(content)
    rows = tuple(replace(r, band=None) if r.row_index == ERROR_INDEX else r for r in parsed.rows)

    with pytest.raises(StatementParseError, match=f"^{NOT_FOUND}: "):
        draw_row(content, replace(parsed, rows=rows), _spot_of(parsed))


def test_band_below_the_page_is_not_found() -> None:
    content, _, _ = _tampered("HDFC")
    parsed = parse(content)
    rows = tuple(
        replace(r, band=(2_000.0, 2_010.0)) if r.row_index == ERROR_INDEX else r for r in parsed.rows
    )

    with pytest.raises(StatementParseError, match=f"^{NOT_FOUND}: "):
        draw_row(content, replace(parsed, rows=rows), _spot_of(parsed))


def _png_side(png: bytes) -> tuple[int, int]:
    pixmap = fitz.Pixmap(png)
    return pixmap.width, pixmap.height


def test_picture_never_exceeds_the_largest_side() -> None:
    content, _, _ = _tampered("HDFC")
    parsed = parse(content)
    first = parsed.rows[0]
    rng = random.Random(7)
    bands = [(0.0, 842.0), (0.0, 1.0), (100.25, 101.75), (500.5, 512.0)]
    for _ in range(40):
        top = rng.uniform(0.0, 800.0)
        bands.append((top, top + rng.uniform(0.1, 40.0)))
    for band in bands:
        single = replace(parsed, rows=(replace(first, band=band),))
        png = draw_row(
            content, single, RowSpot(first.row_index, first.page_number, first.stated_running_balance_minor)
        )
        width, height = _png_side(png)
        assert 0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE, (band, width, height)


def test_wrapped_description_on_the_same_page_is_inside_the_band() -> None:
    rows = [*standard_rows("hdfc"), cont("hdfc", "WRAPPED TAIL")]
    head, tail = closing_block("hdfc", rows)
    content = build_pdf("hdfc", [*head, *rows, *tail])
    parsed = parse(content)
    target = next(r for r in parsed.rows if r.row_index == ERROR_INDEX)
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        first = doc[0].search_for("ATM")[0]
        tail_rect = doc[0].search_for("WRAPPED")[0]
    finally:
        doc.close()

    assert target.page_number == 1
    assert target.band[0] <= first.y0 and tail_rect.y1 <= target.band[1]


def test_description_wrapped_over_a_page_break_keeps_the_band_on_its_page() -> None:
    rows = standard_rows("hdfc")
    head, tail = closing_block("hdfc", rows)
    content = build_pdf("hdfc", [*head, *rows], [cont("hdfc", "WRAPPED TAIL"), *tail])
    parsed = parse(content)
    target = next(r for r in parsed.rows if r.row_index == ERROR_INDEX)
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        first = doc[0].search_for("ATM")[0]
        assert doc[1].search_for("WRAPPED")
        page_height = doc[0].rect.y1
    finally:
        doc.close()

    assert target.page_number == 1
    assert target.band[0] <= first.y0 and first.y1 <= target.band[1]
    assert target.band[1] < page_height


def test_wrapped_reference_line_is_inside_the_band() -> None:
    rows = [*standard_rows("hdfc"), ["", "", "WRAPREF", *[""] * (len(COLUMNS["hdfc"]) - 3)]]
    head, tail = closing_block("hdfc", rows)
    content = build_pdf("hdfc", [*head, *rows, *tail])
    target = next(r for r in parse(content).rows if r.row_index == ERROR_INDEX)
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        reference = doc[0].search_for("WRAPREF")[0]
    finally:
        doc.close()

    assert reference.y1 <= target.band[1]


def test_device_revoked_while_the_row_is_drawn_gets_no_picture(env: ApiEnv) -> None:
    content, _, _ = _tampered()
    statement_id = _statement_with_error(env, content)
    error_id = _error_id(env, statement_id)
    reader = env.app.state.pdf_reader

    class RevokingReader:
        async def draw_row(self, request: Any) -> bytes:
            picture = await reader.draw_row(request)
            with env.db() as conn:
                conn.execute("UPDATE devices SET is_revoked = 1 WHERE id = ?", (env.device_id,))
                conn.commit()
            return picture

    env.app.state.pdf_reader = RevokingReader()

    response = _picture(env, statement_id, error_id)

    assert response.status_code == 401, response.text
    assert response.headers["content-type"] == "application/json"
