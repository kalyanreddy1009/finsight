"""Opens password-protected bank statements so the parsers can read them.

Error messages never contain the password, the stored rule or any cause details.
"""

from dataclasses import dataclass, field

import fitz  # PyMuPDF

from app.ingestion.base_parser import StatementParseError
from app.ingestion.pdf_text import (
    FITZ_ERRORS,
    check_document,
    check_page_data,
    library_failure,
    take_warnings,
)

PDF_MAGIC = b"%PDF-"
_REQUIRED = "PDF_PASSWORD_REQUIRED: the file needs a password to open"
_WRONG = "PDF_PASSWORD_WRONG: the password does not open this file"
_SAVED_WRONG = "PDF_SAVED_PASSWORD_WRONG: the saved password does not open this file"
_DAMAGED = "PDF_UNREADABLE: the file is damaged"
_UNREADABLE = "PDF_UNREADABLE: the file is not a readable PDF"


def needs_password(content: bytes) -> bool:
    if not content.startswith(PDF_MAGIC):
        return False
    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            return bool(doc.needs_pass)
    except FITZ_ERRORS:
        return False


def _rewrite_unencrypted(doc: fitz.Document) -> bytes:
    # Rewriting turns damaged data into a shorter but valid file, so damage is refused here, not later.
    check_document(doc)
    check_page_data(doc)
    take_warnings()
    rewritten = doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
    if doc.is_repaired or take_warnings():
        raise StatementParseError(_DAMAGED)
    return rewritten


def _open(content: bytes, password: str) -> fitz.Document | None:
    """The opened document, or None when the password does not open it."""
    doc = fitz.open(stream=content, filetype="pdf")
    if doc.is_encrypted and not doc.authenticate(password) > 0:
        doc.close()
        return None
    return doc


@dataclass(frozen=True)
class StatementUnlocker:
    """Turns a locked bank PDF into an unencrypted copy; unlocked or non-PDF bytes pass through.

    ``password_is_saved`` without a password means the saved one could not be decrypted.
    """

    password: str | None = field(repr=False)
    password_is_saved: bool

    def __call__(self, content: bytes) -> bytes:
        if not needs_password(content):
            return content
        wrong = _SAVED_WRONG if self.password_is_saved else _WRONG
        if self.password is None:
            raise StatementParseError(_SAVED_WRONG if self.password_is_saved else _REQUIRED)
        # MuPDF stops reading a password at NUL, so the rest would be saved without being checked.
        if not self.password_is_saved and "\0" in self.password:
            raise StatementParseError(_WRONG)
        try:
            doc = _open(content, self.password)
        except FITZ_ERRORS as exc:
            raise library_failure(exc, _UNREADABLE) from None
        if doc is None:
            raise StatementParseError(wrong)
        try:
            return _rewrite_unencrypted(doc)
        except FITZ_ERRORS as exc:
            raise library_failure(exc, _UNREADABLE) from None
        finally:
            doc.close()
