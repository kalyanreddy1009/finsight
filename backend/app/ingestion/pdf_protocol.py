"""Messages between the server and the PDF worker process.

The reply comes from a process that has just read an untrusted file, so it is checked field by field.
"""

import base64
import binascii
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from app.ingestion.base_parser import ParsedStatement, StatementParseError
from app.ingestion.cas.models import CasFlow, CasScheme, CasStatement
from app.ingestion.csv_parser import MAX_DATA_ROWS
from app.ingestion.normalizer import RawParsedRow

PARSER_NAMES = frozenset({"sbi_pdf", "hdfc_pdf", "icici_pdf", "axis_pdf"})
MAX_ROWS = MAX_DATA_ROWS
MAX_PAGE_NUMBER = 100
MAX_MINOR = 10**15
MAX_DESCRIPTION_CHARS = 20_000
MAX_FIELD_CHARS = 128
MAX_ERROR_CHARS = 300
MAX_SCHEMES = 500
MAX_NAME_CHARS = 200
CAS_KINDS = frozenset({"BUY", "SELL", "DIVIDEND_PAYOUT", "DIVIDEND_REINVEST"})
MAX_UNITS_MICRO = 10**17
MAX_NAV_MICRO = 10**15
MAX_PICTURE_BYTES = 2 * 1024 * 1024
MAX_PICTURE_SIDE = 1600
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_ERROR = re.compile(r"(PDF_[A-Z_]+|CAS_[A-Z_]+|NO_PARSER): [^\r\n]*")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_FOLIO = re.compile(r"[0-9A-Za-z]+(/[0-9A-Za-z]+)?")


class BadReplyError(StatementParseError):
    """The worker's reply is not one a healthy worker can send."""

    def __init__(self) -> None:
        super().__init__("PDF_READER_FAILED: the file could not be read safely")


@dataclass(frozen=True)
class RowSpot:
    """The printed row a picture is drawn of: its index, page and the balance the statement prints for it."""

    row_index: int
    page_number: int
    stated_balance_minor: int


@dataclass(frozen=True)
class ReadRequest:
    """``password_is_saved`` without a password means the saved one could not be decrypted."""

    content: bytes = field(repr=False)
    filename: str
    password: str | None = field(repr=False)
    password_is_saved: bool
    row: RowSpot | None = None


@dataclass(frozen=True)
class ReadResult:
    parsed: ParsedStatement
    was_locked: bool


def encode_request(request: ReadRequest) -> bytes:
    """One JSON header line, then the raw file."""
    header = {
        "filename": request.filename,
        "password": request.password,
        "password_is_saved": request.password_is_saved,
        "row": None if request.row is None else asdict(request.row),
    }
    return json.dumps(header).encode("ascii") + b"\n" + request.content


def decode_request(data: bytes) -> ReadRequest:
    line, _, content = data.partition(b"\n")
    header = json.loads(line)
    row = None if header["row"] is None else RowSpot(**header["row"])
    return ReadRequest(content, header["filename"], header["password"], header["password_is_saved"], row)


def encode_result(result: ReadResult) -> bytes:
    parsed = asdict(result.parsed)
    # The printed band is for drawing pictures only; the text reply keeps its format.
    parsed["rows"] = [{key: value for key, value in row.items() if key != "band"} for row in parsed["rows"]]
    body = {"parsed": parsed, "was_locked": result.was_locked}
    return json.dumps({"result": body}, default=date.isoformat).encode("ascii")


def encode_picture_result(png: bytes) -> bytes:
    body = {"png": base64.b64encode(png).decode("ascii")}
    return json.dumps({"result": body}).encode("ascii")


def encode_error(detail: str) -> bytes:
    return json.dumps({"error": detail}).encode("ascii")


def _require(condition: bool) -> None:
    if not condition:
        raise BadReplyError()


def _text(value: Any, limit: int = MAX_FIELD_CHARS) -> str:
    _require(isinstance(value, str) and len(value) <= limit)
    try:
        value.encode("utf-8")  # a lone surrogate cannot be stored
    except UnicodeEncodeError:
        raise BadReplyError() from None
    return value


def _optional_text(value: Any) -> str | None:
    return None if value is None else _text(value)


def _integer(value: Any, low: int = -MAX_MINOR, high: int = MAX_MINOR) -> int:
    _require(type(value) is int and low <= value <= high)
    return value


def _optional_integer(value: Any) -> int | None:
    return None if value is None else _integer(value)


def _date(value: Any) -> date:
    _require(isinstance(value, str) and _ISO_DATE.fullmatch(value) is not None)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BadReplyError() from None


def _object(value: Any, checks: dict[str, Callable[[Any], Any]]) -> dict[str, Any]:
    """An object with exactly these keys, each value checked."""
    _require(isinstance(value, dict) and value.keys() == checks.keys())
    return {name: check(value[name]) for name, check in checks.items()}


_ROW_CHECKS: dict[str, Callable[[Any], Any]] = {
    "row_index": lambda v: _integer(v, 0, MAX_ROWS),
    "page_number": lambda v: _integer(v, 1, MAX_PAGE_NUMBER),
    "tx_date": _date,
    "raw_description": lambda v: _text(v, MAX_DESCRIPTION_CHARS),
    "debit_minor": lambda v: _integer(v, 0),
    "credit_minor": lambda v: _integer(v, 0),
    "stated_running_balance_minor": _optional_integer,
}


def _rows(value: Any) -> tuple[RawParsedRow, ...]:
    _require(isinstance(value, list) and 0 < len(value) <= MAX_ROWS)
    rows = tuple(RawParsedRow(**_object(item, _ROW_CHECKS)) for item in value)
    for index, row in enumerate(rows):
        _require(row.row_index == index)
        _require((row.debit_minor > 0) != (row.credit_minor > 0))
    return rows


def _parser_name(value: Any) -> str:
    _require(isinstance(value, str) and value in PARSER_NAMES)
    return value


def _boolean(value: Any) -> bool:
    _require(type(value) is bool)
    return value


_PARSED_CHECKS: dict[str, Callable[[Any], Any]] = {
    "parser_name": _parser_name,
    "parser_version": _text,
    "institution": _optional_text,
    "account_number_masked": _optional_text,
    "statement_start_date": _date,
    "statement_end_date": _date,
    "opening_balance_minor": _integer,
    "closing_balance_minor": _integer,
    "layout_fingerprint": _text,
    "rows": _rows,
    "from_scan": _boolean,
    "closing_is_stated": _boolean,
}


_RESULT_CHECKS: dict[str, Callable[[Any], Any]] = {
    "parsed": lambda v: ParsedStatement(**_object(v, _PARSED_CHECKS)),
    "was_locked": _boolean,
}


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _result_of(data: bytes) -> Any:
    """The result object, or StatementParseError: the worker's refusal, or BadReplyError."""
    try:
        message = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise BadReplyError() from None
    _require(isinstance(message, dict) and len(message) == 1)
    if "error" in message:
        detail = _text(message["error"], MAX_ERROR_CHARS)
        _require(_ERROR.fullmatch(detail) is not None)
        raise StatementParseError(detail)
    _require("result" in message)
    return message["result"]


def decode_reply(data: bytes) -> ReadResult:
    return ReadResult(**_object(_result_of(data), _RESULT_CHECKS))


def _png(value: Any) -> bytes:
    _require(isinstance(value, str) and len(value) <= (MAX_PICTURE_BYTES + 2) // 3 * 4)
    try:
        png = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise BadReplyError() from None
    _require(len(png) <= MAX_PICTURE_BYTES and png.startswith(_PNG_SIGNATURE) and len(png) >= 24)
    _require(png[12:16] == b"IHDR")
    for start in (16, 20):
        _require(1 <= int.from_bytes(png[start : start + 4], "big") <= MAX_PICTURE_SIDE)
    return png


def decode_picture_reply(data: bytes) -> bytes:
    return _object(_result_of(data), {"png": _png})["png"]


def _list(value: Any, limit: int, checks: dict[str, Callable[[Any], Any]], build: Callable) -> tuple:
    _require(isinstance(value, list) and len(value) <= limit)
    return tuple(build(**_object(item, checks)) for item in value)


def _cas_kind(value: Any) -> str:
    _require(isinstance(value, str) and value in CAS_KINDS)
    return value


def _cas_name(value: Any) -> str:
    name = _text(value, MAX_NAME_CHARS)
    _require(bool(name.strip()))
    return name


def _folio(value: Any) -> str:
    folio = _text(value, 64)
    _require(_FOLIO.fullmatch(folio) is not None)
    return folio


_FLOW_CHECKS: dict[str, Callable[[Any], Any]] = {
    "flow_date": _date,
    "kind": _cas_kind,
    "amount_minor": lambda v: _integer(v, 1),
    "units_micro": lambda v: _integer(v, 0, MAX_UNITS_MICRO),
    "balance_micro": lambda v: _integer(v, -MAX_UNITS_MICRO, MAX_UNITS_MICRO),
}
_SCHEME_CHECKS: dict[str, Callable[[Any], Any]] = {
    "name": _cas_name,
    "isin": _optional_text,
    "folio": _folio,
    "opening_micro": lambda v: _integer(v, 0, MAX_UNITS_MICRO),
    "closing_micro": lambda v: _integer(v, 0, MAX_UNITS_MICRO),
    "nav_micro": lambda v: _integer(v, 0, MAX_NAV_MICRO),
    "nav_date": _date,
    "cost_minor": lambda v: _integer(v, 0),
    "flows": lambda v: _list(v, MAX_ROWS, _FLOW_CHECKS, CasFlow),
    "reversed_flows": lambda v: _list(v, MAX_ROWS, _FLOW_CHECKS, CasFlow),
}
_CAS_CHECKS: dict[str, Callable[[Any], Any]] = {
    "period_start": _date,
    "period_end": _date,
    "schemes": lambda v: _list(v, MAX_SCHEMES, _SCHEME_CHECKS, CasScheme),
}


def encode_cas_result(statement: CasStatement) -> bytes:
    return json.dumps({"result": asdict(statement)}, default=date.isoformat).encode("ascii")


def decode_cas_reply(data: bytes) -> CasStatement:
    statement = CasStatement(**_object(_result_of(data), _CAS_CHECKS))
    rows = sum(len(scheme.flows) + len(scheme.reversed_flows) for scheme in statement.schemes)
    _require(rows <= MAX_ROWS)
    return statement
