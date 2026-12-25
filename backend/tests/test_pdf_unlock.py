"""Unlocking password-protected bank statements before they are parsed."""

from datetime import date

import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.password_vault import PDFPasswordVault
from app.ingestion.pdf_unlock import StatementUnlocker, needs_password
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

MASTER_KEY = bytes(range(32))
OTHER_KEY = bytes(range(1, 33))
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


def _vault() -> PDFPasswordVault:
    return PDFPasswordVault(MASTER_KEY)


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
    unlocker = StatementUnlocker(_vault(), typed=None, saved_hex=None)

    assert unlocker(content) is content


def test_non_pdf_bytes_are_returned_unchanged() -> None:
    content = b"date,description,debit,credit,balance\n"

    assert StatementUnlocker(_vault(), typed=PASSWORD, saved_hex=None)(content) is content
    assert needs_password(content) is False


@pytest.mark.parametrize("bank", BANKS)
def test_typed_password_gives_the_same_rows_as_the_plain_file(bank: str) -> None:
    locked = _pdf(bank, password=PASSWORD)

    unlocked = StatementUnlocker(_vault(), typed=PASSWORD, saved_hex=None)(locked)

    assert needs_password(locked) is True
    assert needs_password(unlocked) is False
    assert _parse(unlocked) == _parse(_pdf(bank))


def test_saved_password_gives_the_same_rows_as_the_plain_file() -> None:
    vault = _vault()
    locked = _pdf("ICICI", password=PASSWORD)

    unlocked = StatementUnlocker(vault, typed=None, saved_hex=vault.encrypt_password_rule(PASSWORD))(locked)

    assert _parse(unlocked) == _parse(_pdf("ICICI"))


def test_locked_file_without_any_password_is_refused() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed=None, saved_hex=None)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_REQUIRED"


def test_wrong_typed_password_is_refused() -> None:
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed="not-the-password", saved_hex=None)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


def test_wrong_saved_password_is_refused() -> None:
    vault = _vault()
    locked = _pdf(password=PASSWORD)
    saved = vault.encrypt_password_rule("not-the-password")

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(vault, typed=None, saved_hex=saved)(locked)

    assert _code(refused.value) == "PDF_SAVED_PASSWORD_WRONG"


def test_saved_password_encrypted_under_another_key_is_refused() -> None:
    locked = _pdf(password=PASSWORD)
    saved = PDFPasswordVault(OTHER_KEY).encrypt_password_rule(PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed=None, saved_hex=saved)(locked)

    assert _code(refused.value) == "PDF_SAVED_PASSWORD_WRONG"


def test_typed_password_wins_over_saved_and_does_not_fall_back() -> None:
    vault = _vault()
    locked = _pdf(password=PASSWORD)
    saved = vault.encrypt_password_rule(PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(vault, typed="not-the-password", saved_hex=saved)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


@pytest.mark.parametrize("password", ["Pässwörd-ñ 7", "trailing space "])
def test_password_is_used_exactly_as_typed(password: str) -> None:
    locked = _pdf(password=password)
    near_miss = password.rstrip() if password.endswith(" ") else password + " "

    unlocked = StatementUnlocker(_vault(), typed=password, saved_hex=None)(locked)

    assert _parse(unlocked) == _parse(_pdf())
    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed=near_miss, saved_hex=None)(locked)
    assert _code(refused.value) == "PDF_PASSWORD_WRONG"


def test_truncated_locked_file_never_yields_rows() -> None:
    locked = _pdf(password=PASSWORD)
    truncated = locked[: len(locked) // 2]

    with pytest.raises(StatementParseError):
        _parse(StatementUnlocker(_vault(), typed=PASSWORD, saved_hex=None)(truncated))


def test_damaged_locked_file_is_not_silently_repaired() -> None:
    damaged = _with_broken_xref(_pdf(password=PASSWORD))

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed=PASSWORD, saved_hex=None)(damaged)

    assert _code(refused.value) == "PDF_UNREADABLE"


def test_error_messages_never_contain_the_password() -> None:
    canary = "Canary-z9Q-leak"
    locked = _pdf(password=PASSWORD)
    saved = PDFPasswordVault(OTHER_KEY).encrypt_password_rule(canary)
    attempts = [
        StatementUnlocker(_vault(), typed=canary, saved_hex=None),
        StatementUnlocker(_vault(), typed=None, saved_hex=saved),
        StatementUnlocker(_vault(), typed=None, saved_hex=None),
    ]

    for unlocker in attempts:
        with pytest.raises(StatementParseError) as refused:
            unlocker(locked)
        assert canary not in repr(refused.value)
        assert refused.value.__cause__ is None
        assert refused.value.__context__ is None or refused.value.__suppress_context__


def test_password_with_a_nul_character_is_refused() -> None:
    # The PDF library stops reading a password at NUL, so "right" + NUL + anything would open the file.
    locked = _pdf(password=PASSWORD)

    with pytest.raises(StatementParseError) as refused:
        StatementUnlocker(_vault(), typed=PASSWORD + "\0junk", saved_hex=None)(locked)

    assert _code(refused.value) == "PDF_PASSWORD_WRONG"
