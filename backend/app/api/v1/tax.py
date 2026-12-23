"""Tax endpoints."""

import sqlite3
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Response

from app.api.deps import ClockDep, Conn, DeviceId
from app.api.envelope import ok
from app.finance import plan_queries as plan
from app.finance import tax_export

router = APIRouter(prefix="/tax", tags=["tax"])

# Old-regime deduction limits in paise, informational only; sections without a limit are null.
SECTION_LIMITS_MINOR = {"80C": 15_000_000, "80D": 2_500_000, "80CCD": 5_000_000, "24B": 20_000_000}
FY_MIN = 2000
FY_MAX = 2100
FinancialYearPath = Annotated[int, Path(ge=FY_MIN, le=FY_MAX)]


def _section_rows(conn: sqlite3.Connection, start: date, end: date) -> list[dict[str, Any]]:
    return [
        {
            "tax_section": row["tax_section"],
            "total_minor": row["total_minor"],
            "transaction_count": row["transaction_count"],
            "limit_minor": SECTION_LIMITS_MINOR.get(row["tax_section"]),
        }
        for row in plan.tax_section_totals(conn, start, end)
    ]


def _summary_body(year: int, start: date, end: date, sections: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "fy": year,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "sections": sections,
        "total_minor": sum(section["total_minor"] for section in sections),
    }


def _itemised_summary(conn: sqlite3.Connection, year: int) -> dict[str, Any]:
    start, end = plan.financial_year_bounds(year)
    items_by_section: dict[str, list[dict[str, Any]]] = {}
    for row in plan.tax_items(conn, start, end):
        items_by_section.setdefault(row["tax_section"], []).append(
            {
                "transaction_id": row["transaction_id"],
                "date": row["date"],
                "merchant": row["merchant"],
                "description": row["description"],
                "amount_minor": row["amount_minor"],
            }
        )
    sections = [
        {**section, "items": items_by_section.get(section["tax_section"], [])}
        for section in _section_rows(conn, start, end)
    ]
    return _summary_body(year, start, end, sections)


@router.get("/summary")
async def tax_summary(
    conn: Conn,
    clock: ClockDep,
    _: DeviceId,
    fy: Annotated[int, Query(ge=FY_MIN, le=FY_MAX)] | None = None,
) -> dict:
    year = fy if fy is not None else plan.financial_year(clock().date())
    start, end = plan.financial_year_bounds(year)
    return ok(_summary_body(year, start, end, _section_rows(conn, start, end)))


@router.get("/summary/{fy}")
async def tax_summary_itemised(fy: FinancialYearPath, conn: Conn, _: DeviceId) -> dict:
    return ok(_itemised_summary(conn, fy))


@router.get("/summary/{fy}/export")
async def tax_summary_export(fy: FinancialYearPath, conn: Conn, _: DeviceId) -> Response:
    body = tax_export.render_csv(_itemised_summary(conn, fy)["sections"])
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="finsight-tax-{tax_export.fy_label(fy)}.csv"'},
    )
