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
    [{}, {"is_discretionary": False, "name": "Other"}, {"is_discretionary": "no"}],
)
def test_bad_body_is_a_validation_error(env: ApiEnv, body: dict) -> None:
    rent = env.category("Rent")
    response = patch(env, rent, body)
    assert response.status_code == 422
