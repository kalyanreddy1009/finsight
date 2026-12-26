"""Statement upload, review, row review and commit. Thin handlers over app.ingestion.pipeline."""

import logging
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio.to_thread
from fastapi import APIRouter, Form, Query, Response, UploadFile
from pydantic import SecretStr

from app.api import auth_service
from app.api.deps import Conn, DeviceId, IdempotencyKey, PdfReaderDep, SettingsDep
from app.api.envelope import ok
from app.api.errors import ApiError, not_found, unauthorized
from app.api.v1.schemas import Body, Id
from app.core.config import Settings
from app.finance import pdf_passwords
from app.ingestion import pipeline, statement_commit, statement_discard, statement_document
from app.ingestion.base_parser import StatementParseError, StatementParser
from app.ingestion.csv_parser import GenericCsvParser
from app.ingestion.document_store import KEY_BYTES, DocumentStore, DocumentStoreError
from app.ingestion.drift_guard import LayoutDriftError, verify_layout
from app.ingestion.password_vault import PDFPasswordVault, StatementSecurityAndDriftError
from app.ingestion.pdf_protocol import ReadRequest
from app.ingestion.pdf_reader import PdfReader, PdfReaderBusyError

_log = logging.getLogger("finsight.api")
router = APIRouter(prefix="/statements", tags=["statements"])

MAX_UPLOAD_BYTES = pipeline.MAX_FILE_BYTES
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_OUTSTANDING_MINOR = pipeline.MAX_OUTSTANDING_MINOR
MAX_NAME_CHARS = 200
MAX_PDF_PASSWORD_CHARS = 128
MAX_SUFFIX_CHARS = 10
UploadKind = Literal["BANK_PDF", "CARD_PDF", "CSV", "CAS_PDF"]
RowStatus = Literal["USER_APPROVED", "REJECTED", "PENDING_REVIEW"]
ProcessingStatus = Literal["UPLOADED", "PARSING", "REVIEW_REQUIRED", "APPROVED", "FAILED"]
# Bank PDFs are read by the PDF worker process. Card and CAS PDFs have no parser yet (NO_PARSER).
_PARSERS: dict[str, tuple[StatementParser, ...]] = {"CSV": (GenericCsvParser(),)}
_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]*")
_REJECTION_STATUS = {"FILE_TOO_LARGE": 413, "ACCOUNT_NOT_FOUND": 404}
_LIST_SQL = (
    "SELECT id, account_id, statement_kind, original_filename, statement_start_date, statement_end_date, "
    "opening_balance_minor, closing_balance_minor, reconciliation_diff_minor, processing_status, "
    "uploaded_at, approved_at FROM statements "
    "WHERE (? IS NULL OR account_id = ?) AND (? IS NULL OR processing_status = ?) "
    "ORDER BY uploaded_at DESC, id DESC LIMIT ?"
)


class RowUpdateIn(Body):
    row_status: RowStatus | None = None
    suggested_category_id: Id | None = None
    # "ACCEPT" confirms the suggested transfer, "NOT_TRANSFER" books the row as expense/income.
    transfer_decision: Literal["ACCEPT", "NOT_TRANSFER"] | None = None
    # Pick the own account the money went to (debit rows) or came from (credit rows).
    transfer_account_id: Id | None = None
    # Credit-card EMI structure of the row; "NONE" clears it.
    emi_kind: Literal["CONVERSION", "PRINCIPAL", "INTEREST", "FEE", "NONE"] | None = None


def _list_statements(
    conn: sqlite3.Connection, account_id: str | None, processing_status: str | None, limit: int
) -> list[dict[str, Any]]:
    params = (account_id, account_id, processing_status, processing_status, limit)
    return [dict(row) for row in conn.execute(_LIST_SQL, params).fetchall()]


def _master_key(settings: Settings) -> bytes:
    """The key that seals stored documents and saved PDF passwords."""
    try:
        master_key = bytes.fromhex(settings.master_key.get_secret_value()) if settings.master_key else b""
    except ValueError:
        raise ApiError(503, "STORAGE_NOT_CONFIGURED", "Statement storage is not configured.") from None
    if len(master_key) != KEY_BYTES:
        raise ApiError(503, "STORAGE_NOT_CONFIGURED", "Statement storage is not configured.")
    return master_key


def _document_store(settings: Settings) -> DocumentStore:
    return DocumentStore(Path(settings.docs_dir), _master_key(settings))


def _typed_password(secret: SecretStr | None) -> str | None:
    """The password exactly as typed; an empty field means no password."""
    if secret is None:
        return None
    return secret.get_secret_value() or None


def _safe_file_name(raw: str | None) -> str:
    """Keeps only the base name of the client file name, truncated to MAX_NAME_CHARS."""
    name = re.split(r"[\\/]", raw or "")[-1].strip()
    if not name:
        raise ApiError(422, "VALIDATION_ERROR", "The upload needs a file name.")
    if len(name) <= MAX_NAME_CHARS:
        return name
    stem, suffix = os.path.splitext(name)
    if len(suffix) > MAX_SUFFIX_CHARS:
        suffix = ""
    return stem[: MAX_NAME_CHARS - len(suffix)] + suffix


def _coded_error(exc: Exception) -> ApiError:
    """Maps an error whose message starts with an UPPER_SNAKE code to an ApiError."""
    text = str(exc)
    code = text.partition(":")[0]
    if _CODE_RE.fullmatch(code) is None:
        code = "VALIDATION_ERROR"
    return ApiError(_REJECTION_STATUS.get(code, 422), code, text)


@contextmanager
def _api_errors() -> Iterator[None]:
    """Turns the refusals of an upload into ApiErrors."""
    try:
        yield
    except pipeline.DuplicateStatementError as duplicate:
        raise ApiError(
            409,
            "DUPLICATE_STATEMENT",
            "This statement was already imported.",
            meta={"statement_id": duplicate.statement_id},
        ) from None
    except PdfReaderBusyError:
        message = "Other statements are still being read. Try again in a minute."
        raise ApiError(503, "PDF_READER_BUSY", message) from None
    except (pipeline.StatementRejectedError, StatementParseError, LayoutDriftError) as rejected:
        raise _coded_error(rejected) from None


def _password_for(
    vault: PDFPasswordVault, typed: str | None, saved_hex: str | None
) -> tuple[str | None, bool]:
    """The password to try and whether it is the saved one. The master key stays in this process."""
    if typed is not None or saved_hex is None:
        return typed, False
    try:
        return vault.decrypt_password_rule(saved_hex), True
    except StatementSecurityAndDriftError:
        return None, True  # only matters if the file turns out to be locked


async def _import_bank_pdf(
    conn: sqlite3.Connection,
    settings: Settings,
    store: DocumentStore,
    reader: PdfReader,
    device_id: str,
    upload: dict[str, Any],
    typed: str | None,
    remember: bool,
) -> dict[str, Any]:
    vault = PDFPasswordVault(_master_key(settings))
    account_id = upload["account_id"]
    saved_hex = None if account_id is None else pdf_passwords.get_encrypted(conn, account_id)
    checked = pipeline.check_statement_upload(conn, **upload)
    password, is_saved = _password_for(vault, typed, saved_hex)
    # No transaction is open here: other requests use the database while the worker reads.
    read = await reader.read(ReadRequest(checked.content, checked.filename, password, is_saved))
    # The read can take minutes, long enough for the device to have been revoked meanwhile.
    if auth_service.find_active_device(conn, device_id) is None:
        raise unauthorized("Session has been revoked.")
    result = pipeline.store_parsed_statement(
        conn, checked, read.parsed, document_store=store, verify_layout=verify_layout
    )
    saved_now = False
    if remember and typed is not None and read.was_locked:
        sealed = vault.encrypt_password_rule(typed)
        saved_now = pdf_passwords.save_encrypted(conn, result.account_id, sealed)
    return {**asdict(result), "pdf_password_saved": saved_now}


@router.get("")
async def list_statements(
    conn: Conn,
    _: DeviceId,
    account_id: Annotated[str | None, Query(max_length=64)] = None,
    processing_status: Annotated[ProcessingStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> dict:
    return ok(_list_statements(conn, account_id, processing_status, limit))


@router.post("/upload", status_code=201)
async def upload_statement(
    file: UploadFile,
    statement_kind: Annotated[UploadKind, Form()],
    conn: Conn,
    settings: SettingsDep,
    reader: PdfReaderDep,
    device_id: DeviceId,
    # Bank PDFs only: the account is found or created from the statement when this is left out.
    account_id: Annotated[str | None, Form(max_length=64)] = None,
    # Credit cards only: what was owed at the start/end of the statement, in paise.
    opening_outstanding_minor: Annotated[int | None, Form(ge=0, le=MAX_OUTSTANDING_MINOR)] = None,
    closing_outstanding_minor: Annotated[int | None, Form(ge=0, le=MAX_OUTSTANDING_MINOR)] = None,
    # Bank PDFs only: the password for a locked file, and whether to keep it for the account.
    pdf_password: Annotated[SecretStr | None, Form(max_length=MAX_PDF_PASSWORD_CHARS)] = None,
    remember_pdf_password: Annotated[bool, Form()] = False,
) -> dict:
    account_id = account_id or None
    if account_id is None and statement_kind != pipeline.BANK_PDF_KIND:
        raise ApiError(422, "ACCOUNT_REQUIRED", "Choose the account this statement belongs to.")
    store = _document_store(settings)
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "Statement files are limited to 25 MB.")
    upload = {
        "account_id": account_id,
        "filename": _safe_file_name(file.filename),
        "content": content,
        "statement_kind": statement_kind,
        "opening_outstanding_minor": opening_outstanding_minor,
        "closing_outstanding_minor": closing_outstanding_minor,
    }
    with _api_errors():
        if statement_kind == pipeline.BANK_PDF_KIND:
            typed = _typed_password(pdf_password)
            data = await _import_bank_pdf(
                conn, settings, store, reader, device_id, upload, typed, remember_pdf_password
            )
            return ok(data)
        result = pipeline.ingest_statement(
            conn,
            **upload,
            parsers=_PARSERS.get(statement_kind, ()),
            document_store=store,
            verify_layout=verify_layout,
        )
    return ok({**asdict(result), "pdf_password_saved": False})


@router.delete("/{statement_id}")
async def discard_statement_endpoint(
    statement_id: str, conn: Conn, settings: SettingsDep, _: DeviceId
) -> dict:
    try:
        statement_discard.discard_statement(conn, statement_id, document_store=_document_store(settings))
    except pipeline.StatementNotFoundError:
        raise not_found("Statement") from None
    except statement_discard.StatementNotDiscardableError as exc:
        raise ApiError(409, "STATEMENT_COMMITTED", str(exc)) from None
    return ok({"deleted": True})


@router.get("/{statement_id}/review")
async def review_statement(statement_id: str, conn: Conn, _: DeviceId) -> dict:
    try:
        review = pipeline.get_review(conn, statement_id)
    except pipeline.StatementNotFoundError:
        raise not_found("Statement") from None
    return ok(
        {
            "statement": review.statement,
            "rows": list(review.rows),
            "import_errors": list(review.import_errors),
        }
    )


@router.patch("/rows/{row_id}")
async def update_statement_row(row_id: str, body: RowUpdateIn, conn: Conn, _: DeviceId) -> dict:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    try:
        pipeline.update_row(conn, row_id, **changes)
    except pipeline.RowNotFoundError:
        raise not_found("Statement row") from None
    except pipeline.InvalidRowUpdateError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from None
    return ok(pipeline.get_statement_row(conn, row_id))


@router.get("/{statement_id}/document")
async def download_statement_document(
    statement_id: str, conn: Conn, settings: SettingsDep, _: DeviceId
) -> Response:
    document = statement_document.find_document(conn, statement_id)
    if document is None:
        raise not_found("Statement")
    store = _document_store(settings)
    try:
        # Reading and decrypting up to 25 MB leaves the event loop. The connection stays on this thread.
        content = await anyio.to_thread.run_sync(store.load, document.storage_path, document.sha256_hex)
    except (DocumentStoreError, ValueError) as exc:
        # The store's messages are fixed text: no path, file name or key material.
        _log.warning("Original file of statement %s is unavailable: %s", statement_id, exc)
        raise ApiError(404, "DOCUMENT_UNAVAILABLE", "The original file is no longer available.") from None
    return Response(
        content=content,
        media_type=document.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{document.download_name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{statement_id}/commit", status_code=201)
async def commit_statement_endpoint(
    statement_id: str, conn: Conn, response: Response, key: IdempotencyKey, _: DeviceId
) -> dict:
    try:
        result = statement_commit.commit_statement(conn, statement_id, idempotency_key=key)
    except pipeline.StatementNotFoundError:
        raise not_found("Statement") from None
    except statement_commit.StatementNotReconciledError as exc:
        raise ApiError(409, "STATEMENT_NOT_RECONCILED", str(exc)) from None
    except statement_commit.StatementOutOfOrderError as exc:
        raise ApiError(409, "STATEMENT_OUT_OF_ORDER", str(exc)) from None
    except statement_commit.StatementAccountConflictError as exc:
        raise ApiError(409, "ACCOUNT_NUMBER_MISMATCH", str(exc)) from None
    except ValueError as exc:
        raise ApiError(422, "VALIDATION_ERROR", str(exc)) from None
    if result.already_committed:
        response.status_code = 200
    return ok(asdict(result))
