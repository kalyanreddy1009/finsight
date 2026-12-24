from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from app.finance.bill_calendar import project_month
from tests.api_helpers import API, IST, ApiEnv, build_env

# Fake clock "today" is 2026-11-12.
MONTH = "2026-11"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def dining(env: ApiEnv) -> str:
    return env.category("Dining")


def bill(env: ApiEnv, category_id: str, **overrides: Any) -> dict[str, Any]:
    body = {
        "merchant_name": "Landlord",
        "category_id": category_id,
        "expected_amount_minor": 20_000,
        "frequency": "MONTHLY",
        "next_expected_date": "2026-11-15",
        **overrides,
    }
    return env.post("/recurring", body)["data"]


def calendar(env: ApiEnv, month: str | None = MONTH) -> dict[str, Any]:
    query = "" if month is None else f"?month={month}"
    response = env.client.get(f"{API}/recurring/calendar{query}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def due_dates(items: list[dict[str, Any]]) -> list[str]:
    return [item["due_date"] for item in items]


def bank(env: ApiEnv) -> str:
    return env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")


# ------------------------------------------------------------ projection


def test_monthly_bill_is_due_once_a_month(env: ApiEnv, dining: str) -> None:
    bill(env, dining, next_expected_date="2026-11-15")
    assert due_dates(calendar(env, "2026-11")["items"]) == ["2026-11-15"]
    assert due_dates(calendar(env, "2026-12")["items"]) == ["2026-12-15"]


def test_weekly_bill_is_due_every_seven_days_within_the_month(env: ApiEnv, dining: str) -> None:
    bill(env, dining, frequency="WEEKLY", next_expected_date="2026-11-02")
    assert due_dates(calendar(env)["items"]) == [
        "2026-11-02",
        "2026-11-09",
        "2026-11-16",
        "2026-11-23",
        "2026-11-30",
    ]


def test_quarterly_bill_appears_only_in_its_quarter_months(env: ApiEnv, dining: str) -> None:
    bill(env, dining, frequency="QUARTERLY", next_expected_date="2026-11-15")
    assert due_dates(calendar(env, "2026-11")["items"]) == ["2026-11-15"]
    assert calendar(env, "2026-12")["items"] == []
    assert due_dates(calendar(env, "2027-02")["items"]) == ["2027-02-15"]


def test_yearly_bill_appears_exactly_twelve_months_later(env: ApiEnv, dining: str) -> None:
    bill(env, dining, frequency="YEARLY", next_expected_date="2026-11-15")
    assert due_dates(calendar(env, "2026-11")["items"]) == ["2026-11-15"]
    assert calendar(env, "2027-10")["items"] == []
    assert due_dates(calendar(env, "2027-11")["items"]) == ["2027-11-15"]


def test_bill_due_on_the_31st_clamps_in_february_and_returns_to_31_march(env: ApiEnv, dining: str) -> None:
    env.clock.now = datetime(2026, 1, 10, 10, 0, tzinfo=IST)
    bill(env, dining, next_expected_date="2026-01-31")
    assert due_dates(calendar(env, "2026-01")["items"]) == ["2026-01-31"]
    assert due_dates(calendar(env, "2026-02")["items"]) == ["2026-02-28"]
    assert due_dates(calendar(env, "2026-03")["items"]) == ["2026-03-31"]


def test_yearly_bill_on_29_february_clamps_in_a_common_year() -> None:
    row = {
        "id": "leap",
        "merchant_name": "Leap",
        "expected_amount_minor": 100,
        "frequency": "YEARLY",
        "next_expected_date": "2028-02-29",
        "expected_day_of_month": 29,
        "is_mandatory": 1,
        "is_active": 1,
        "is_price_creep": False,
        "price_change_bps": None,
    }
    found = [
        project_month([row], date(year, 2, 1), date(2028, 1, 5))["items"][0]["due_date"]
        for year in (2028, 2029, 2032)
    ]
    assert found == ["2028-02-29", "2029-02-28", "2032-02-29"]


def test_weekly_bill_overdue_for_months_is_listed_as_overdue_once(env: ApiEnv, dining: str) -> None:
    bill(env, dining, frequency="WEEKLY", next_expected_date="2026-08-03")
    found = calendar(env)
    assert due_dates(found["overdue_items"]) == ["2026-08-03"]
    assert due_dates(found["items"]) == ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23", "2026-11-30"]


def test_overdue_bill_from_last_month_is_listed_once_and_projected_into_this_month(
    env: ApiEnv, dining: str
) -> None:
    bill(env, dining, next_expected_date="2026-10-15")
    data = calendar(env)
    assert data["overdue_items"] == [
        {
            "rule_id": data["overdue_items"][0]["rule_id"],
            "merchant_name": "Landlord",
            "amount_minor": 20_000,
            "frequency": "MONTHLY",
            "due_date": "2026-10-15",
            "is_overdue": True,
            "is_mandatory": True,
            "is_price_creep": False,
            "price_change_bps": None,
        }
    ]
    assert due_dates(data["items"]) == ["2026-11-15"]
    assert data["items"][0]["is_overdue"] is False
    assert data["total_minor"] == 20_000


def test_overdue_items_only_appear_for_the_clock_month(env: ApiEnv, dining: str) -> None:
    bill(env, dining, next_expected_date="2026-10-15")
    data = calendar(env, "2026-12")
    assert data["overdue_items"] == []
    assert due_dates(data["items"]) == ["2026-12-15"]


def test_overdue_bill_inside_the_current_month_is_an_item_marked_overdue(env: ApiEnv, dining: str) -> None:
    bill(env, dining, next_expected_date="2026-11-05")
    bill(env, dining, merchant_name="Gym", next_expected_date="2026-11-20")
    data = calendar(env)
    assert data["overdue_items"] == []
    by_name = {item["merchant_name"]: item for item in data["items"]}
    assert by_name["Landlord"]["due_date"] == "2026-11-05"
    assert by_name["Landlord"]["is_overdue"] is True
    assert by_name["Gym"]["is_overdue"] is False


def test_paid_but_not_marked_bill_uses_the_effective_due_date(env: ApiEnv, dining: str) -> None:
    account = bank(env)
    bill(env, dining, next_expected_date="2026-10-15")
    env.expense(account, dining, 20_000, "2026-10-14", description="Landlord")
    data = calendar(env)
    assert data["overdue_items"] == []
    assert due_dates(data["items"]) == ["2026-11-15"]
    listed = env.client.get(f"{API}/recurring").json()["data"]
    assert listed[0]["next_expected_date"] == "2026-11-15"


def test_paused_bill_never_appears(env: ApiEnv, dining: str) -> None:
    rule = bill(env, dining, next_expected_date="2026-10-15")
    response = env.client.patch(f"{API}/recurring/{rule['id']}", json={"is_active": False})
    assert response.status_code == 200, response.text
    data = calendar(env)
    assert data == {
        "month": MONTH,
        "today": "2026-11-12",
        "total_minor": 0,
        "items": [],
        "overdue_items": [],
    }


def test_items_are_sorted_by_due_date_then_merchant_name_then_rule_id(env: ApiEnv, dining: str) -> None:
    bill(env, dining, merchant_name="Zebra", next_expected_date="2026-11-20")
    bill(env, dining, merchant_name="apple", next_expected_date="2026-11-20")
    bill(env, dining, merchant_name="Mango", next_expected_date="2026-11-20")
    bill(env, dining, merchant_name="Mango", next_expected_date="2026-11-20")
    bill(env, dining, merchant_name="Zed", next_expected_date="2026-11-03")
    items = calendar(env)["items"]
    assert [item["merchant_name"] for item in items] == ["Zed", "Apple", "Mango", "Mango", "Zebra"]
    mangos = [item["rule_id"] for item in items if item["merchant_name"] == "Mango"]
    assert mangos == sorted(mangos)


def test_total_is_the_sum_of_items_and_excludes_overdue(env: ApiEnv, dining: str) -> None:
    bill(env, dining, expected_amount_minor=20_000, next_expected_date="2026-10-15")
    bill(env, dining, merchant_name="Gym", expected_amount_minor=3_500, next_expected_date="2026-11-20")
    bill(
        env,
        dining,
        merchant_name="Power",
        expected_amount_minor=1_250,
        frequency="WEEKLY",
        next_expected_date="2026-11-02",
    )
    data = calendar(env)
    assert len(data["items"]) == 7
    assert data["total_minor"] == sum(item["amount_minor"] for item in data["items"])
    assert data["total_minor"] == 20_000 + 3_500 + 5 * 1_250
    assert len(data["overdue_items"]) == 1


def test_default_month_is_the_clock_month(env: ApiEnv, dining: str) -> None:
    bill(env, dining, next_expected_date="2026-11-15")
    data = calendar(env, None)
    assert data["month"] == "2026-11"
    assert data["today"] == "2026-11-12"
    assert due_dates(data["items"]) == ["2026-11-15"]
    env.clock.now = datetime(2026, 10, 20, 10, 0, tzinfo=IST)
    assert calendar(env, None)["month"] == "2026-10"


def test_empty_ledger_has_no_items(env: ApiEnv) -> None:
    assert calendar(env) == {
        "month": MONTH,
        "today": "2026-11-12",
        "total_minor": 0,
        "items": [],
        "overdue_items": [],
    }


def test_price_creep_fields_match_get_recurring(env: ApiEnv, dining: str) -> None:
    account = bank(env)
    bill(env, dining, next_expected_date="2026-10-15")
    env.expense(account, dining, 21_200, "2026-11-05", description="Landlord")
    listed = env.client.get(f"{API}/recurring").json()["data"][0]
    item = calendar(env)["items"][0]
    assert listed["is_price_creep"] is True
    assert item["is_price_creep"] is listed["is_price_creep"]
    assert item["price_change_bps"] == listed["price_change_bps"] == 600
    assert item["amount_minor"] == listed["expected_amount_minor"] == 20_000


# ------------------------------------------------------------ validation and auth


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "2026-1", "26-11", "November"])
def test_malformed_month_is_rejected(env: ApiEnv, month: str) -> None:
    response = env.client.get(f"{API}/recurring/calendar?month={month}")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_month_before_the_clock_month_is_rejected(env: ApiEnv) -> None:
    response = env.client.get(f"{API}/recurring/calendar?month=2026-10")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["message"] == "Choose this month or a later one."


def test_month_more_than_twelve_months_ahead_is_rejected(env: ApiEnv) -> None:
    response = env.client.get(f"{API}/recurring/calendar?month=2027-12")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["message"] == "Choose a month within the next 12 months."


def test_month_exactly_twelve_months_ahead_is_allowed(env: ApiEnv) -> None:
    assert calendar(env, "2027-11")["month"] == "2027-11"


def test_calendar_rejects_anonymous_requests(env: ApiEnv) -> None:
    response = env.anon.get(f"{API}/recurring/calendar")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
