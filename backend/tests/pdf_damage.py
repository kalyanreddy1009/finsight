"""Damages the page data of a made-up statement while keeping the file itself well formed."""

import re

import fitz  # PyMuPDF

_STREAM = re.compile(rb"(?<!end)stream\r?\n")


def compress(content: bytes, password: str | None = None) -> bytes:
    """The same statement with compressed page data, as banks send it; locked when a password is given."""
    options = (
        {"encryption": fitz.PDF_ENCRYPT_AES_128, "user_pw": password, "owner_pw": "owner"} if password else {}
    )
    with fitz.open(stream=content, filetype="pdf") as doc:
        return doc.tobytes(deflate=True, **options)


def page_data_length(content: bytes) -> int:
    start, end = _page_data(content)
    return end - start


def cut_page_data(content: bytes, count: int) -> bytes:
    """Drops the last bytes of the page data and corrects its length, so every file offset stays right."""
    start, end = _page_data(content)
    body = content[start : end - count]
    header_start = content.rfind(b" obj", 0, start)
    header = re.sub(
        rb"/Length (\d+)",
        lambda match: b"/Length " + str(len(body)).zfill(len(match[1])).encode(),
        content[header_start:start],
    )
    rest = content[end:].replace(b"endobj", b"endobj" + b" " * count, 1)
    return content[:header_start] + header + body + rest


def _page_data(content: bytes) -> tuple[int, int]:
    """The longest stream: in these small statements that is the page itself."""
    spans = []
    for match in _STREAM.finditer(content):
        end = content.index(b"endstream", match.end())
        spans.append((match.end(), end - 1 if content[end - 1 : end] == b"\n" else end))
    return max(spans, key=lambda span: span[1] - span[0])
