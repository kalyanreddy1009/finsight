import fitz
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_text import MAX_PAGES, extract_first_page, extract_pages

SENTENCE = "A sentence that is comfortably longer than forty characters in total"


def _pdf(*page_texts: str, image_on: int | None = None, rotation: int = 0, **save) -> bytes:
    doc = fitz.open()
    for number, text in enumerate(page_texts, start=1):
        page = doc.new_page(width=595, height=842)
        if text:
            page.insert_text((30, 100), text, fontsize=8)
        if number == image_on:
            pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
            pixmap.clear_with(128)
            page.insert_image(fitz.Rect(30, 200, 500, 700), pixmap=pixmap)
        page.set_rotation(rotation)
    content = doc.tobytes(**save)
    doc.close()
    return content


def _code(content: bytes, **kwargs) -> str:
    with pytest.raises(StatementParseError) as caught:
        extract_pages(content, **kwargs)
    return str(caught.value).split(":")[0]


def test_words_on_one_baseline_form_a_line_sorted_left_to_right():
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((300, 100), "right", fontsize=8)
    page.insert_text((30, 100.8), "left", fontsize=8)
    page.insert_text((30, 130), "below", fontsize=8)

    (result,) = extract_pages(doc.tobytes())

    assert [[w.text for w in line.words] for line in result.lines] == [["left", "right"], ["below"]]
    assert (result.number, result.width, result.height) == (1, 595, 842)


@pytest.mark.parametrize(
    "content",
    [b"%PDF-1.7\ngarbage", b"%PDF-1.7", b"", b"not a pdf at all"],
)
def test_corrupt_content_is_unreadable_and_quiet(content, capfd):
    assert _code(content) in {"PDF_UNREADABLE", "PDF_NO_PAGES"}
    assert capfd.readouterr().err == ""


def test_truncated_file_is_refused_rather_than_repaired():
    content = _pdf(SENTENCE, SENTENCE, SENTENCE)

    assert _code(content[: len(content) - 60]) == "PDF_UNREADABLE"


def test_password_protected_file():
    content = _pdf(SENTENCE, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")

    assert _code(content) == "PDF_PASSWORD_REQUIRED"


def test_owner_password_only_file_opens():
    content = _pdf(SENTENCE, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner")

    assert len(extract_pages(content)) == 1


def test_page_limit():
    content = _pdf(*[SENTENCE] * 3)

    assert MAX_PAGES == 100
    assert _code(content, max_pages=2) == "PDF_TOO_MANY_PAGES"


def test_scanned_page_is_named():
    content = _pdf(SENTENCE, "tiny", image_on=2)

    with pytest.raises(StatementParseError, match="PDF_SCANNED: page 2"):
        extract_pages(content)


def test_nearly_blank_page_without_images_and_text_page_with_image_are_fine():
    assert len(extract_pages(_pdf(SENTENCE, "end"))) == 2
    assert len(extract_pages(_pdf(SENTENCE, image_on=1))) == 1


def test_rotated_page_is_refused():
    assert _code(_pdf(SENTENCE, rotation=90)) == "PDF_ROTATED_PAGE"


def test_first_page_only_ignores_later_pages():
    content = _pdf(SENTENCE, "tiny", image_on=2)

    assert extract_first_page(content).number == 1


def _page_with_words(*counts: int) -> bytes:
    doc = fitz.open()
    for count in counts:
        page = doc.new_page(width=595, height=842)
        for start in range(0, count, 100):
            page.insert_text((10, 10 + start // 100 * 8), "a " * min(100, count - start), fontsize=4)
    return doc.tobytes()


def test_a_page_with_too_many_words_is_too_complex():
    assert len(extract_pages(_page_with_words(5_000))) == 1
    assert _code(_page_with_words(5_001)) == "PDF_TOO_COMPLEX"


def test_a_document_with_too_many_words_is_too_complex():
    assert _code(_page_with_words(*[4_800] * 21)) == "PDF_TOO_COMPLEX"


def test_image_share_is_the_fraction_of_the_page_covered_by_images():
    (page,) = extract_pages(_pdf(SENTENCE, image_on=1))
    (blank,) = extract_pages(_pdf(SENTENCE))

    assert page.image_share == pytest.approx(470 * 470 / (595 * 842), abs=0.01)
    assert blank.image_share == 0


def test_a_failure_inside_the_pdf_library_is_reported_as_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    content = _pdf(SENTENCE)

    def overflow(*_: object, **__: object) -> None:
        raise RuntimeError("code=5: exception stack overflow!")

    monkeypatch.setattr(fitz.Page, "get_text", overflow)

    with pytest.raises(StatementParseError, match="^PDF_UNREADABLE"):
        extract_pages(content)


@pytest.mark.parametrize("step", ["get_text", "get_contents"])
def test_an_allocation_failure_is_not_reported_as_damage(monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    content = _pdf(SENTENCE)

    def starve(*_: object, **__: object) -> None:
        raise RuntimeError("code=1: malloc (4096 bytes) failed")

    monkeypatch.setattr(fitz.Page, step, starve)

    with pytest.raises(StatementParseError, match="^PDF_TOO_COMPLEX"):
        extract_pages(content)


def test_an_allocation_warning_refuses_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    content = _pdf(SENTENCE)
    original = fitz.Page.get_text

    def starved(page: fitz.Page, *args: object, **kwargs: object) -> object:
        fitz.mupdf.fz_warn("calloc (64 x 8 bytes) failed")
        return original(page, *args, **kwargs)

    monkeypatch.setattr(fitz.Page, "get_text", starved)

    with pytest.raises(StatementParseError, match="^PDF_TOO_COMPLEX"):
        extract_pages(content)


def _picture(page: fitz.Page, rect: fitz.Rect) -> None:
    pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
    pixmap.clear_with(128)
    page.insert_image(rect, pixmap=pixmap, keep_proportion=False)


def _one_page(draw) -> bytes:
    doc = fitz.open()
    try:
        page = doc.new_page(width=595, height=842)
        draw(page)
        return doc.tobytes()
    finally:
        doc.close()


def test_a_full_image_over_text_is_a_scan():
    def draw(page: fitz.Page) -> None:
        page.insert_text((30, 100), SENTENCE, fontsize=8)
        _picture(page, page.rect)

    assert _code(_one_page(draw)) == "PDF_SCANNED"


def test_a_full_image_with_invisible_text_is_a_scan():
    def draw(page: fitz.Page) -> None:
        _picture(page, page.rect)
        page.insert_text((30, 100), SENTENCE, fontsize=8, render_mode=3)

    assert _code(_one_page(draw)) == "PDF_SCANNED"


def test_a_full_background_image_drawn_before_text_is_read_as_text():
    def draw(page: fitz.Page) -> None:
        _picture(page, page.rect)
        page.insert_text((30, 100), SENTENCE, fontsize=8)

    assert extract_pages(_one_page(draw))[0].lines


def test_a_small_logo_after_text_is_read_as_text():
    def draw(page: fitz.Page) -> None:
        page.insert_text((30, 100), SENTENCE, fontsize=8)
        _picture(page, fitz.Rect(30, 30, 90, 70))

    assert extract_pages(_one_page(draw))[0].lines


def test_a_rotated_scanned_page_is_a_scan():
    def draw(page: fitz.Page) -> None:
        page.set_rotation(90)
        _picture(page, page.rect)

    assert _code(_one_page(draw)) == "PDF_SCANNED"


def test_a_rotated_text_page_is_still_refused_as_rotated():
    def draw(page: fitz.Page) -> None:
        page.set_rotation(90)
        page.insert_text((30, 100), SENTENCE, fontsize=8)

    assert _code(_one_page(draw)) == "PDF_ROTATED_PAGE"


def test_a_see_through_watermark_over_text_is_read_as_text():
    def draw(page: fitz.Page) -> None:
        page.insert_text((30, 100), SENTENCE, fontsize=8)
        mark = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 1)
        mark.clear_with(30)
        page.insert_image(page.rect, pixmap=mark, keep_proportion=False)

    assert extract_pages(_one_page(draw))[0].lines


@pytest.mark.parametrize("rotation", [0, 90])
def test_image_strips_that_together_hide_the_text_are_a_scan(rotation: int):
    def draw(page: fitz.Page) -> None:
        page.insert_text((30, 100), SENTENCE, fontsize=8)
        for top in (0, 281, 562):
            _picture(page, fitz.Rect(0, top, 595, top + 280))
        page.set_rotation(rotation)

    assert _code(_one_page(draw)) == "PDF_SCANNED"


def test_a_solid_image_under_a_watermark_of_the_same_size_still_hides_the_text():
    def draw(page: fitz.Page) -> None:
        page.insert_text((30, 100), SENTENCE, fontsize=8)
        _picture(page, page.rect)
        mark = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), 1)
        mark.clear_with(30)
        page.insert_image(page.rect, pixmap=mark, keep_proportion=False)

    assert _code(_one_page(draw)) == "PDF_SCANNED"
