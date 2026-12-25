"""Damaged page data must be refused: a statement that silently loses rows is worse than a refused one."""

import re

import fitz
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.password_vault import PDFPasswordVault
from app.ingestion.pdf_text import extract_pages
from app.ingestion.pdf_unlock import StatementUnlocker
from tests.pdf_damage import compress, cut_page_data, page_data_length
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
