"""Unlocking password-protected bank statements before they are parsed."""

from datetime import date

import fitz
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pdf_unlock import StatementUnlocker, needs_password
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

START, END = date(2026, 1, 1), date(2026, 1, 31)
PASSWORD = "Statement-Pass 2026"
FILENAME = "statement.pdf"
BANKS = ("SBI", "HDFC", "ICICI", "AXIS")


def _pdf(bank: str = "HDFC", password: str | None = None, seed: int = 3) -> bytes:
    rows = sample_rows(6, START, seed=seed)
    spec = StatementSpec(
        bank=bank, rows=rows, opening_minor=1_000_000, start=START, end=END, password=password
    )
    return make_statement_pdf(spec)


def _parse(content: bytes) -> tuple:
    parsers = [p for p in BANK_PDF_PARSERS if p.can_parse(content, FILENAME)]
    if not parsers:
        raise StatementParseError("NO_PARSER: no parser recognises this statement")
    return parsers[0].parse(content, FILENAME).rows


def _code(exc: StatementParseError) -> str:
    return str(exc).partition(":")[0]


def _with_broken_xref(content: bytes) -> bytes:
    head, marker, _ = content.rpartition(b"startxref")
    return head + marker + b"\n9\n%%EOF\n"


def test_plain_pdf_is_returned_unchanged() -> None:
    content = _pdf()
    unlocker = StatementUnlocker(None, False)

    assert unlocker(content) is content


def test_non_pdf_bytes_are_returned_unchanged() -> None:
    content = b"date,description,debit,credit,balance\n"

    assert StatementUnlocker(PASSWORD, False)(content) is content
    assert needs_password(content) is False


@pytest.mark.parametrize("bank", BANKS)
def test_typed_password_gives_the_same_rows_as_the_plain_file(bank: str) -> None:
    locked = _pdf(bank, password=PASSWORD)

    unlocked = StatementUnlocker(PASSWORD, False)(locked)

    assert needs_password(locked) is True
    assert needs_password(unlocked) is False
    assert _parse(unlocked) == _parse(_pdf(bank))


def test_saved_password_gives_the_same_rows_as_the_plain_file() -> None:
    locked = _pdf("ICICI", password=PASSWORD)

    unlocked = StatementUnlocker(PASSWORD, True)(locked)

    assert _parse(unlocked) == _parse(_pdf("ICICI"))


def test_locked_file_without_any_password_is_refused() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(None, False)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_REQUIRED"


def test_wrong_typed_password_is_refused() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker("not-the-password", False)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


def test_wrong_saved_password_is_refused() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker("not-the-password", True)(locked)

    assert _code(refused.value) == "PDF_SAVED_PASSWORD_WRONG"


def test_saved_password_that_cannot_be_decrypted_is_refused_for_a_locked_file() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(None, True)(locked)

    assert _code(refused.value) == "PDF_SAVED_PASSWORD_WRONG"


def test_unlocked_file_passes_through_when_the_saved_password_cannot_be_decrypted() -> None:
    content = _pdf()

    assert StatementUnlocker(None, True)(content) is content


@pytest.mark.parametrize("password", ["Pässwörd-ñ 7", "trailing space "])
def test_password_is_used_exactly_as_typed(password: str) -> None:
    locked = _pdf(password=password)
    near_miss = password.rstrip() if password.endswith(" ") else password + " "

    unlocked = StatementUnlocker(password, False)(locked)

    assert _parse(unlocked) == _parse(_pdf())
    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(near_miss, False)(locked)
    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


def test_truncated_locked_file_never_yields_rows() -> None:
    locked = _pdf(password=PASSWORD)
    truncated = locked[: len(locked) // 2]

    with pytest.raises(StatementParseError):
        _parse(StatementUnlocker(PASSWORD, False)(truncated))


def test_damaged_locked_file_is_not_silently_repaired() -> None:
    damaged = _with_broken_xref(_pdf(password=PASSWORD))

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(PASSWORD, False)(damaged)

    assert _code(refused.value) == "PDF_UNREADABLE"


def test_error_messages_never_contain_the_password() -> None:
    canary = "Canary-z9Q-leak"
    locked = _pdf(password=PASSWORD)
    attempts = [
        StatementUnlocker(canary, False),
        StatementUnlocker(canary, True),
        StatementUnlocker(None, False),
    ]

    for unlocker in attempts:
        with pytest.raises(StatementParseError) as refused:
            unlocker(locked)
        assert canary not in repr(refused.value) + repr(unlocker)
        assert refused.value.__cause__ is None
        assert refused.value.__context__ is None or refused.value.__suppress_context__


def test_password_with_a_nul_character_is_refused() -> None:
    # The PDF library stops reading a password at NUL, so "right" + NUL + anything would open the file.
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(PASSWORD + "\0junk", False)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


@pytest.mark.parametrize("saved", [False, True])
def test_aes_256_file_is_unlocked(saved: bool) -> None:
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "Opening balance 1000.00")
        locked = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=PASSWORD, owner_pw="owner")

    unlocked = StatementUnlocker(PASSWORD, saved)(locked)

    with fitz.open(stream=unlocked, filetype="pdf") as doc:
        assert doc.is_encrypted is False
        assert "Opening balance" in doc[0].get_text()
