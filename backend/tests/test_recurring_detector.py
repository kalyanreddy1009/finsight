"""Tests for recurring-charge suggestions: the pure period rules, the ledger read, and the HTTP routes."""

import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.finance import recurring_detector as detector
from app.finance.ledger_service import LedgerService
from app.finance.recurring_detector import Charge
from tests.api_helpers import API, ApiEnv, build_env, key

TODAY = date(2026, 10, 25)
EXPECTED_KEYS = {
    "merchant_id",
    "merchant_name",
    "category_id",
    "category_name",
    "expected_amount_minor",
    "frequency",
    "occurrences",
    "last_charge_date",
    "next_expected_date",
}


# ------------------------------------------------------------ pure detection


def _weekly(amounts: list[int]) -> list[Charge]:
    start = date(2026, 1, 5)
    return [Charge(start + timedelta(days=7 * i), amount) for i, amount in enumerate(amounts)]


def _monthly(amounts: list[int]) -> list[Charge]:
    """Charges on the 1st of consecutive months from January 2026."""
    return [Charge(date(2026 + i // 12, i % 12 + 1, 1), amount) for i, amount in enumerate(amounts)]


def _spaced(first: date, gap_days: int, count: int, amount: int) -> list[Charge]:
    return [Charge(first + timedelta(days=gap_days * i), amount) for i in range(count)]


def test_detects_weekly_charges() -> None:
    charges = _weekly([1_000] * 4)
    found = detector.detect_run(charges, charges[-1].day)
    assert found == detector.Detection(
        frequency="WEEKLY",
        occurrences=4,
        expected_amount_minor=1_000,
        last_charge_date=date(2026, 1, 26),
        next_expected_date=date(2026, 2, 2),
    )


def test_detects_monthly_charges() -> None:
    charges = _monthly([10_000] * 3)
    found = detector.detect_run(charges, charges[-1].day)
    assert found is not None
    assert (found.frequency, found.occurrences, found.next_expected_date) == (
        "MONTHLY",
        3,
        date(2026, 4, 1),
    )


def test_detects_quarterly_charges() -> None:
    charges = [
        Charge(date(2026, 1, 15), 5_000),
        Charge(date(2026, 4, 15), 5_000),
        Charge(date(2026, 7, 15), 5_000),
    ]
    found = detector.detect_run(charges, date(2026, 7, 15))
    assert found is not None
    assert (found.frequency, found.next_expected_date) == ("QUARTERLY", date(2026, 10, 15))


def test_detects_yearly_charges() -> None:
    charges = [Charge(date(2024, 3, 10), 20_000), Charge(date(2025, 3, 10), 20_000)]
    found = detector.detect_run(charges, date(2025, 3, 10))
    assert found is not None
    assert (found.frequency, found.occurrences, found.next_expected_date) == (
        "YEARLY",
        2,
        date(2026, 3, 10),
    )


@pytest.mark.parametrize(
    "charges",
    [_weekly([1_000] * 3), _monthly([10_000] * 2), _spaced(date(2026, 1, 15), 91, 2, 5_000)],
    ids=["weekly-three", "monthly-two", "quarterly-two"],
)
def test_one_charge_below_the_minimum_is_not_a_suggestion(charges: list[Charge]) -> None:
    assert detector.detect_run(charges, charges[-1].day) is None


def test_a_single_yearly_charge_is_not_a_suggestion() -> None:
    charges = [Charge(date(2025, 3, 10), 20_000)]
    assert detector.detect_run(charges, date(2025, 3, 10)) is None


def test_no_charges_is_not_a_suggestion() -> None:
    assert detector.detect_run([], TODAY) is None


@pytest.mark.parametrize(("gap_days", "detected"), [(25, False), (26, True), (35, True), (36, False)])
def test_monthly_gap_boundaries(gap_days: int, detected: bool) -> None:
    charges = _spaced(date(2026, 1, 1), gap_days, 3, 10_000)
    found = detector.detect_run(charges, charges[-1].day)
    assert (found is not None) is detected


def test_month_end_dates_keep_a_monthly_rhythm() -> None:
    charges = [
        Charge(date(2026, 1, 31), 10_000),
        Charge(date(2026, 2, 28), 10_000),
        Charge(date(2026, 3, 31), 10_000),
    ]
    found = detector.detect_run(charges, date(2026, 3, 31))
    assert found is not None
    assert (found.frequency, found.next_expected_date) == ("MONTHLY", date(2026, 4, 30))


@pytest.mark.parametrize(("latest", "detected"), [(13_000, True), (13_001, False), (7_000, True)])
def test_amount_tolerance_is_thirty_percent_of_the_median(latest: int, detected: bool) -> None:
    charges = _monthly([10_000, 10_000, latest])
    found = detector.detect_run(charges, charges[-1].day)
    assert (found is not None) is detected


def test_price_rise_in_the_newest_charges_is_detected_at_the_new_amount() -> None:
    charges = _monthly([10_000] * 12 + [13_500] * 3)
    found = detector.detect_run(charges, charges[-1].day)
    assert found is not None
    assert (found.occurrences, found.expected_amount_minor) == (3, 13_500)


def test_irregular_older_history_does_not_hide_a_regular_recent_run() -> None:
    older = [Charge(date(2025, 1, 3), 500), Charge(date(2025, 2, 20), 9_000)]
    charges = older + _monthly([10_000] * 3)
    found = detector.detect_run(charges, charges[-1].day)
    assert found is not None
    assert (found.occurrences, found.expected_amount_minor) == (3, 10_000)


def test_irregular_newest_charge_is_not_a_suggestion() -> None:
    charges = _monthly([10_000] * 3) + [Charge(date(2026, 4, 20), 10_000)]
    assert detector.detect_run(charges, date(2026, 4, 20)) is None


def test_two_charges_on_one_day_are_not_a_suggestion() -> None:
    charges = _monthly([10_000] * 3) + [Charge(date(2026, 3, 1), 10_000)]
    assert detector.detect_run(charges, date(2026, 3, 1)) is None


@pytest.mark.parametrize(("today", "detected"), [(date(2026, 4, 11), True), (date(2026, 4, 12), False)])
def test_a_stopped_charge_is_detected_only_up_to_the_grace_days(today: date, detected: bool) -> None:
    charges = _monthly([10_000] * 3)
    found = detector.detect_run(charges, today)
    assert (found is not None) is detected


def test_weekly_shopping_with_varying_amounts_is_not_a_suggestion() -> None:
    charges = _weekly([1_200, 450, 2_300, 800, 1_500, 300, 900, 2_100])
    assert detector.detect_run(charges, charges[-1].day) is None


# ------------------------------------------------------------- ledger reads


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def world(env: ApiEnv) -> dict[str, str]:
    return {
        "bank": env.account("HDFC", opening_balance_minor=1_000_000, opening_date="2026-07-01"),
        "bills": env.category("Bills"),
        "dining": env.category("Dining"),
        "salary": env.category("Salary", "INCOME"),
    }


def _merchant(env: ApiEnv, name: str) -> str:
    merchant_id = str(uuid.uuid4())
    with env.db() as conn:
        conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id


def _expense(env: ApiEnv, world: dict[str, str], merchant_id: str | None, day: str, amount: int) -> str:
    return _expense_in(env, world, merchant_id, day, amount, world["bills"])


def _expense_in(
    env: ApiEnv, world: dict[str, str], merchant_id: str | None, day: str, amount: int, category_id: str
) -> str:
    with env.db() as conn:
        return LedgerService(conn).record_expense(
            source_account_id=world["bank"],
            category_id=category_id,
            amount_minor=amount,
            tx_date=date.fromisoformat(day),
            idempotency_key=str(uuid.uuid4()),
            merchant_id=merchant_id,
            description="Charge",
        )


def _monthly_merchant(env: ApiEnv, world: dict[str, str], name: str, amount: int) -> str:
    merchant_id = _merchant(env, name)
    for day in ("2026-08-05", "2026-09-05", "2026-10-05"):
        _expense(env, world, merchant_id, day, amount)
    return merchant_id


def _suggestions(env: ApiEnv, today: date = TODAY) -> list[dict[str, Any]]:
    with env.db() as conn:
        return detector.list_suggestions(conn, today)


def _names(items: list[dict[str, Any]]) -> list[str]:
    return [item["merchant_name"] for item in items]


def test_reversed_income_and_merchantless_expenses_are_ignored(env: ApiEnv, world: dict[str, str]) -> None:
    reversed_shop = _merchant(env, "Reversed Shop")
    _expense(env, world, reversed_shop, "2026-08-05", 10_000)
    middle = _expense(env, world, reversed_shop, "2026-09-05", 10_000)
    _expense(env, world, reversed_shop, "2026-10-05", 10_000)
    with env.db() as conn:
        entry = conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (middle,)).fetchone()
        LedgerService(conn).reverse_entry(
            journal_entry_id=entry["journal_entry_id"],
            entry_date=date(2026, 9, 7),
            idempotency_key=str(uuid.uuid4()),
        )
    payroll = _merchant(env, "Payroll Co")
    for day in ("2026-08-05", "2026-09-05", "2026-10-05"):
        with env.db() as conn:
            LedgerService(conn).record_income(
                dest_account_id=world["bank"],
                category_id=world["salary"],
                amount_minor=50_000,
                tx_date=date.fromisoformat(day),
                idempotency_key=str(uuid.uuid4()),
                merchant_id=payroll,
                description="Salary",
            )
    for day in ("2026-08-05", "2026-09-05", "2026-10-05"):
        _expense(env, world, None, day, 10_000)
    assert _suggestions(env) == []


def test_merchants_with_an_active_or_paused_rule_are_excluded(env: ApiEnv, world: dict[str, str]) -> None:
    active = _monthly_merchant(env, world, "Active Rule", 10_000)
    paused = _monthly_merchant(env, world, "Paused Rule", 10_000)
    with env.db() as conn:
        for merchant_id, is_active in ((active, 1), (paused, 0)):
            conn.execute(
                "INSERT INTO recurring_rules (id, merchant_id, category_id, expected_amount_minor, "
                "moving_avg_amount_minor, frequency, next_expected_date, is_active) "
                "VALUES (?, ?, ?, 10000, 10000, 'MONTHLY', '2026-11-05', ?)",
                (str(uuid.uuid4()), merchant_id, world["bills"], is_active),
            )
    assert _suggestions(env) == []


def test_two_merchants_are_suggested_separately_with_their_own_amounts(
    env: ApiEnv, world: dict[str, str]
) -> None:
    _monthly_merchant(env, world, "Gym", 10_000)
    _monthly_merchant(env, world, "Cable", 49_900)
    by_name = {item["merchant_name"]: item for item in _suggestions(env)}
    assert set(by_name) == {"Gym", "Cable"}
    assert by_name["Gym"]["expected_amount_minor"] == 10_000
    assert by_name["Cable"]["expected_amount_minor"] == 49_900


def test_suggestion_items_have_the_contract_shape(env: ApiEnv, world: dict[str, str]) -> None:
    merchant_id = _monthly_merchant(env, world, "Gym", 10_000)
    [item] = _suggestions(env)
    assert set(item) == EXPECTED_KEYS
    assert item["merchant_id"] == merchant_id
    assert item["frequency"] == "MONTHLY"
    assert item["occurrences"] == 3
    assert item["last_charge_date"] == "2026-10-05"
    assert item["next_expected_date"] == "2026-11-05"


def test_category_comes_from_the_newest_charge(env: ApiEnv, world: dict[str, str]) -> None:
    gym = _merchant(env, "Gym")
    _expense_in(env, world, gym, "2026-08-05", 10_000, world["dining"])
    _expense_in(env, world, gym, "2026-09-05", 10_000, world["dining"])
    _expense_in(env, world, gym, "2026-10-05", 10_000, world["bills"])
    [item] = _suggestions(env)
    assert (item["category_id"], item["category_name"]) == (world["bills"], "Bills")


def test_suggestions_are_sorted_by_next_date_then_name(env: ApiEnv, world: dict[str, str]) -> None:
    _monthly_merchant(env, world, "Zed Gym", 10_000)
    _monthly_merchant(env, world, "Alpha Music", 10_000)
    cable = _merchant(env, "Cable")
    for day in ("2026-08-20", "2026-09-20", "2026-10-20"):
        _expense(env, world, cable, day, 49_900)
    assert _names(_suggestions(env)) == ["Alpha Music", "Zed Gym", "Cable"]


def test_dismissed_merchant_stays_excluded(env: ApiEnv, world: dict[str, str]) -> None:
    gym = _monthly_merchant(env, world, "Gym", 10_000)
    with env.db() as conn:
        assert detector.dismiss(conn, gym) is True
        assert detector.dismiss(conn, gym) is True
    assert _suggestions(env) == []
    _expense(env, world, gym, "2026-11-05", 10_000)
    assert _suggestions(env, date(2026, 11, 6)) == []


def test_dismiss_unknown_merchant_returns_false_and_stores_nothing(env: ApiEnv) -> None:
    with env.db() as conn:
        assert detector.dismiss(conn, "no-such-merchant") is False
    assert env.sql("SELECT COUNT(*) FROM dismissed_recurring_merchants")[0][0] == 0


# ------------------------------------------------------------------ routes


def _get_suggestions(env: ApiEnv) -> list[dict[str, Any]]:
    response = env.client.get(f"{API}/recurring/suggestions")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_suggestions_route_returns_the_list_envelope(env: ApiEnv, world: dict[str, str]) -> None:
    _monthly_merchant(env, world, "Gym", 10_000)
    items = _get_suggestions(env)
    assert [item["merchant_name"] for item in items] == ["Gym"]
    assert set(items[0]) == EXPECTED_KEYS


def test_dismiss_route_hides_the_suggestion(env: ApiEnv, world: dict[str, str]) -> None:
    gym = _monthly_merchant(env, world, "Gym", 10_000)
    response = env.client.post(f"{API}/recurring/suggestions/{gym}/dismiss", json={})
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"dismissed": True}
    assert _get_suggestions(env) == []


def test_dismiss_route_returns_not_found_for_unknown_merchant(env: ApiEnv) -> None:
    response = env.client.post(f"{API}/recurring/suggestions/no-such-merchant/dismiss", json={})
    assert response.status_code == 404, response.text


def test_suggestion_routes_require_authentication(env: ApiEnv) -> None:
    assert env.anon.get(f"{API}/recurring/suggestions").status_code == 401
    assert env.anon.post(f"{API}/recurring/suggestions/x/dismiss", json={}).status_code == 401


def test_listing_suggestions_creates_no_rule(env: ApiEnv, world: dict[str, str]) -> None:
    _monthly_merchant(env, world, "Gym", 10_000)
    _get_suggestions(env)
    assert env.sql("SELECT COUNT(*) FROM recurring_rules")[0][0] == 0


def test_accepting_a_suggestion_links_the_rule_to_the_same_merchant(
    env: ApiEnv, world: dict[str, str]
) -> None:
    gym = _monthly_merchant(env, world, "Gym", 10_000)
    [item] = _get_suggestions(env)
    body = {
        "merchant_name": item["merchant_name"],
        "category_id": item["category_id"],
        "expected_amount_minor": item["expected_amount_minor"],
        "frequency": item["frequency"],
        "next_expected_date": item["next_expected_date"],
    }
    rule = env.post("/recurring", body, **key())["data"]
    assert rule["merchant_id"] == gym
    assert _get_suggestions(env) == []
