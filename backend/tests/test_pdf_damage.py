"""Damaged page data must be refused: a statement that silently loses rows is worse than a refused one."""

import re
from datetime import date

import fitz
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.password_vault import PDFPasswordVault
from app.ingestion.pdf_text import check_page_data, extract_pages
from app.ingestion.pdf_unlock import StatementUnlocker, _rewrite_unencrypted
from tests.pdf_damage import compress, cut_page_data, page_data_length
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows
from tests.test_pdf_unlock import BANKS, MASTER_KEY, PASSWORD, _parse, _pdf

STEP = 16


def _unlock(content: bytes) -> bytes:
    return StatementUnlocker(PDFPasswordVault(MASTER_KEY), typed=PASSWORD, saved_hex=None)(content)


def _cuts(content: bytes) -> range:
    return range(STEP, page_data_length(content) // 2, STEP)


@pytest.mark.parametrize("password", [None, PASSWORD], ids=["plain", "locked"])
@pytest.mark.parametrize("bank", BANKS)
def test_cut_page_data_is_always_refused(bank: str, password: str | None) -> None:
    content = compress(_pdf(bank), password)
    accepted = []

    for count in _cuts(content):
        try:
            _parse(_unlock(cut_page_data(content, count)))
        except StatementParseError:
            continue
        accepted.append(count)

    assert accepted == []


@pytest.mark.parametrize("password", [None, PASSWORD], ids=["plain", "locked"])
@pytest.mark.parametrize("bank", BANKS)
def test_undamaged_compressed_statement_is_still_read(bank: str, password: str | None) -> None:
    assert _parse(_unlock(compress(_pdf(bank), password))) == _parse(_pdf(bank))


def _with_text_in_a_form(content: bytes) -> bytes:
    """The same page drawn through a form object, the way some PDF writers lay out pages."""
    with fitz.open(stream=content, filetype="pdf") as source, fitz.open() as target:
        for page in source:
            target.new_page(width=page.rect.width, height=page.rect.height).show_pdf_page(
                page.rect, source, page.number
            )
        return target.tobytes(deflate=True)


def test_text_inside_a_form_is_read_when_whole_and_refused_when_cut() -> None:
    content = _with_text_in_a_form(_pdf("ICICI"))

    assert _parse(content) == _parse(_pdf("ICICI"))
    for count in _cuts(content):
        with pytest.raises(StatementParseError):
            extract_pages(cut_page_data(content, count))


def test_earlier_warnings_do_not_refuse_a_good_file() -> None:
    damaged = cut_page_data(compress(_pdf("SBI")), 96)
    with pytest.raises(StatementParseError):
        extract_pages(damaged)

    assert _parse(compress(_pdf("SBI"))) == _parse(_pdf("SBI"))


def test_locked_file_without_pages_is_refused() -> None:
    content = compress(_pdf("SBI"), PASSWORD)
    assert content.count(b"/Count 1") == 1

    with pytest.raises(StatementParseError, match="^PDF_NO_PAGES"):
        _unlock(content.replace(b"/Count 1", b"/Count 0"))


@pytest.mark.parametrize("password", [None, PASSWORD], ids=["plain", "locked"])
def test_page_pointing_at_missing_data_is_refused_as_damaged(password: str | None) -> None:
    content = compress(_pdf("SBI"), password)
    broken, changed = re.subn(
        rb"/Contents(\W+)(\d+) 0 R", lambda m: b"/Contents" + m[1] + b"9" * len(m[2]) + b" 0 R", content
    )
    assert changed == 1

    with pytest.raises(StatementParseError, match="^PDF_UNREADABLE"):
        extract_pages(_unlock(broken))


def _long_pdf(bank: str) -> bytes:
    start = date(2026, 1, 1)
    spec = StatementSpec(
        bank=bank, rows=sample_rows(80, start), opening_minor=1_000_000, start=start, end=date(2026, 12, 31)
    )
    return make_statement_pdf(spec)


def _point_last_page_at(content: bytes, target: bytes) -> bytes:
    """Rewrites the last page's content reference, padded so every file offset stays right."""
    last = list(re.finditer(rb"/Contents\W+\d+ 0 R\]?", content))[-1]
    return content[: last.start()] + target.ljust(last.end() - last.start()) + content[last.end() :]


@pytest.mark.parametrize(
    "target", [b"/Contents 1 0 R", b"/Contents[]", b""], ids=["no-stream", "empty", "gone"]
)
@pytest.mark.parametrize("password", [None, PASSWORD], ids=["plain", "locked"])
@pytest.mark.parametrize("bank", BANKS)
def test_a_page_that_vanished_is_refused(bank: str, password: str | None, target: bytes) -> None:
    content = compress(_long_pdf(bank), password)
    assert len(_parse(_unlock(content))) == 80

    with pytest.raises(StatementParseError, match="^PDF_(UNREADABLE|BLANK_PAGE)"):
        extract_pages(_unlock(_point_last_page_at(content, target)))


def test_a_page_without_any_text_is_refused() -> None:
    with fitz.open(stream=_pdf("SBI"), filetype="pdf") as doc:
        doc.new_page().draw_line((50, 50), (200, 50))
        content = doc.tobytes()

    with pytest.raises(StatementParseError, match="^PDF_BLANK_PAGE: page 2 "):
        extract_pages(content)


def test_a_repeated_warning_from_earlier_work_does_not_refuse_a_good_file() -> None:
    locked = compress(_pdf("SBI"), PASSWORD)
    for read in (_unlock, extract_pages):
        # MuPDF counts repeats and reports them later, so clearing its list alone is not enough.
        for _ in range(3):
            fitz.mupdf.fz_warn("harmless")
        read(locked if read is _unlock else compress(_pdf("SBI")))


def test_page_data_is_checked_before_the_file_is_rewritten() -> None:
    damaged = cut_page_data(compress(_pdf("SBI")), 96)
    with fitz.open(stream=damaged, filetype="pdf") as doc, pytest.raises(StatementParseError):
        check_page_data(doc)
    with fitz.open(stream=damaged, filetype="pdf") as doc, pytest.raises(StatementParseError):
        _rewrite_unencrypted(doc)


def test_a_warning_while_rewriting_refuses_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    original = fitz.Document.tobytes

    def noisy(doc: fitz.Document, **options: object) -> bytes:
        fitz.mupdf.fz_warn("aes padding out of range")
        return original(doc, **options)

    monkeypatch.setattr(fitz.Document, "tobytes", noisy)
    with fitz.open(stream=_pdf("SBI"), filetype="pdf") as doc, pytest.raises(StatementParseError):
        _rewrite_unencrypted(doc)


def _with_page_height(content: bytes, height: float) -> bytes:
    with fitz.open(stream=content, filetype="pdf") as doc:
        last = doc[-1]
        last.set_mediabox(fitz.Rect(0, last.rect.height - height, last.rect.width, last.rect.height))
        return doc.tobytes()


@pytest.mark.parametrize("bank", ["SBI", "ICICI"])
def test_rows_cut_off_by_a_smaller_page_are_refused(bank: str) -> None:
    content = _long_pdf(bank)
    whole = len(_parse(content))
    accepted = []

    for height in range(120, 842, 24):
        try:
            rows = _parse(_with_page_height(content, height))
        except StatementParseError:
            continue
        if len(rows) != whole:
            accepted.append(height)

    assert accepted == []


def test_words_without_an_amount_outside_the_page_are_ignored() -> None:
    with fitz.open(stream=_pdf("SBI"), filetype="pdf") as doc:
        doc[0].insert_text((50, -40), "Print job 12345")
        content = doc.tobytes()

    assert _parse(content) == _parse(_pdf("SBI"))
