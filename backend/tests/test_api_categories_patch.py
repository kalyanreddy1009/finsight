from pathlib import Path

import pytest

from tests.api_helpers import API, ApiEnv, build_env


@pytest.fixture
def env(tmp_path: Path) -> ApiEnv:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def patch(env: ApiEnv, category_id: str, body: dict) -> object:
    return env.client.patch(f"{API}/categories/{category_id}", json=body)


def test_requires_authentication(env: ApiEnv) -> None:
    category = env.category("Rent")
    response = env.anon.patch(f"{API}/categories/{category}", json={"is_discretionary": False})
    assert response.status_code == 401


def test_marking_essential_changes_the_category_and_the_split(env: ApiEnv) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    rent = env.category("Rent")
    env.expense(account, rent, 500_000, "2026-11-02")
    assert env.client.get(f"{API}/insights/summary").json()["data"]["split"]["optional_minor"] == 500_000

    response = patch(env, rent, {"is_discretionary": False})

    assert response.status_code == 200, response.text
    assert response.json()["data"]["is_discretionary"] is False
    split = env.client.get(f"{API}/insights/summary").json()["data"]["split"]
    assert split == {"essential_minor": 500_000, "optional_minor": 0, "uncategorized_minor": 0}


def test_unknown_category_is_not_found(env: ApiEnv) -> None:
    response = patch(env, "missing-id", {"is_discretionary": False})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_system_category_cannot_be_changed(env: ApiEnv) -> None:
    row = env.sql("SELECT id FROM categories WHERE is_system_category = 1 AND name = 'Uncategorized'")[0]
    response = patch(env, row["id"], {"is_discretionary": True})
    assert response.status_code == 422
    assert response.json()["error"]["message"] == (
        "Only your own spending categories can be marked essential or optional."
    )


def test_income_category_cannot_be_changed(env: ApiEnv) -> None:
    salary = env.category("Salary", "INCOME")
    response = patch(env, salary, {"is_discretionary": False})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"is_discretionary": False, "name": "Other"},
        {"is_discretionary": "no"},
        {"is_discretionary": None},
        {"is_sensitive_private": None},
        {"is_sensitive_private": "yes"},
        {"is_discretionary": False, "is_sensitive_private": None},
    ],
)
def test_bad_body_is_a_validation_error(env: ApiEnv, body: dict) -> None:
    rent = env.category("Rent")
    response = patch(env, rent, body)
    assert response.status_code == 422


def stored_flags(env: ApiEnv, category_id: str) -> tuple[int, int]:
    row = env.sql(
        "SELECT is_discretionary, is_sensitive_private FROM categories WHERE id = ?", (category_id,)
    )[0]
    return row["is_discretionary"], row["is_sensitive_private"]


@pytest.mark.parametrize("category_type", ["EXPENSE", "INCOME"])
def test_own_category_can_be_marked_private_and_back(env: ApiEnv, category_type: str) -> None:
    category = env.category("Therapy", category_type)

    marked = patch(env, category, {"is_sensitive_private": True})
    assert marked.status_code == 200, marked.text
    assert marked.json()["data"]["is_sensitive_private"] is True

    cleared = patch(env, category, {"is_sensitive_private": False})
    assert cleared.json()["data"]["is_sensitive_private"] is False


def test_both_flags_are_written_together(env: ApiEnv) -> None:
    rent = env.category("Rent")
    response = patch(env, rent, {"is_discretionary": False, "is_sensitive_private": True})
    assert response.status_code == 200, response.text
    assert stored_flags(env, rent) == (0, 1)


def test_nothing_is_written_when_one_of_two_flags_is_not_allowed(env: ApiEnv) -> None:
    salary = env.category("Salary", "INCOME")
    before = stored_flags(env, salary)
    response = patch(env, salary, {"is_discretionary": False, "is_sensitive_private": True})
    assert response.status_code == 422
    assert stored_flags(env, salary) == before


def test_system_category_cannot_be_marked_private(env: ApiEnv) -> None:
    row = env.sql("SELECT id FROM categories WHERE is_system_category = 1 AND name = 'Uncategorized'")[0]
    response = patch(env, row["id"], {"is_sensitive_private": True})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["message"] == "Built-in categories cannot be marked private."
