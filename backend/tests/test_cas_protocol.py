"""The CAS reader in the worker process, and the checks on its reply."""

import json
from datetime import date

import anyio
import pytest

from app.ingestion.base_parser import StatementParseError
from app.ingestion.cas.models import CasFlow, CasScheme, CasStatement
from app.ingestion.cas.reader import read_cas
from app.ingestion.pdf_protocol import BadReplyError, ReadRequest, decode_cas_reply, encode_cas_result
from app.ingestion.pdf_reader import PdfReader
from tests.cas_pdfs import PERSONAL, Cas, Scheme, buy, make_cas_pdf, make_scan_pdf

PDF = make_cas_pdf(Cas((Scheme("Sample Fund", rows=(buy(date(2025, 4, 1), 100_000, 100_000),)),)))


def _statement() -> CasStatement:
    flow = CasFlow(date(2025, 4, 1), "BUY", 100, 1_000_000, 1_000_000)
    scheme = CasScheme("Fund", None, "123", 0, 1_000_000, 1_000_000, date(2025, 4, 2), 100, (flow,), ())
    return CasStatement(date(2025, 4, 1), date(2025, 4, 30), (scheme,))


def _read(content: bytes, password: str | None = None) -> CasStatement:
    return anyio.run(PdfReader().read_cas, ReadRequest(content, "cas.pdf", password, False))


def test_result_survives_the_round_trip() -> None:
    assert decode_cas_reply(encode_cas_result(_statement())) == _statement()


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("schemes", 0, "nav_micro"), 1.5),
        (("schemes", 0, "cost_minor"), -1),
        (("schemes", 0, "name"), "x" * 201),
        (("schemes", 0, "flows", 0, "kind"), "GIFT"),
        (("schemes", 0, "flows", 0, "flow_date"), "01-04-2025"),
        (("schemes", 0, "pan"), "AAAPZ0000Z"),
        (("schemes", 0, "name"), ""),
        (("schemes", 0, "folio"), ""),
        (("schemes", 0, "folio"), "12 34"),
        (("schemes", 0, "folio"), "12/34/5"),
        (("schemes", 0, "folio"), "AAAPZ0000Z, ASHA"),
        (("period_start",), None),
    ],
)
def test_a_reply_a_healthy_worker_cannot_send_is_refused(path: tuple, value: object) -> None:
    message = json.loads(encode_cas_result(_statement()))
    target = message["result"]
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value

    with pytest.raises(BadReplyError):
        decode_cas_reply(json.dumps(message).encode())


@pytest.mark.parametrize("flows_key", ["flows", "reversed_flows"])
def test_the_row_limit_covers_the_whole_statement(monkeypatch: pytest.MonkeyPatch, flows_key: str) -> None:
    message = json.loads(encode_cas_result(_statement()))
    (scheme,) = message["result"]["schemes"]
    other = {**scheme, "flows": [], flows_key: scheme["flows"]}
    message["result"]["schemes"] = [scheme, other]
    reply = json.dumps(message).encode()
    assert decode_cas_reply(reply)
    monkeypatch.setattr("app.ingestion.pdf_protocol.MAX_ROWS", 1)

    with pytest.raises(BadReplyError):
        decode_cas_reply(reply)


def test_the_worker_reads_the_same_as_in_process_and_returns_nothing_personal() -> None:
    result = _read(PDF)

    assert result == read_cas(PDF)
    wire = encode_cas_result(result).decode()
    assert not any(secret in wire for secret in PERSONAL)


@pytest.mark.parametrize(
    ("content", "code"), [(make_scan_pdf(), "CAS_SCANNED"), (b"%PDF-x", "PDF_UNREADABLE")]
)
def test_the_worker_passes_refusals_on(content: bytes, code: str) -> None:
    with pytest.raises(StatementParseError) as refused:
        _read(content)

    assert str(refused.value).startswith(f"{code}: ")
