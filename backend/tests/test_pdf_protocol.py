"""Messages between the server and the PDF worker. A reply is never trusted."""

import json
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.normalizer import RawParsedRow
from app.ingestion.parsers import BANK_PDF_PARSERS
from app.ingestion.pdf_protocol import (
    MAX_PAGE_NUMBER,
    PARSER_NAMES,
    BadReplyError,
    ReadRequest,
    ReadResult,
    decode_reply,
    decode_request,
    encode_error,
    encode_request,
    encode_result,
)
from app.ingestion.pdf_text import MAX_PAGES


def _result() -> ReadResult:
    rows = (
        RawParsedRow(0, 1, date(2026, 1, 2), "UPI/चाय \n 'quoted'", 100, 0, 900),
        RawParsedRow(1, 2, date(2026, 1, 3), "Salary", 0, 500, None),
    )
    parsed = ParsedStatement(
        "hdfc_pdf", "1", "HDFC Bank", None, date(2026, 1, 1), date(2026, 1, 31), 1000, 1400, "ab" * 32, rows
    )
    return ReadResult(parsed, was_locked=True)


@pytest.mark.parametrize("password", [None, "p\0ä "])
def test_request_survives_the_round_trip(password: str | None) -> None:
    request = ReadRequest(b"%PDF-\n\x00\xff\n", "a\nb.pdf", password, password_is_saved=True)

    assert decode_request(encode_request(request)) == request


def test_request_repr_shows_neither_password_nor_content() -> None:
    text = repr(ReadRequest(b"secret-content", "s.pdf", "secret-password", False))

    assert "secret" not in text


def test_result_survives_the_round_trip() -> None:
    assert decode_reply(encode_result(_result())) == _result()


def test_error_reply_is_raised_unchanged() -> None:
    detail = "PDF_BLANK_PAGE: page 2 has no text"

    with pytest.raises(StatementParseError) as refused:
        decode_reply(encode_error(detail))

    assert str(refused.value) == detail
    assert not isinstance(refused.value, BadReplyError)


def test_constants_match_the_parsers() -> None:
    assert PARSER_NAMES == {p.name for p in BANK_PDF_PARSERS if p.name != "pdf_unknown"}
    assert MAX_PAGE_NUMBER == MAX_PAGES


def _edited(path: tuple[Any, ...], value: Any) -> bytes:
    message = json.loads(encode_result(_result()))
    target = message
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return json.dumps(message).encode()


PARSED = ("result", "parsed")
ROW = (*PARSED, "rows", 0)
BAD_REPLIES = {
    "empty": b"",
    "not json": b"hello",
    "not utf-8": b"\xff\xfe\x00",
    "deeply nested": b"[" * 100_000,
    "a list": b"[]",
    "no known key": b"{}",
    "both keys": b'{"error": "PDF_X: y", "result": {}}',
    "duplicate key": b'{"error": "PDF_X: y", "error": "PDF_X: y"}',
    "unknown code": encode_error("BOOM: y"),
    "code without detail": encode_error("PDF_UNREADABLE"),
    "multi-line error": encode_error("PDF_X: a\nb"),
    "long error": encode_error("PDF_X: " + "a" * 300),
    "error not text": b'{"error": 5}',
    "extra key": _edited((*PARSED, "extra"), 1),
    "extra row key": _edited((*ROW, "extra"), 1),
    "was_locked not bool": _edited(("result", "was_locked"), 1),
    "unknown parser": _edited((*PARSED, "parser_name"), "pdf_unknown"),
    "parser name not text": _edited((*PARSED, "parser_name"), ["hdfc_pdf"]),
    "compact date": _edited((*PARSED, "statement_start_date"), "20260101"),
    "impossible date": _edited((*ROW, "tx_date"), "2026-02-30"),
    "bool amount": _edited((*ROW, "debit_minor"), True),
    "float amount": _edited((*ROW, "debit_minor"), 100.0),
    "negative debit": _edited((*ROW, "debit_minor"), -1),
    "both amounts": _edited((*ROW, "credit_minor"), 1),
    "huge balance": _edited((*PARSED, "closing_balance_minor"), 10**15 + 1),
    "null balance": _edited((*PARSED, "opening_balance_minor"), None),
    "row index gap": _edited((*ROW, "row_index"), 1),
    "page zero": _edited((*ROW, "page_number"), 0),
    "page too high": _edited((*ROW, "page_number"), 101),
    "long description": _edited((*ROW, "raw_description"), "a" * 20_001),
    "lone surrogate": _edited((*ROW, "raw_description"), "\ud800"),
    "rows not a list": _edited((*PARSED, "rows"), {}),
    "no rows": _edited((*PARSED, "rows"), []),
}


@pytest.mark.parametrize("data", BAD_REPLIES.values(), ids=BAD_REPLIES.keys())
def test_bad_reply_is_refused(data: bytes) -> None:
    with pytest.raises(BadReplyError, match="^PDF_READER_FAILED: "):
        decode_reply(data)


def test_too_many_rows_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.ingestion.pdf_protocol.MAX_ROWS", 1)

    with pytest.raises(BadReplyError):
        decode_reply(encode_result(_result()))


def test_scan_flag_survives_the_round_trip() -> None:
    scanned = ReadResult(replace(_result().parsed, from_scan=True), was_locked=False)

    assert decode_reply(encode_result(scanned)) == scanned


def test_unstated_closing_balance_survives_the_round_trip() -> None:
    unstated = ReadResult(replace(_result().parsed, closing_is_stated=False), was_locked=False)

    assert decode_reply(encode_result(unstated)) == unstated
