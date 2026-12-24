"""Bill reminders on Home: overdue recurring bills that have not looked paid, and their API boundaries."""

import json
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai.assistant import build_facts
from app.database.seed import UNCATEGORIZED_EXPENSE_CATEGORY_ID
from app.finance import bill_reminders
from app.finance.due_dates import effective_bills
from app.mcp import server, tools
from tests.api_helpers import API, ApiEnv, build_env, key

TODAY = date(2026, 11, 12)  # the fake clock's date in build_env
BILL_KEYS = {
    "id",
    "merchant_id",
    "merchant_name",
    "category_id",
    "expected_amount_minor",
    "frequency",
    "next_expected_date",
    "is_mandatory",
}


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def bank(env: ApiEnv) -> str:
    return env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-10-01")


def add_rule(
    env: ApiEnv,
    name: str,
    due: str,
    *,
    frequency: str = "MONTHLY",
    active: int = 1,
    mandatory: int = 1,
) -> str:
    rule_id, merchant_id = str(uuid.uuid4()), str(uuid.uuid4())
    with env.db() as conn:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
        conn.execute(
            "INSERT INTO recurring_rules (id, merchant_id, category_id, expected_amount_minor, "
            "moving_avg_amount_minor, frequency, next_expected_date, is_mandatory, is_active) "
            "VALUES (?, ?, ?, 10000, 10000, ?, ?, ?, ?)",
            (rule_id, merchant_id, UNCATEGORIZED_EXPENSE_CATEGORY_ID, frequency, due, mandatory, active),
        )
    return rule_id


def merchant_of(env: ApiEnv, rule_id: str) -> str:
    rows = env.sql("SELECT merchant_id FROM recurring_rules WHERE id = ?", (rule_id,))
    return str(rows[0]["merchant_id"])


def charge(env: ApiEnv, bank: str, merchant_id: str, day: str, amount: int = 10_000) -> str:
    tx = env.expense(bank, UNCATEGORIZED_EXPENSE_CATEGORY_ID, amount, day)
    env.sql("UPDATE transactions SET merchant_id = ? WHERE id = ?", (merchant_id, tx["id"]))
    return tx["id"]


def overdue_ids(env: ApiEnv) -> list[str]:
    with env.db() as conn:
        return [bill["id"] for bill in bill_reminders.overdue_bills(effective_bills(conn, TODAY), TODAY)]


def summary(env: ApiEnv) -> dict[str, Any]:
    response = env.client.get(f"{API}/dashboard/summary")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_bill_due_yesterday_is_overdue(env: ApiEnv) -> None:
    rule = add_rule(env, "Gym", "2026-11-11")
    assert overdue_ids(env) == [rule]


def test_bill_due_today_is_not_overdue(env: ApiEnv) -> None:
    add_rule(env, "Gym", "2026-11-12")
    assert overdue_ids(env) == []


def test_paused_bill_is_not_overdue(env: ApiEnv) -> None:
    add_rule(env, "Gym", "2026-11-01", active=0)
    assert overdue_ids(env) == []


def test_charge_exactly_five_days_before_due_counts_as_paid(env: ApiEnv, bank: str) -> None:
    rule = add_rule(env, "Gym", "2026-11-10")
    charge(env, bank, merchant_of(env, rule), "2026-11-05")
    assert overdue_ids(env) == []


def test_charge_six_days_before_due_does_not_count_as_paid(env: ApiEnv, bank: str) -> None:
    rule = add_rule(env, "Gym", "2026-11-10")
    charge(env, bank, merchant_of(env, rule), "2026-11-04")
    assert overdue_ids(env) == [rule]


def test_charge_after_due_date_counts_as_paid(env: ApiEnv, bank: str) -> None:
    rule = add_rule(env, "Gym", "2026-11-10")
    charge(env, bank, merchant_of(env, rule), "2026-11-11")
    assert overdue_ids(env) == []


def test_reversed_charge_does_not_count_as_paid(env: ApiEnv, bank: str) -> None:
    rule = add_rule(env, "Gym", "2026-11-10")
    tx_id = charge(env, bank, merchant_of(env, rule), "2026-11-10")
    assert overdue_ids(env) == []
    reversal = env.client.post(f"{API}/transactions/{tx_id}/reverse", headers=key())
    assert reversal.status_code == 201, reversal.text
    assert overdue_ids(env) == [rule]


def test_weekly_previous_payment_seven_days_before_does_not_hide_bill(env: ApiEnv, bank: str) -> None:
    rule = add_rule(env, "Cleaner", "2026-11-10", frequency="WEEKLY")
    charge(env, bank, merchant_of(env, rule), "2026-11-03")
    assert overdue_ids(env) == [rule]


def test_charge_for_one_merchant_does_not_pay_another_bill(env: ApiEnv, bank: str) -> None:
    gym = add_rule(env, "Gym", "2026-11-08")
    phone = add_rule(env, "Phone", "2026-11-09")
    charge(env, bank, merchant_of(env, gym), "2026-11-08")
    assert overdue_ids(env) == [phone]


def test_overdue_bills_are_ordered_by_due_date_then_id_with_the_bill_shape(env: ApiEnv) -> None:
    late = add_rule(env, "Late", "2026-11-09")
    early = add_rule(env, "Early", "2026-11-05")
    tie = add_rule(env, "Tie", "2026-11-05")
    with env.db() as conn:
        bills = bill_reminders.overdue_bills(effective_bills(conn, TODAY), TODAY)
    expected = sorted([early, tie], key=lambda rule_id: rule_id) + [late]
    assert [bill["id"] for bill in bills] == expected
    for bill in bills:
        assert set(bill) == BILL_KEYS
        assert bill["is_mandatory"] is True
        assert bill["expected_amount_minor"] == 10_000


def test_api_summary_contains_overdue_bills(env: ApiEnv) -> None:
    rule = add_rule(env, "Gym", "2026-11-10")
    data = summary(env)
    assert [bill["id"] for bill in data["overdue_bills"]] == [rule]
    assert data["overdue_bills"][0]["merchant_name"] == "Gym"


def test_overdue_rule_leaves_safe_to_spend_and_upcoming_bills_unchanged(env: ApiEnv) -> None:
    add_rule(env, "Rent", "2026-11-15")
    before = summary(env)
    add_rule(env, "Gym", "2026-11-10")
    after = summary(env)
    assert after["safe_to_spend"] == before["safe_to_spend"]
    assert after["upcoming_bills"] == before["upcoming_bills"]
    assert [bill["merchant_name"] for bill in after["upcoming_bills"]] == ["Rent"]
    assert [bill["merchant_name"] for bill in after["overdue_bills"]] == ["Gym"]


def test_mcp_dashboard_output_does_not_include_overdue_bills(env: ApiEnv) -> None:
    add_rule(env, "Gym", "2026-11-10")
    add_rule(env, "Rent", "2026-11-15")
    conn = server.open_readonly(Path(env.settings.db_path))
    try:
        payload = tools.monthly_summary(conn, None, TODAY)
    finally:
        conn.close()
    assert "upcoming_bills" in payload
    assert "overdue_bills" not in json.dumps(payload, default=str)


def test_assistant_facts_do_not_include_overdue_bills(env: ApiEnv) -> None:
    add_rule(env, "Gym", "2026-11-10")
    with env.db() as conn:
        facts = build_facts(conn, TODAY)
    assert "overdue_bills" not in json.dumps(facts, default=str)
