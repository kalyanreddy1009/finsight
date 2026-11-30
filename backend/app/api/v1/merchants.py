"""Merchant directory, review of unmatched statement descriptors, and alias corrections."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import Conn, DeviceId
from app.api.envelope import ok
from app.api.errors import ApiError
from app.api.v1.schemas import MerchantAliasIn
from app.finance import merchants
from app.ingestion.merchant_cleaner import descriptor_key

router = APIRouter(prefix="/merchants", tags=["merchants"])

ReviewLimit = Annotated[int, Query(ge=1, le=200)]


@router.get("")
async def list_merchants(conn: Conn, _: DeviceId) -> dict:
    return ok(merchants.list_merchants(conn))


@router.get("/review")
async def review_merchants(conn: Conn, _: DeviceId, limit: ReviewLimit = 50) -> dict:
    return ok(merchants.review_groups(conn, limit))


@router.post("/aliases", status_code=201)
async def assign_alias(body: MerchantAliasIn, response: Response, conn: Conn, _: DeviceId) -> dict:
    if descriptor_key(body.descriptor_key) != body.descriptor_key:
        raise ApiError(
            422, "VALIDATION_ERROR", "descriptor_key must be a normalised merchant key (uppercase words)."
        )
    try:
        result = merchants.assign_alias(conn, body.descriptor_key, body.merchant_name)
    except merchants.AliasConflictError:
        message = "This descriptor already belongs to a different merchant."
        raise ApiError(409, "ALIAS_EXISTS", message) from None
    if not result.created:
        response.status_code = 200
    return ok(
        {
            "merchant_id": result.merchant_id,
            "merchant_name": result.merchant_name,
            "updated_transactions": result.updated_transactions,
        }
    )
