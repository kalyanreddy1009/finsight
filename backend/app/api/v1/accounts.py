import hashlib
import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel

from app.api.deps import ClockDep, Conn, DeviceId, IdempotencyKey
from app.api.envelope import ok
from app.api.errors import ApiError, not_found
from app.api.v1.schemas import (
    LIABILITY_SUBTYPES,
    LIQUID_DEFAULT_SUBTYPES,
    AccountIn,
    AccountPatchIn,
    OpeningBalanceIn,
)
from app.api.versions import parse_if_match_version
from app.finance import account_editing, pdf_passwords, queries

router = APIRouter(prefix="/accounts", tags=["accounts"])

_NOT_NULLABLE = ("name", "is_liquid", "is_active")


@router.get("")
async def list_accounts(conn: Conn, _: DeviceId) -> dict:
    return ok(_with_last4(conn, queries.list_accounts(conn)))


def _request_hash(body: BaseModel) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _with_last4(conn: sqlite3.Connection, records: list[queries.Record]) -> list[queries.Record]:
    """Adds each account's last four digits. The number itself never leaves the database."""
    last4 = queries.last4_by_account(conn)
    return [{**record, "account_last4": last4.get(record["id"])} for record in records]


def _refused(refused: account_editing.AccountEditRefused) -> ApiError:
    return ApiError(refused.status, refused.code, str(refused))


def _version_conflict(conn: sqlite3.Connection, conflict: queries.VersionConflictError) -> ApiError:
    current = _with_last4(conn, [conflict.current])[0]
    return ApiError(
        409,
        "VERSION_CONFLICT",
        "The account was changed by someone else.",
        meta={"current": current},
    )


@router.post("", status_code=201)
async def create_account(body: AccountIn, conn: Conn, key: IdempotencyKey, _: DeviceId) -> dict:
    account_class = "LIABILITY" if body.account_subtype in LIABILITY_SUBTYPES else "ASSET"
    if body.account_class is not None and body.account_class != account_class:
        raise ApiError(422, "VALIDATION_ERROR", f"{body.account_subtype} accounts must be {account_class}.")
    if (body.opening_balance_minor is None) != (body.opening_date is None):
        raise ApiError(422, "VALIDATION_ERROR", "opening_balance_minor and opening_date go together.")
    opening = None
    if body.opening_balance_minor is not None and body.opening_date is not None:
        opening = queries.OpeningBalance(body.opening_balance_minor, body.opening_date)
    is_liquid = (
        body.is_liquid if body.is_liquid is not None else body.account_subtype in LIQUID_DEFAULT_SUBTYPES
    )
    account = queries.create_account_once(
        conn,
        key,
        _request_hash(body),
        opening,
        name=body.name,
        account_class=account_class,
        account_subtype=body.account_subtype,
        institution=body.institution,
        is_liquid=is_liquid,
        credit_limit_minor=body.credit_limit_minor,
        billing_day=body.billing_day,
        due_day=body.due_day,
    )
    return ok(_with_last4(conn, [account])[0])


@router.patch("/{account_id}")
async def patch_account(
    account_id: str,
    body: AccountPatchIn,
    conn: Conn,
    _: DeviceId,
    if_match: Annotated[str | None, Header()] = None,
) -> dict:
    version = parse_if_match_version(if_match, "account")
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    if not changes:
        raise ApiError(422, "VALIDATION_ERROR", "Provide at least one account field to change.")
    if any(name in changes and changes[name] is None for name in _NOT_NULLABLE):
        raise ApiError(422, "VALIDATION_ERROR", "name, is_liquid and is_active cannot be null.")
    if "name" in changes and not changes["name"].strip():
        raise ApiError(422, "VALIDATION_ERROR", "Account name must not be empty.")
    try:
        record = queries.update_account(conn, account_id, version, changes, account_editing.resolve_patch)
    except queries.VersionConflictError as conflict:
        raise _version_conflict(conn, conflict) from None
    except queries.AccountNotEmptyError:
        raise ApiError(
            409, "ACCOUNT_NOT_EMPTY", "Move or settle this account's balance before closing it."
        ) from None
    except account_editing.AccountEditRefused as refused:
        raise _refused(refused) from None
    if record is None:
        raise not_found("Account")
    return ok(_with_last4(conn, [record])[0])


@router.get("/{account_id}/opening-balance")
async def get_opening_balance(account_id: str, conn: Conn, _: DeviceId) -> dict:
    state = account_editing.opening_summary(conn, account_id)
    if state is None:
        raise not_found("Account")
    return ok(state)


@router.put("/{account_id}/opening-balance")
async def put_opening_balance(
    account_id: str,
    body: OpeningBalanceIn,
    conn: Conn,
    key: IdempotencyKey,
    _: DeviceId,
    clock: ClockDep,
    if_match: Annotated[str | None, Header()] = None,
) -> dict:
    version = parse_if_match_version(if_match, "account")
    try:
        edit = account_editing.opening_edit(body.opening_balance_minor, body.opening_date, clock().date())
        found = account_editing.set_opening_balance(conn, account_id, version, key, edit)
    except account_editing.AccountEditRefused as refused:
        raise _refused(refused) from None
    except queries.VersionConflictError as conflict:
        raise _version_conflict(conn, conflict) from None
    record = queries.get_account(conn, account_id) if found else None
    if record is None:
        raise not_found("Account")
    return ok(_with_last4(conn, [record])[0])


@router.get("/{account_id}/pdf-password")
async def get_pdf_password_status(account_id: str, conn: Conn, _: DeviceId) -> dict:
    saved = pdf_passwords.has_saved(conn, account_id)
    if saved is None:
        raise not_found("Account")
    return ok({"saved": saved})


@router.delete("/{account_id}/pdf-password")
async def forget_pdf_password(account_id: str, conn: Conn, _: DeviceId) -> dict:
    if not pdf_passwords.forget(conn, account_id):
        raise not_found("Account")
    return ok({"saved": False})
