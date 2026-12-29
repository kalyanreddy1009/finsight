"""Reads one bank or CAS PDF in its own limited process, then exits.

Run as a script: ``pdf_worker.py <memory_bytes> <cpu_seconds> <mode>``, the request on stdin, the reply
on stdout. Mode ``text`` reads a PDF with selectable text; mode ``scan`` recognises a scanned one,
mode ``cas`` reads a consolidated account statement of mutual funds, mode ``picture`` draws the printed
row named in the request as a PNG.
Any unexpected failure ends with a non-zero exit and no output.
"""

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from app.ingestion.pdf_protocol import ReadRequest

_TOO_COMPLEX = "PDF_TOO_COMPLEX: the file needs too much memory to read safely"
# When memory runs out MuPDF can return a page with text missing and say nothing, so a read that came
# close to the limit, or had an allocation refused, is not trusted.
_SAFE_SHARE_PERCENT = 75
_MODES = ("text", "scan", "cas", "picture")


def _private_stdout() -> BinaryIO:
    """Keeps the reply channel to ourselves: library prints go nowhere."""
    reply = os.fdopen(os.dup(1), "wb")
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    return reply


def _parse(mode: str, readable: bytes, filename: str) -> object:
    from app.ingestion.base_parser import StatementParseError
    from app.ingestion.parsers import BANK_PDF_PARSERS

    if mode == "scan":
        # Recognition is heavy: only a scan needs it, so only a scan loads it.
        from app.ingestion.parsers.scanned import parse_scanned_pages
        from app.ingestion.pdf_scan import read_scanned_pages

        return parse_scanned_pages(read_scanned_pages(readable))
    parser = next((p for p in BANK_PDF_PARSERS if p.can_parse(readable, filename)), None)
    if parser is None:
        raise StatementParseError("NO_PARSER: no parser recognises this statement")
    return parser.parse(readable, filename)


def _result(mode: str, readable: bytes, request: "ReadRequest", was_locked: bool) -> bytes:
    from app.ingestion.pdf_protocol import ReadResult, encode_cas_result, encode_picture_result, encode_result

    if mode == "cas":
        from app.ingestion.cas.reader import read_cas

        return encode_cas_result(read_cas(readable))
    if mode == "picture":
        from app.ingestion.pdf_picture import draw_row

        if request.row is None:
            raise ValueError("a picture needs the row to draw")
        parsed = _parse(mode, readable, request.filename)
        return encode_picture_result(draw_row(readable, parsed, request.row))
    return encode_result(ReadResult(_parse(mode, readable, request.filename), was_locked))


def _reply(memory_bytes: int, mode: str) -> bytes:
    from app.ingestion.base_parser import StatementParseError
    from app.ingestion.pdf_limits import memory_limit_was_hit, peak_memory_bytes
    from app.ingestion.pdf_protocol import decode_request, encode_error
    from app.ingestion.pdf_text import ran_out_of_memory, take_warnings
    from app.ingestion.pdf_unlock import StatementUnlocker, needs_password

    try:
        try:
            request = decode_request(sys.stdin.buffer.read())
            was_locked = needs_password(request.content)
            unlock = StatementUnlocker(request.password, request.password_is_saved)
            readable = unlock(request.content)
            reply = _result(mode, readable, request, was_locked)
        except StatementParseError as refused:
            detail = str(refused)
            if detail.startswith(("PDF_PASSWORD_", "PDF_SAVED_PASSWORD_")):
                return encode_error(detail)
            reply = encode_error(detail)
        take_warnings()  # reports not yet collected count too
        near_limit = peak_memory_bytes() * 100 > memory_bytes * _SAFE_SHARE_PERCENT
        if near_limit or memory_limit_was_hit() or ran_out_of_memory():
            return encode_error(_TOO_COMPLEX)
        return reply
    except MemoryError:
        return encode_error(_TOO_COMPLEX)


def main(memory_bytes: int, cpu_seconds: int, mode: str) -> None:
    if mode not in _MODES:
        raise ValueError(f"unknown mode: {mode}")
    # -I leaves every project folder off the path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from app.ingestion.pdf_limits import apply_limits

    apply_limits(memory_bytes, cpu_seconds)
    channel = _private_stdout()
    channel.write(_reply(memory_bytes, mode))
    channel.close()


if __name__ == "__main__":
    try:
        main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
    except BaseException:  # nothing may reach the output; the exit code reports the failure
        os._exit(1)
