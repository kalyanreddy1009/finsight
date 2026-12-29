"""Investment endpoints: the portfolio, holdings, their cash flows and the balance match."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel

from app.api.deps import ClockDep, Conn, DeviceId, IdempotencyKey
from app.api.envelope import ok
from app.api.errors import ApiError
from app.api.v1.wealth_schemas import CashflowIn, HoldingIn, HoldingPatchIn, MatchBalanceIn
from app.api.versions import parse_if_match_version
from app.finance import holdings, portfolio

router = APIRouter(prefix="/wealth", tags=["wealth"])

IfMatch = Annotated[str | None, Header()]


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
