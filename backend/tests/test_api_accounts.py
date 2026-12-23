from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import Response

from app.finance import queries
from tests.api_helpers import API, ApiEnv, build_env

DAY = "2026-11-12"
CARD = {"name": "Card", "account_subtype": "CREDIT_CARD", "credit_limit_minor": 5_000_000, "due_day": 5}


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


def create(env: ApiEnv, body: dict[str, Any], idempotency_key: str) -> Response:
    return env.client.post(f"{API}/accounts", json=body, headers={"Idempotency-Key": idempotency_key})


def patch(env: ApiEnv, account_id: str, body: dict[str, Any], version: str | None = "1") -> Response:
    headers = {} if version is None else {"If-Match": version}
    return env.client.patch(f"{API}/accounts/{account_id}", json=body, headers=headers)


def record(env: ApiEnv, account_id: str) -> dict[str, Any]:
    accounts = env.client.get(f"{API}/accounts").json()["data"]
    return next(a for a in accounts if a["id"] == account_id)


def rows(env: ApiEnv, name: str) -> list[Any]:
    return env.sql("SELECT id FROM accounts WHERE name = ?", (name,))


# ------------------------------------------------------------ safe retries


def test_create_requires_idempotency_key(env: ApiEnv) -> None:
    response = env.client.post(f"{API}/accounts", json=CARD)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_IDEMPOTENCY_KEY"
    assert rows(env, "Card") == []


def test_replay_with_same_key_returns_the_same_account_once(env: ApiEnv) -> None:
    first = create(env, CARD, "k-1")
    second = create(env, CARD, "k-1")
    assert first.status_code == second.status_code == 201
    assert second.json()["data"]["id"] == first.json()["data"]["id"]
    assert len(rows(env, "Card")) == 1
    assert len(env.sql("SELECT idempotency_key FROM account_requests")) == 1


def test_replay_after_edit_returns_the_current_record(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-2").json()["data"]["id"]
    assert patch(env, account_id, {"name": "Renamed"}).status_code == 200
    replay = create(env, CARD, "k-2")
    assert replay.status_code == 201
    assert replay.json()["data"]["name"] == "Renamed"
    assert replay.json()["data"]["version"] == 2
    assert len(rows(env, "Renamed")) == 1


def test_same_key_with_a_different_body_is_a_conflict(env: ApiEnv) -> None:
    create(env, CARD, "k-3")
    response = create(env, {**CARD, "credit_limit_minor": 1}, "k-3")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert len(rows(env, "Card")) == 1


def test_failed_opening_balance_leaves_no_account_and_no_key_row(
    env: ApiEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("ledger unavailable")

    monkeypatch.setattr(queries.LedgerService, "record_opening_balance", boom)
    body = {
        "name": "Savings",
        "account_subtype": "BANK_SAVINGS",
        "opening_balance_minor": 500,
        "opening_date": DAY,
    }
    assert create(env, body, "k-4").status_code == 500
    assert rows(env, "Savings") == []
    assert env.sql("SELECT idempotency_key FROM account_requests") == []


def test_retry_after_a_failed_attempt_creates_the_account(
    env: ApiEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = queries.LedgerService.record_opening_balance

    def boom(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("ledger unavailable")

    body = {
        "name": "Savings",
        "account_subtype": "BANK_SAVINGS",
        "opening_balance_minor": 500,
        "opening_date": DAY,
    }
    monkeypatch.setattr(queries.LedgerService, "record_opening_balance", boom)
    assert create(env, body, "k-5").status_code == 500
    monkeypatch.setattr(queries.LedgerService, "record_opening_balance", original)
    assert create(env, body, "k-5").status_code == 201
    assert len(rows(env, "Savings")) == 1


# ------------------------------------------------------------ editing


def test_patch_requires_if_match(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-6").json()["data"]["id"]
    response = patch(env, account_id, {"name": "X"}, version=None)
    assert response.status_code == 428
    assert response.json()["error"]["code"] == "PRECONDITION_REQUIRED"


@pytest.mark.parametrize("bad", ["abc", "1.5", "-1", ""])
def test_patch_rejects_malformed_if_match(env: ApiEnv, bad: str) -> None:
    account_id = create(env, CARD, "k-7").json()["data"]["id"]
    response = patch(env, account_id, {"name": "X"}, version=bad)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_IF_MATCH"


def test_patch_accepts_quoted_etag_style_version(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-8").json()["data"]["id"]
    assert patch(env, account_id, {"name": "Quoted"}, version='"1"').status_code == 200


def test_patch_bumps_version_and_returns_the_full_record(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-9").json()["data"]["id"]
    response = patch(env, account_id, {"name": "Main Card", "billing_day": 12})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["version"] == 2
    assert data["name"] == "Main Card"
    assert data["billing_day"] == 12
    assert data["account_subtype"] == "CREDIT_CARD"
    assert data["credit_limit_minor"] == 5_000_000
    assert "updated_at" in data


def test_stale_version_is_a_conflict_with_the_current_record(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-10").json()["data"]["id"]
    assert patch(env, account_id, {"name": "First"}, version="1").status_code == 200
    response = patch(env, account_id, {"name": "Second"}, version="1")
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "VERSION_CONFLICT"
    assert "account" in body["error"]["message"]
    assert body["meta"]["current"]["name"] == "First"
    assert body["meta"]["current"]["version"] == 2


def test_null_clears_optional_fields(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-11").json()["data"]["id"]
    body = {"institution": None, "credit_limit_minor": None, "billing_day": None, "due_day": None}
    response = patch(env, account_id, body)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["institution"] is None
    assert data["credit_limit_minor"] is None
    assert data["billing_day"] is None
    assert data["due_day"] is None


@pytest.mark.parametrize("field", ["name", "is_liquid", "is_active"])
def test_null_is_rejected_for_required_fields(env: ApiEnv, field: str) -> None:
    account_id = create(env, CARD, "k-12").json()["data"]["id"]
    response = patch(env, account_id, {field: None})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_empty_body_is_rejected(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-13").json()["data"]["id"]
    response = patch(env, account_id, {})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "body",
    [
        {"account_subtype": "BANK_SAVINGS"},
        {"account_class": "ASSET"},
        {"currency": "USD"},
        {"current_balance_minor": 1},
        {"billing_day": 32},
    ],
)
def test_unknown_or_immutable_or_invalid_fields_are_rejected(env: ApiEnv, body: dict[str, Any]) -> None:
    account_id = create(env, CARD, "k-14").json()["data"]["id"]
    assert patch(env, account_id, body).status_code == 422


def test_unknown_account_is_not_found(env: ApiEnv) -> None:
    response = patch(env, "missing", {"name": "X"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_hidden_system_account_is_not_found(env: ApiEnv) -> None:
    hidden = env.sql("SELECT id FROM accounts WHERE account_subtype = 'OPENING_EQUITY'")
    assert hidden
    response = patch(env, hidden[0]["id"], {"name": "X"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# ------------------------------------------------------------ closing and reopening


def test_closing_an_account_with_a_balance_is_refused(env: ApiEnv) -> None:
    body = {
        "name": "Savings",
        "account_subtype": "BANK_SAVINGS",
        "opening_balance_minor": 500,
        "opening_date": DAY,
    }
    account_id = create(env, body, "k-15").json()["data"]["id"]
    response = patch(env, account_id, {"is_active": False})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ACCOUNT_NOT_EMPTY"
    assert response.json()["error"]["message"] == "Move or settle this account's balance before closing it."
    assert record(env, account_id)["is_active"] is True
    assert record(env, account_id)["version"] == 1


def test_closing_at_zero_balance_then_reopening(env: ApiEnv) -> None:
    account_id = create(env, CARD, "k-16").json()["data"]["id"]
    closed = patch(env, account_id, {"is_active": False})
    assert closed.status_code == 200
    assert closed.json()["data"]["is_active"] is False
    reopened = patch(env, account_id, {"is_active": True}, version="2")
    assert reopened.status_code == 200
    assert reopened.json()["data"]["is_active"] is True
    assert reopened.json()["data"]["version"] == 3


def test_list_includes_due_day(env: ApiEnv) -> None:
    create(env, CARD, "k-17")
    listed = next(a for a in env.client.get(f"{API}/accounts").json()["data"] if a["name"] == "Card")
    assert listed["due_day"] == 5
