"""Cloud review payload and one-time consent: what may leave the computer, and only once."""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai import cloud_review as review
from app.database.seed import UNCATEGORIZED_EXPENSE_CATEGORY_ID
from tests.api_helpers import ApiEnv, build_env, key

# Fake clock "today" is 2026-11-12.
TODAY = date(2026, 11, 12)
ACCOUNT_NAME = "Zebra Salary Account"
MERCHANT_TEXT = "Quokka Pharmacy visit"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def bank(env: ApiEnv) -> str:
    return env.account(ACCOUNT_NAME, opening_balance_minor=100_000_000, opening_date="2026-01-01")


def private_category(env: ApiEnv, name: str, category_type: str = "EXPENSE") -> str:
    body = {"name": name, "category_type": category_type, "is_sensitive_private": True}
    return env.post("/categories", body, **key())["data"]["id"]


def months(env: ApiEnv, today: date = TODAY) -> list[dict[str, Any]]:
    with env.db() as conn:
        return review.build_months(conn, today)


def test_only_built_in_names_leave_and_the_rest_is_summed_before_rounding(env: ApiEnv) -> None:
    account = bank(env)
    env.expense(account, env.category("Food"), 320_000, "2026-11-02", description=MERCHANT_TEXT)
    env.expense(account, env.category("Wombat hobby"), 20_000, "2026-11-03")
    env.expense(account, env.category("Numbat lessons"), 20_000, "2026-11-04")
    env.expense(account, UNCATEGORIZED_EXPENSE_CATEGORY_ID, 20_000, "2026-11-04")
    [month] = months(env)
    # 3 x Rs 200 rounds to Rs 500 only when summed first; each alone would round to 0.
    assert month["category_expenses_inr"] == {"Food": 3000, "Other": 500}
    flat = json.dumps(month)
    for secret in (ACCOUNT_NAME, "Quokka", "Wombat", "Numbat", "Uncategorized"):
        assert secret not in flat


def test_a_built_in_name_is_sent_in_the_built_in_spelling(env: ApiEnv) -> None:
    env.expense(bank(env), env.category("  gROCERIES "), 100_000, "2026-11-02")
    assert months(env)[0]["category_expenses_inr"] == {"Groceries": 1000}


def test_a_renamed_category_is_summed_into_other(env: ApiEnv) -> None:
    food = env.category("Food")
    env.expense(bank(env), food, 100_000, "2026-11-02")
    with env.db() as conn:
        conn.execute("UPDATE categories SET name = 'Clinic visits' WHERE id = ?", (food,))
    assert months(env)[0]["category_expenses_inr"] == {"Other": 1000}


@pytest.mark.parametrize("name", ["Therapy", "Food", " fOOd ", "Other", "other", "Redacted_Private"])
def test_a_private_category_only_appears_redacted(env: ApiEnv, name: str) -> None:
    account = bank(env)
    env.expense(account, private_category(env, name), 700_000, "2026-11-02")
    env.expense(account, env.category("Fuel"), 100_000, "2026-11-03")
    sent = months(env)[0]["category_expenses_inr"]
    assert sent == {"Fuel": 1000, "Redacted_Private": 7000}


def test_a_private_built_in_name_also_hides_its_public_namesake(env: ApiEnv) -> None:
    account = bank(env)
    env.expense(account, private_category(env, "Health"), 700_000, "2026-11-02")
    env.expense(account, env.category("Health"), 100_000, "2026-11-03")
    assert months(env)[0]["category_expenses_inr"] == {"Redacted_Private": 8000}


def test_a_private_category_named_other_keeps_the_remainder_hidden_too(env: ApiEnv) -> None:
    account = bank(env)
    env.expense(account, private_category(env, "Other"), 700_000, "2026-11-02")
    env.expense(account, env.category("Wombat hobby"), 100_000, "2026-11-03")
    assert months(env)[0]["category_expenses_inr"] == {"Redacted_Private": 8000}


def test_current_and_two_earlier_months_with_activity_oldest_first(env: ApiEnv) -> None:
    account, food = bank(env), env.category("Food")
    salary = env.category("Salary", "INCOME")
    for day in ("2026-08-05", "2026-09-05", "2026-11-05"):
        env.expense(account, food, 100_000, day)
    env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": salary,
            "amount_minor": 5_012_300,
            "transaction_date": "2026-11-06",
        }
    )
    sent = months(env)
    assert [m["period"] for m in sent] == ["2026-09", "2026-11"]
    assert sent[-1]["approximate_monthly_income_inr"] == 50000
    assert set(sent[-1]) == {
        "period",
        "currency",
        "bucket_resolution_inr",
        "approximate_monthly_income_inr",
        "category_expenses_inr",
    }


def test_no_activity_means_nothing_to_review(env: ApiEnv) -> None:
    bank(env)
    with pytest.raises(review.NothingToReview):
        months(env)


def test_the_body_is_deterministic_and_carries_the_constant_prompt(env: ApiEnv) -> None:
    env.expense(bank(env), env.category("Food"), 100_000, "2026-11-02")
    with env.db() as conn:
        first = review.build_review(conn, TODAY, "gemini", "model-1")
        second = review.build_review(conn, TODAY, "gemini", "model-1")
    assert first == second
    assert len(first.payload_hash) == 64
    text = first.body.decode("utf-8")
    assert review.REVIEW_PROMPT[:40] in text
    for phrase in ("500 rupees", "incomplete", "investment"):
        assert phrase in review.REVIEW_PROMPT
    assert (first.period_start, first.period_end) == (date(2026, 11, 1), date(2026, 11, 30))


SIGNER_SECRET = "s" * 40
CLAIMS = {"payload_hash": "a" * 64, "provider": "gemini", "model": "m-1", "device_id": "dev-1"}


def test_a_token_is_valid_until_ten_minutes_have_passed() -> None:
    token, expires = review.issue_consent(SIGNER_SECRET, 1000.0, **CLAIMS)
    assert expires == 1600
    consent = review.verify_consent(SIGNER_SECRET, 1599.0, token, **CLAIMS)
    assert consent.signature == token.split(".")[1]
    with pytest.raises(review.ConsentInvalid):
        review.verify_consent(SIGNER_SECRET, 1600.0, token, **CLAIMS)


@pytest.mark.parametrize("field", list(CLAIMS))
def test_a_token_is_bound_to_every_claim(field: str) -> None:
    token, _ = review.issue_consent(SIGNER_SECRET, 1000.0, **CLAIMS)
    with pytest.raises(review.ConsentInvalid):
        review.verify_consent(SIGNER_SECRET, 1001.0, token, **{**CLAIMS, field: "different"})


def test_each_token_has_its_own_id_and_bad_tokens_are_refused() -> None:
    first, _ = review.issue_consent(SIGNER_SECRET, 1000.0, **CLAIMS)
    second, _ = review.issue_consent(SIGNER_SECRET, 1000.0, **CLAIMS)
    assert first != second
    encoded, signature = first.split(".")
    other_key, _ = review.issue_consent("t" * 40, 1000.0, **CLAIMS)
    for bad in (
        "",
        "a",
        "a.b",
        f"{encoded}.{signature}x",
        f"x{encoded}.{signature}",
        other_key,
        "\u00e9.\u00e9",
    ):
        with pytest.raises(review.ConsentInvalid):
            review.verify_consent(SIGNER_SECRET, 1001.0, bad, **CLAIMS)


def test_the_raw_jwt_secret_is_not_the_signing_key() -> None:
    import base64
    import hashlib
    import hmac

    token, _ = review.issue_consent(SIGNER_SECRET, 1000.0, **CLAIMS)
    encoded, signature = token.split(".")
    raw = hmac.new(SIGNER_SECRET.encode(), encoded.encode(), hashlib.sha256).digest()
    assert signature != base64.urlsafe_b64encode(raw).decode().rstrip("=")


def income(env: ApiEnv, account: str, category: str, amount: int, day: str) -> None:
    body = {"kind": "income", "account_id": account, "category_id": category, "amount_minor": amount}
    env.transaction({**body, "transaction_date": day})


def test_private_income_alone_is_no_activity(env: ApiEnv) -> None:
    income(env, bank(env), private_category(env, "Side work", "INCOME"), 900_000, "2026-11-02")
    with pytest.raises(review.NothingToReview):
        months(env)


def test_private_income_is_left_out_beside_public_income(env: ApiEnv) -> None:
    account = bank(env)
    income(env, account, env.category("Salary", "INCOME"), 5_000_000, "2026-11-02")
    income(env, account, private_category(env, "Side work", "INCOME"), 900_000, "2026-11-03")
    [month] = months(env)
    assert month["approximate_monthly_income_inr"] == 50000
    assert month["category_expenses_inr"] == {}


def test_private_income_adds_nothing_to_a_month_with_public_spending(env: ApiEnv) -> None:
    account = bank(env)
    side = private_category(env, "Side work", "INCOME")
    env.expense(account, env.category("Food"), 100_000, "2026-11-02")
    income(env, account, side, 900_000, "2026-11-03")
    income(env, account, side, 900_000, "2026-10-03")
    [month] = months(env)
    assert month["period"] == "2026-11"
    assert month["approximate_monthly_income_inr"] == 0
    assert month["category_expenses_inr"] == {"Food": 1000}
