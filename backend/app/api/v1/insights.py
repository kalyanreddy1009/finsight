"""Deterministic spending insights (no AI involved)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ClockDep, Conn, DeviceId
from app.api.envelope import ok
from app.finance import category_rollups, insights

router = APIRouter(prefix="/insights", tags=["insights"])


@router.get("/summary")
async def summary(
    conn: Conn,
    clock: ClockDep,
    _: DeviceId,
    months: Annotated[int, Query(ge=1, le=insights.MAX_MONTHS)] = insights.DEFAULT_MONTHS,
) -> dict:
    today = clock().date()
    split = insights.spending_split(conn, today)
    return ok({**insights.spending_summary(conn, today, months), "split": split})


@router.get("/categories")
async def categories(
    conn: Conn,
    clock: ClockDep,
    _: DeviceId,
    months: Annotated[int, Query(ge=1, le=category_rollups.MAX_MONTHS)] = category_rollups.DEFAULT_MONTHS,
) -> dict:
    return ok(category_rollups.monthly_totals(conn, clock().date(), months))
