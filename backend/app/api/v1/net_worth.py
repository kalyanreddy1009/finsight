"""Month-end net worth history for the net worth chart."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ClockDep, Conn, DeviceId
from app.api.envelope import ok
from app.finance import net_worth

router = APIRouter(prefix="/net-worth", tags=["net-worth"])


@router.get("/history")
async def history(
    conn: Conn,
    clock: ClockDep,
    _: DeviceId,
    months: Annotated[int, Query(ge=1, le=net_worth.MAX_MONTHS)] = net_worth.DEFAULT_MONTHS,
) -> dict:
    return ok(net_worth.history(conn, clock().date(), months))
