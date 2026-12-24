"""Effective due dates: a payment to the same merchant near the due date moves the bill on.

Pure settling rules are tested directly; database and API tests cover the read path and the roll-forward.
"""

import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai.assistant import build_facts
from app.database.seed import UNCATEGORIZED_EXPENSE_CATEGORY_ID
from app.finance import bill_reminders
from app.finance import plan_queries as plan
from app.finance.due_dates import Charge, effective_bills, settle_due_dates
from app.mcp import tools
from tests.api_helpers import API, ApiEnv, build_env, key

TODAY = date(2026, 11, 12)


def rule(
    rule_id: str = "r1",
    *,
    merchant: str = "m1",
    amount: int = 10_000,
    frequency: str = "MONTHLY",
    due: date = date(2026, 8, 10),
    day: int | None = 10,
    active: bool = True,
) -> dict[str, Any]:
    return {
        "id": rule_id,
        "merchant_id": merchant,
        "expected_amount_minor": amount,
        "frequency": frequency,
        "next_expected_date": due,
        "expected_day_of_month": day,
        "is_active": active,
    }


def paid(day: date, *, merchant: str = "m1", amount: int = 10_000) -> Charge:
    return Charge(merchant, day, amount)


# ------------------------------------------------------------ pure settling


def test_payment_on_the_due_date_moves_the_bill_to_next_month() -> None:
    assert settle_due_dates([rule()], [paid(date(2026, 8, 10))]) == {"r1": date(2026, 9, 10)}


def test_payment_five_days_early_settles_a_monthly_bill() -> None:
    assert settle_due_dates([rule()], [paid(date(2026, 8, 5))]) == {"r1": date(2026, 9, 10)}


def test_payment_six_days_early_does_not_settle_a_monthly_bill() -> None:
    assert settle_due_dates([rule()], [paid(date(2026, 8, 4))]) == {"r1": date(2026, 8, 10)}


def test_late_payment_settles_and_moves_one_period() -> None:
    assert settle_due_dates([rule()], [paid(date(2026, 8, 20))]) == {"r1": date(2026, 9, 10)}


def test_payment_months_late_moves_past_it_by_as_many_periods_as_needed() -> None:
    assert settle_due_dates([rule()], [paid(date(2026, 10, 12))]) == {"r1": date(2026, 11, 10)}


def test_late_payment_does_not_also_count_as_an_early_one_for_the_next_period() -> None:
    # 6 Sep is inside the early window of 10 Sep, but 10 Aug was still unpaid.
    assert settle_due_dates([rule()], [paid(date(2026, 9, 6))]) == {"r1": date(2026, 9, 10)}


def test_late_weekly_payment_leaves_the_next_week_due() -> None:
    weekly = rule(frequency="WEEKLY", due=date(2026, 11, 2))
    assert settle_due_dates([weekly], [paid(date(2026, 11, 7))]) == {"r1": date(2026, 11, 9)}


def test_weekly_payment_two_days_early_settles() -> None:
    weekly = rule(frequency="WEEKLY", due=date(2026, 8, 10))
    assert settle_due_dates([weekly], [paid(date(2026, 8, 8))]) == {"r1": date(2026, 8, 17)}


def test_weekly_payment_three_days_early_does_not_settle() -> None:
    weekly = rule(frequency="WEEKLY", due=date(2026, 8, 10))
    assert settle_due_dates([weekly], [paid(date(2026, 8, 7))]) == {"r1": date(2026, 8, 10)}


def test_weekly_payment_three_days_late_moves_one_period_only() -> None:
    weekly = rule(frequency="WEEKLY", due=date(2026, 8, 10))
    assert settle_due_dates([weekly], [paid(date(2026, 8, 13))]) == {"r1": date(2026, 8, 17)}


def test_bill_paid_on_time_but_never_marked_is_due_next_month_and_overdue_later() -> None:
    effective = settle_due_dates([rule()], [paid(date(2026, 8, 10))])
    assert effective == {"r1": date(2026, 9, 10)}
    assert bill_reminders.overdue_bills(
        [{"id": "r1", "is_active": True, "next_expected_date": effective["r1"].isoformat(),
          "merchant_id": "m1", "merchant_name": "Gym", "category_id": None,
          "expected_amount_minor": 10_000, "frequency": "MONTHLY", "is_mandatory": True}],
        date(2026, 12, 24),
    )  # fmt: skip


def test_paid_every_month_moves_to_the_following_month() -> None:
    charges = [paid(date(2026, 8, 10)), paid(date(2026, 9, 10)), paid(date(2026, 10, 10))]
    assert settle_due_dates([rule()], charges) == {"r1": date(2026, 11, 10)}


@pytest.mark.parametrize(
    ("amount", "settles"),
    [(5_000, True), (4_999, False), (20_000, True), (20_001, False)],
)
def test_amount_must_be_between_half_and_double_the_expected_amount(amount: int, settles: bool) -> None:
    effective = settle_due_dates([rule(amount=10_000)], [paid(date(2026, 8, 10), amount=amount)])
    assert (effective["r1"] == date(2026, 9, 10)) is settles


def test_two_rules_of_one_merchant_with_one_payment_settle_only_one() -> None:
    rules = [rule("r1"), rule("r2")]
    assert settle_due_dates(rules, [paid(date(2026, 8, 9))]) == {
        "r1": date(2026, 9, 10),
        "r2": date(2026, 8, 10),
    }


def test_two_rules_of_one_merchant_with_two_payments_settle_both() -> None:
    rules = [rule("r1"), rule("r2")]
    charges = [paid(date(2026, 8, 9)), paid(date(2026, 8, 9))]
    assert settle_due_dates(rules, charges) == {"r1": date(2026, 9, 10), "r2": date(2026, 9, 10)}


def test_payment_picks_the_rule_whose_amount_is_closest() -> None:
    rules = [rule("far", amount=20_000), rule("near", amount=10_000)]
    result = settle_due_dates(rules, [paid(date(2026, 8, 9), amount=11_000)])
    assert result == {"far": date(2026, 8, 10), "near": date(2026, 9, 10)}


def test_two_charges_in_one_period_move_the_bill_one_period_only() -> None:
    charges = [paid(date(2026, 8, 10)), paid(date(2026, 8, 12))]
    assert settle_due_dates([rule()], charges) == {"r1": date(2026, 9, 10)}


def test_day_31_is_kept_across_february() -> None:
    month_end = rule(due=date(2026, 1, 31), day=31)
    after_january = settle_due_dates([month_end], [paid(date(2026, 1, 31))])
    assert after_january == {"r1": date(2026, 2, 28)}
    after_february = settle_due_dates([{**month_end, "next_expected_date": date(2026, 2, 28)}],
                                      [paid(date(2026, 2, 28))])  # fmt: skip
    assert after_february == {"r1": date(2026, 3, 31)}


def test_paused_rule_keeps_its_stored_date_even_with_a_payment() -> None:
    paused = rule(active=False)
    assert settle_due_dates([paused], [paid(date(2026, 8, 10))]) == {"r1": date(2026, 8, 10)}


def test_rule_without_payments_keeps_its_stored_date() -> None:
    assert settle_due_dates([rule()], []) == {"r1": date(2026, 8, 10)}


# ------------------------------------------------------------ database and API


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def bank(env: ApiEnv) -> str:
    return env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-07-01")


def add_rule(env: ApiEnv, name: str, due: str, *, frequency: str = "MONTHLY", amount: int = 10_000) -> str:
    rule_id, merchant_id = str(uuid.uuid4()), str(uuid.uuid4())
    with env.db() as conn:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
        conn.execute(
            "INSERT INTO recurring_rules (id, merchant_id, category_id, expected_amount_minor, "
            "moving_avg_amount_minor, frequency, expected_day_of_month, next_expected_date, is_mandatory, "
            "is_active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)",
            (rule_id, merchant_id, UNCATEGORIZED_EXPENSE_CATEGORY_ID, amount, amount, frequency,
             date.fromisoformat(due).day, due),
        )  # fmt: skip
    return rule_id


def merchant_of(env: ApiEnv, rule_id: str) -> str:
    return str(env.sql("SELECT merchant_id FROM recurring_rules WHERE id = ?", (rule_id,))[0]["merchant_id"])


def pay(env: ApiEnv, bank: str, merchant_id: str, day: str, amount: int = 10_000) -> str:
    tx = env.expense(bank, UNCATEGORIZED_EXPENSE_CATEGORY_ID, amount, day)
    env.sql("UPDATE transactions SET merchant_id = ? WHERE id = ?", (merchant_id, tx["id"]))
    return tx["id"]


def effective_map(env: ApiEnv, today: date = TODAY) -> dict[str, str]:
    with env.db() as conn:
        return {bill["id"]: bill["next_expected_date"] for bill in effective_bills(conn, today)}


def test_reversed_payment_does_not_settle_the_bill(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", "2026-10-10")
    tx_id = pay(env, bank, merchant_of(env, rule_id), "2026-10-10")
    assert effective_map(env)[rule_id] == "2026-11-10"
    reversal = env.client.post(f"{API}/transactions/{tx_id}/reverse", headers=key())
    assert reversal.status_code == 201, reversal.text
    assert effective_map(env)[rule_id] == "2026-10-10"


def test_future_dated_payment_is_ignored_and_does_not_hide_an_earlier_payment(env: ApiEnv, bank: str) -> None:
    paid_rule = add_rule(env, "Gym", "2026-11-10")
    pay(env, bank, merchant_of(env, paid_rule), "2026-11-09")
    future_rule = add_rule(env, "Phone", "2026-11-10")
    pay(env, bank, merchant_of(env, future_rule), "2026-11-13")
    effective = effective_map(env)
    assert effective[paid_rule] == "2026-12-10"
    assert effective[future_rule] == "2026-11-10"


def test_rent_is_not_settled_by_a_payment_to_another_merchant(env: ApiEnv, bank: str) -> None:
    rent = add_rule(env, "Rent", "2026-11-10", amount=50_000)
    other_id = str(uuid.uuid4())
    env.sql("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (other_id, "Current account fee"))
    pay(env, bank, other_id, "2026-11-10", amount=50_000)
    assert effective_map(env)[rent] == "2026-11-10"


@pytest.mark.parametrize(
    ("description", "due"),
    [("rent", "2026-12-05"), ("Current account fee", "2026-11-05"), ("Rent deposit", "2026-11-05")],
)
def test_hand_entered_expense_settles_only_a_bill_of_exactly_that_name(
    env: ApiEnv, bank: str, description: str, due: str
) -> None:
    rule_id = add_rule(env, "Rent", "2026-11-05")
    tx = env.expense(bank, UNCATEGORIZED_EXPENSE_CATEGORY_ID, 10_000, "2026-11-06", description=description)
    assert env.sql("SELECT merchant_id FROM transactions WHERE id = ?", (tx["id"],))[0]["merchant_id"] is None
    assert effective_map(env) == {rule_id: due}


def test_one_charge_query_whatever_the_number_of_bills(env: ApiEnv, bank: str) -> None:
    for index in range(4):
        add_rule(env, f"Bill {index}", f"2026-11-{10 + index:02d}")
    statements: list[str] = []
    with env.db() as conn:
        conn.set_trace_callback(statements.append)
        effective_bills(conn, TODAY)
        conn.set_trace_callback(None)
    charge_reads = [text for text in statements if "FROM transactions t" in text]
    assert len(charge_reads) == 1


def test_paid_but_unmarked_bill_is_overdue_on_24_dec(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", "2026-08-10")
    pay(env, bank, merchant_of(env, rule_id), "2026-08-10")
    with env.db() as conn:
        bills = effective_bills(conn, date(2026, 12, 24))
        overdue = bill_reminders.overdue_bills(bills, date(2026, 12, 24))
    assert [(bill["id"], bill["next_expected_date"]) for bill in overdue] == [(rule_id, "2026-09-10")]


def test_paid_but_unmarked_bill_due_again_within_seven_days_is_upcoming(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", "2026-10-14", amount=10_000)
    pay(env, bank, merchant_of(env, rule_id), "2026-10-14")
    data = env.client.get(f"{API}/dashboard/summary").json()["data"]
    upcoming = {bill["id"]: bill["next_expected_date"] for bill in data["upcoming_bills"]}
    assert upcoming == {rule_id: "2026-11-14"}
    assert data["safe_to_spend"]["upcoming_obligations_minor"] == 10_000


def test_advance_moves_one_period_from_the_effective_date(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", "2026-08-10")
    pay(env, bank, merchant_of(env, rule_id), "2026-08-10")
    items = env.client.get(f"{API}/recurring").json()["data"]
    listed = {item["id"]: item["next_expected_date"] for item in items}
    assert listed[rule_id] == "2026-09-10"
    advanced = env.client.post(f"{API}/recurring/{rule_id}/advance")
    assert advanced.status_code == 200, advanced.text
    assert advanced.json()["data"]["next_expected_date"] == "2026-10-10"
    overdue = env.client.get(f"{API}/dashboard/summary").json()["data"]["overdue_bills"]
    assert [(bill["id"], bill["next_expected_date"]) for bill in overdue] == [(rule_id, "2026-10-10")]


# ---------------------------------------------- several bills at one merchant, edits


def two_policies_one_payment(env: ApiEnv, bank: str) -> dict[str, str]:
    """Two bills at one merchant and one payment, so only one bill is paid. Returns the listed dates."""
    first, _ = (
        env.client.post(
            f"{API}/recurring",
            json={
                "merchant_name": "LIC",
                "category_id": UNCATEGORIZED_EXPENSE_CATEGORY_ID,
                "expected_amount_minor": 10_000,
                "frequency": "MONTHLY",
                "next_expected_date": "2026-11-05",
                "is_mandatory": True,
            },
        ).json()["data"]["id"]
        for _ in range(2)
    )
    pay(env, bank, merchant_of(env, first), "2026-11-05")
    listed = {
        item["id"]: item["next_expected_date"] for item in env.client.get(f"{API}/recurring").json()["data"]
    }
    assert sorted(listed.values()) == ["2026-11-05", "2026-12-05"]
    return listed


def test_single_bill_shows_the_same_date_as_the_list(env: ApiEnv, bank: str) -> None:
    listed = two_policies_one_payment(env, bank)
    with env.db() as conn:
        single = {rule_id: plan.get_recurring(conn, rule_id, TODAY) for rule_id in listed}
    assert {rule_id: item["next_expected_date"] for rule_id, item in single.items()} == listed


def test_marking_the_unpaid_bill_ignores_a_payment_that_settled_its_sibling(env: ApiEnv, bank: str) -> None:
    listed = two_policies_one_payment(env, bank)
    unpaid = next(rule_id for rule_id, due in listed.items() if due == "2026-11-05")
    advanced = env.client.post(f"{API}/recurring/{unpaid}/advance").json()["data"]
    assert advanced["next_expected_date"] == "2026-12-05"


def test_mark_paid_does_nothing_when_a_payment_already_moved_the_bill(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", "2026-11-10")
    pay(env, bank, merchant_of(env, rule_id), "2026-11-10")
    url = f"{API}/recurring/{rule_id}/advance"
    stale = env.client.post(url, json={"due_date": "2026-11-10"})
    assert stale.status_code == 200, stale.text
    assert stale.json()["data"]["next_expected_date"] == "2026-12-10"
    current = env.client.post(url, json={"due_date": "2026-12-10"})
    assert current.json()["data"]["next_expected_date"] == "2027-01-10"


def test_payment_dated_today_settles_everywhere_the_bill_is_shown(env: ApiEnv, bank: str) -> None:
    rule_id = add_rule(env, "Gym", TODAY.isoformat())
    pay(env, bank, merchant_of(env, rule_id), TODAY.isoformat())
    highlights = env.client.get(f"{API}/insights/summary").json()["data"]["highlights"]
    assert not [item for item in highlights if "Gym" in item["detail"]]
    with env.db() as conn:
        assert tools.bills(conn, TODAY)["items"][0]["next_expected_date"] == "2026-12-12"
        assert build_facts(conn, TODAY)["recurring_bills"][0]["next_due_date"] == "2026-12-12"


@pytest.mark.parametrize(
    "changes", [{"expected_amount_minor": 90_000}, {"is_active": False}, {"frequency": "YEARLY"}]
)
def test_editing_a_paid_bill_keeps_the_due_date_the_owner_saw(
    env: ApiEnv, bank: str, changes: dict[str, Any]
) -> None:
    rule_id = add_rule(env, "Gym", "2026-10-31")
    pay(env, bank, merchant_of(env, rule_id), "2026-10-31")
    edited = env.client.patch(f"{API}/recurring/{rule_id}", json=changes)
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["next_expected_date"] == "2026-11-30"
    with env.db() as conn:
        day = conn.execute("SELECT expected_day_of_month FROM recurring_rules").fetchone()[0]
    assert day == 31
