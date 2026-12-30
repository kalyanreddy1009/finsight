"""Investment endpoints: the portfolio, holdings, cash flows, the balance match and the CAS import."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Form, Header, UploadFile
from pydantic import BaseModel, SecretStr

from app.api import auth_service
from app.api.deps import ClockDep, Conn, DeviceId, IdempotencyKey, PdfReaderDep
from app.api.envelope import ok
from app.api.errors import ApiError, unauthorized
from app.api.v1.wealth_schemas import CashflowIn, HoldingIn, HoldingPatchIn, MatchBalanceIn
from app.api.versions import parse_if_match_version
from app.finance import cas_import, holdings, portfolio
from app.ingestion import pipeline
from app.ingestion.base_parser import StatementParseError
from app.ingestion.cas.models import CasStatement
from app.ingestion.pdf_protocol import ReadRequest
from app.ingestion.pdf_reader import PdfReader, PdfReaderBusyError

router = APIRouter(prefix="/wealth", tags=["wealth"])

IfMatch = Annotated[str | None, Header()]

MAX_UPLOAD_BYTES = pipeline.MAX_FILE_BYTES
MAX_PDF_PASSWORD_CHARS = 128
# The name the client gave the file is not passed on: it can hold a PAN.
_CAS_NAME = "cas.pdf"
AccountField = Annotated[str, Form(max_length=64)]
PasswordField = Annotated[SecretStr | None, Form(max_length=MAX_PDF_PASSWORD_CHARS)]


@contextmanager
def _refusals() -> Iterator[None]:
    """Render a refused investment operation as the API's error envelope."""
    try:
        yield
    except holdings.WealthError as refusal:
        raise ApiError(refusal.status, refusal.code, refusal.message) from None


def _request_hash(body: BaseModel, target_id: str = "") -> str:
    # The key is namespaced by route template, so the id in the path has to be part of the fingerprint.
    canonical = json.dumps([target_id, body.model_dump(mode="json")], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


@router.get("/portfolio")
async def get_portfolio(conn: Conn, _: DeviceId) -> dict:
    return ok(portfolio.portfolio_summary(conn))


@router.post("/holdings", status_code=201)
async def create_holding(
    body: HoldingIn, conn: Conn, key: IdempotencyKey, clock: ClockDep, _: DeviceId
) -> dict:
    draft = holdings.HoldingDraft(**body.model_dump())

    def create() -> holdings.Record:
        return {"id": holdings.create_holding(conn, draft, clock().date())}

    with _refusals():
        result = holdings.run_once(conn, key, _request_hash(body), create)
        return ok(portfolio.holding_view(conn, result["id"]))


@router.patch("/holdings/{holding_id}")
async def patch_holding(
    holding_id: str,
    body: HoldingPatchIn,
    conn: Conn,
    clock: ClockDep,
    _: DeviceId,
    if_match: IfMatch = None,
) -> dict:
    version = parse_if_match_version(if_match, "holding")
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    if not changes:
        raise ApiError(422, "VALIDATION_ERROR", "Provide at least one holding field to change.")
    if any(value is None and name != "folio_number" for name, value in changes.items()):
        raise ApiError(422, "VALIDATION_ERROR", "Only folio_number can be null.")
    with _refusals():
        try:
            holdings.update_holding(conn, holding_id, version, changes, clock().date())
        except holdings.WealthError as refusal:
            if refusal.code != "VERSION_CONFLICT":
                raise
            current = {"current": portfolio.holding_view(conn, holding_id)}
            raise ApiError(refusal.status, refusal.code, refusal.message, meta=current) from None
        return ok(portfolio.holding_view(conn, holding_id))


@router.delete("/holdings/{holding_id}")
async def delete_holding(holding_id: str, conn: Conn, _: DeviceId, if_match: IfMatch = None) -> dict:
    version = parse_if_match_version(if_match, "holding")
    with _refusals():
        holdings.delete_holding(conn, holding_id, version)
    return ok({"deleted": True})


def _version_meta(conn: Conn, holding_id: str) -> dict:
    return {"holding_version": holdings.get_holding_row(conn, holding_id)["version"]}


@router.get("/holdings/{holding_id}/cashflows")
async def list_cashflows(holding_id: str, conn: Conn, _: DeviceId) -> dict:
    with _refusals():
        return ok(holdings.list_cashflows(conn, holding_id), _version_meta(conn, holding_id))


@router.post("/holdings/{holding_id}/cashflows", status_code=201)
async def create_cashflow(
    holding_id: str,
    body: CashflowIn,
    conn: Conn,
    key: IdempotencyKey,
    clock: ClockDep,
    _: DeviceId,
) -> dict:
    flow = holdings.CashflowDraft(**body.model_dump())

    def create() -> holdings.Record:
        return {"id": holdings.add_cashflow(conn, holding_id, flow, clock().date())}

    with _refusals():
        result = holdings.run_once(conn, key, _request_hash(body, holding_id), create)
        record = holdings.get_cashflow(conn, holding_id, result["id"])
        return ok(record, _version_meta(conn, holding_id))


@router.delete("/holdings/{holding_id}/cashflows/{cashflow_id}")
async def delete_cashflow(
    holding_id: str, cashflow_id: str, conn: Conn, _: DeviceId, if_match: IfMatch = None
) -> dict:
    version = parse_if_match_version(if_match, "holding")
    with _refusals():
        new_version = holdings.delete_cashflow(conn, holding_id, cashflow_id, version)
    return ok({"deleted": True, "holding_version": new_version})


@router.post("/accounts/{account_id}/match-balance")
async def match_balance(
    account_id: str,
    body: MatchBalanceIn,
    conn: Conn,
    key: IdempotencyKey,
    clock: ClockDep,
    _: DeviceId,
) -> dict:
    def match() -> holdings.Record:
        return portfolio.match_balance(conn, account_id, body.expected_value_minor, clock().date(), key)

    with _refusals():
        return ok(holdings.run_once(conn, key, _request_hash(body, account_id), match))


async def _cas_content(file: UploadFile) -> bytes:
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "FILE_TOO_LARGE", "Statement files are limited to 25 MB.")
    if not content.startswith(b"%PDF-"):
        raise ApiError(422, "UNSUPPORTED_FILE_TYPE", "Upload the statement as a PDF file.")
    return content


async def _read_cas(reader: PdfReader, content: bytes, password: SecretStr | None) -> CasStatement:
    """The PDF is opened only by the worker process. Nothing of it or of the password is kept."""
    typed = None if password is None else password.get_secret_value() or None
    try:
        return await reader.read_cas(ReadRequest(content, _CAS_NAME, typed, False))
    except PdfReaderBusyError:
        message = "Other statements are still being read. Try again in a minute."
        raise ApiError(503, "PDF_READER_BUSY", message) from None
    except StatementParseError as refused:
        code, _, message = str(refused).partition(": ")
        raise ApiError(422, code, f"{message[:1].upper()}{message[1:]}.") from None


def _require_active(conn: Conn, device_id: str) -> None:
    # The read can take a while, long enough for the device to have been revoked meanwhile.
    if auth_service.find_active_device(conn, device_id) is None:
        raise unauthorized("Session has been revoked.")


@router.post("/cas/preview")
async def preview_cas(
    file: UploadFile,
    account_id: AccountField,
    conn: Conn,
    reader: PdfReaderDep,
    device_id: DeviceId,
    password: PasswordField = None,
) -> dict:
    content = await _cas_content(file)
    with _refusals():
        cas_import.check_account(conn, account_id)  # before the slow read
    statement = await _read_cas(reader, content, password)
    _require_active(conn, device_id)
    with _refusals():
        shown = cas_import.preview(conn, account_id, statement)
    return ok({"file_hash": hashlib.sha256(content).hexdigest(), **shown})


@router.post("/cas/import")
async def import_cas(
    file: UploadFile,
    account_id: AccountField,
    file_hash: Annotated[str, Form(max_length=64)],
    conn: Conn,
    reader: PdfReaderDep,
    key: IdempotencyKey,
    clock: ClockDep,
    device_id: DeviceId,
    password: PasswordField = None,
) -> dict:
    content = await _cas_content(file)
    if hashlib.sha256(content).hexdigest() != file_hash.lower():
        raise ApiError(409, "CAS_FILE_CHANGED", "This is not the file that was previewed.")
    statement = await _read_cas(reader, content, password)
    _require_active(conn, device_id)
    request_hash = hashlib.sha256(json.dumps([account_id, file_hash.lower()]).encode()).hexdigest()

    def apply() -> holdings.Record:
        return cas_import.apply(conn, account_id, statement, clock().date())

    with _refusals():
        return ok(holdings.run_once(conn, key, request_hash, apply))
