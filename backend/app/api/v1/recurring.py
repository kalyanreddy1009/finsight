"""Recurring bills endpoints (recurring_rules, with merchants get-or-created by name)."""

import sqlite3
from datetime import date

from fastapi import APIRouter

from app.api.deps import ClockDep, Conn, DeviceId
from app.api.envelope import ok
from app.api.errors import ApiError, not_found
from app.api.v1.schemas import RecurringAdvanceIn, RecurringIn, RecurringPatchIn
from app.finance import plan_queries as plan
from app.finance import recurring_detector as detector

router = APIRouter(prefix="/recurring", tags=["recurring"])

# Fields that decide which payments settle a bill (see due_dates.py).
SETTLING_FIELDS = frozenset({"expected_amount_minor", "frequency", "is_active"})


def _check_category(conn: sqlite3.Connection, category_id: str) -> None:
    if category_id not in plan.expense_category_ids(conn, [category_id]):
        raise ApiError(422, "VALIDATION_ERROR", "category_id must be an existing EXPENSE category.")


def _require_rule(conn: sqlite3.Connection, rule_id: str, today: date) -> plan.Record:
    rule = plan.get_recurring(conn, rule_id, today)
    if rule is None:
        raise not_found("Recurring bill")
    return rule


@router.get("")
async def list_recurring(conn: Conn, clock: ClockDep, _: DeviceId) -> dict:
    return ok(plan.list_recurring(conn, clock().date()))


@router.post("", status_code=201)
async def create_recurring(body: RecurringIn, conn: Conn, clock: ClockDep, _: DeviceId) -> dict:
    merchant_name = body.merchant_name.strip()
    if not merchant_name:
        raise ApiError(422, "VALIDATION_ERROR", "merchant_name cannot be blank.")
    _check_category(conn, body.category_id)
    if body.account_id is not None and not plan.account_exists(conn, body.account_id):
        raise ApiError(422, "VALIDATION_ERROR", "account_id must be an existing account.")
    fields = body.model_dump(exclude={"merchant_name"})
    rule_id = plan.create_recurring(conn, merchant_name, fields)
    return ok(plan.get_recurring(conn, rule_id, clock().date()))


@router.patch("/{rule_id}")
async def patch_recurring(
    rule_id: str, body: RecurringPatchIn, conn: Conn, clock: ClockDep, _: DeviceId
) -> dict:
    today = clock().date()
    rule = _require_rule(conn, rule_id, today)
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    if not changes:
        raise ApiError(422, "VALIDATION_ERROR", "Provide at least one recurring bill field to change.")
    if any(value is None for value in changes.values()):
        raise ApiError(422, "VALIDATION_ERROR", "Recurring bill fields cannot be null.")
    if "category_id" in changes:
        _check_category(conn, changes["category_id"])
    if "next_expected_date" in changes:
        stored_day = plan.stored_day_of_month(conn, rule_id)
        changes["expected_day_of_month"] = plan.rescheduled_day(stored_day, changes["next_expected_date"])
    elif SETTLING_FIELDS & changes.keys():
        # Keep the date the owner saw: old payments must not be judged again by the new amount or frequency.
        changes["next_expected_date"] = date.fromisoformat(rule["next_expected_date"])
    plan.update_recurring(conn, rule_id, changes)
    return ok(plan.get_recurring(conn, rule_id, today))


@router.post("/{rule_id}/advance")
async def advance_recurring(
    rule_id: str, conn: Conn, clock: ClockDep, _: DeviceId, body: RecurringAdvanceIn | None = None
) -> dict:
    rule = plan.advance_recurring(conn, rule_id, clock().date(), body.due_date if body else None)
    if rule is None:
        raise not_found("Recurring bill")
    return ok(rule)


@router.delete("/{rule_id}")
async def delete_recurring(rule_id: str, conn: Conn, _: DeviceId) -> dict:
    if not plan.delete_recurring(conn, rule_id):
        raise not_found("Recurring bill")
    return ok({"deleted": True})


@router.get("/suggestions")
async def list_suggestions(conn: Conn, clock: ClockDep, _: DeviceId) -> dict:
    return ok(detector.list_suggestions(conn, clock().date()))


@router.post("/suggestions/{merchant_id}/dismiss")
async def dismiss_suggestion(merchant_id: str, conn: Conn, _: DeviceId) -> dict:
    if not detector.dismiss(conn, merchant_id):
        raise not_found("Merchant")
    return ok({"dismissed": True})
