"""Opens password-protected bank statements so the parsers can read them.

Error messages never contain the password, the stored rule or any cause details.
"""

from dataclasses import dataclass

import fitz  # PyMuPDF

from app.ingestion.base_parser import StatementParseError
from app.ingestion.password_vault import PDFPasswordVault, StatementSecurityAndDriftError
from app.ingestion.pdf_text import FITZ_ERRORS, check_document, check_page_data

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
    fitz.TOOLS.reset_mupdf_warnings()
    rewritten = doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
    if doc.is_repaired or fitz.TOOLS.mupdf_warnings():
        raise StatementParseError(_DAMAGED)
    return rewritten


@dataclass(frozen=True)
class StatementUnlocker:
    """Turns a locked bank PDF into an unencrypted copy; unlocked or non-PDF bytes pass through."""

    vault: PDFPasswordVault
    typed: str | None
    saved_hex: str | None

    def __call__(self, content: bytes) -> bytes:
        if not needs_password(content):
            return content
        if self.typed is None and self.saved_hex is None:
            raise StatementParseError(_REQUIRED)
        # MuPDF stops reading a password at NUL, so the rest would be saved without being checked.
        if self.typed is not None and "\0" in self.typed:
            raise StatementParseError(_WRONG)
        try:
            doc = self._open(content)
        except StatementSecurityAndDriftError:
            raise StatementParseError(_WRONG if self.typed is not None else _SAVED_WRONG) from None
        except FITZ_ERRORS:
            raise StatementParseError(_UNREADABLE) from None
        try:
            return _rewrite_unencrypted(doc)
        except FITZ_ERRORS:
            raise StatementParseError(_UNREADABLE) from None
        finally:
            doc.close()

    def _open(self, content: bytes) -> fitz.Document:
        if self.typed is not None:
            return self.vault.open_and_unlock_pdf(content, None, [self.typed])
        return self.vault.open_and_unlock_pdf(content, self.saved_hex, [])
