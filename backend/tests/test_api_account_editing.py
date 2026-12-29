import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import Response

from tests.api_helpers import API, ApiEnv, build_env, key
from tests.test_api_statements import CLOSING_MINOR, MASTER_KEY, approve_all, commit, upload_ok

LOCAL_CO_OP = "Local Co-op"
OPEN_DAY = "2026-11-01"
TODAY_PLUS_ONE = "2026-11-13"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key=MASTER_KEY, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


def patch(env: ApiEnv, account_id: str, body: dict[str, Any], version: str = "1") -> Response:
    return env.client.patch(f"{API}/accounts/{account_id}", json=body, headers={"If-Match": version})


def get_account(env: ApiEnv, account_id: str) -> dict[str, Any]:
    accounts = env.client.get(f"{API}/accounts").json()["data"]
    return next(a for a in accounts if a["id"] == account_id)


def opening(env: ApiEnv, account_id: str) -> dict[str, Any]:
    response = env.client.get(f"{API}/accounts/{account_id}/opening-balance")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def put_opening(
    env: ApiEnv,
    account_id: str,
    amount: int,
    on: str | None,
    version: str = "1",
    idempotency_key: str | None = None,
) -> Response:
    headers = {"If-Match": version, "Idempotency-Key": idempotency_key or str(uuid.uuid4())}
    body = {"opening_balance_minor": amount, "opening_date": on}
    return env.client.put(f"{API}/accounts/{account_id}/opening-balance", json=body, headers=headers)


def error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


def entry_count(env: ApiEnv) -> int:
    return env.sql("SELECT COUNT(*) AS n FROM journal_entries")[0]["n"]


def set_column(env: ApiEnv, statement: str, params: tuple[Any, ...]) -> None:
    with env.db() as conn:
        conn.execute(statement, params)
        conn.commit()


# ------------------------------------------------------------ account type


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("BANK_SAVINGS", "LOAN_HOME"),
        ("CREDIT_CARD", "CASH"),
        ("CASH", "CREDIT_CARD"),
        ("LOAN_HOME", "CREDIT_CARD"),
    ],
)
def test_type_change_across_families_is_refused_and_changes_nothing(env: ApiEnv, old: str, new: str) -> None:
    account = env.account("Thing", old)
    before = get_account(env, account)
    response = patch(env, account, {"account_subtype": new})
    assert response.status_code == 422
    assert error(response)["code"] == "VALIDATION_ERROR"
    assert error(response)["message"] == (
        "This account type cannot be changed to that one. Add a new account instead."
    )
    assert get_account(env, account) == before


def test_asset_subtype_changes_and_liquidity_follows_the_new_default(env: ApiEnv) -> None:
    account = env.account("Fund", "INVESTMENT_MF")
    assert get_account(env, account)["is_liquid"] is False
    response = patch(env, account, {"account_subtype": "BANK_SAVINGS"})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["account_subtype"] == "BANK_SAVINGS"
    assert get_account(env, account)["is_liquid"] is True


def test_sent_is_liquid_wins_over_the_default(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS")
    response = patch(env, account, {"account_subtype": "INVESTMENT_MF", "is_liquid": True})
    assert response.status_code == 200, response.text
    assert get_account(env, account)["is_liquid"] is True


def test_loan_subtypes_change_among_themselves(env: ApiEnv) -> None:
    loan = env.account("Home loan", "LOAN_HOME")
    response = patch(env, loan, {"account_subtype": "LOAN_VEHICLE"})
    assert response.status_code == 200, response.text
    assert get_account(env, loan)["account_class"] == "LIABILITY"
    assert get_account(env, loan)["account_subtype"] == "LOAN_VEHICLE"


def test_null_subtype_is_rejected(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS")
    response = patch(env, account, {"account_subtype": None})
    assert response.status_code == 422
    assert error(response)["code"] == "VALIDATION_ERROR"


def test_type_change_with_an_emi_link_is_in_use(env: ApiEnv) -> None:
    card = env.account("Card", "CREDIT_CARD")
    emi = env.account("Card EMI", "LOAN_PERSONAL")
    set_column(env, "UPDATE accounts SET emi_card_id = ? WHERE id = ?", (card, emi))
    before = get_account(env, emi)
    response = patch(env, emi, {"account_subtype": "LOAN_HOME"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_TYPE_IN_USE"
    assert error(response)["message"] == (
        "This account's type is in use by its statements or card, so it cannot be changed."
    )
    assert get_account(env, emi) == before


def test_leaving_a_bank_type_with_a_statement_is_in_use(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    upload_ok(env, account)
    before = get_account(env, account)
    response = patch(env, account, {"account_subtype": "CASH"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_TYPE_IN_USE"
    assert get_account(env, account) == before


def test_leaving_a_bank_type_clears_its_number(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    assert patch(env, account, {"account_last4": "4321"}).status_code == 200
    response = patch(env, account, {"account_subtype": "CASH"}, version="2")
    assert response.status_code == 200, response.text
    assert get_account(env, account)["account_last4"] is None


# ------------------------------------------------------------ last four digits


def test_last4_is_exposed_and_the_masked_number_is_not(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    response = patch(env, account, {"account_last4": "4321"})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["account_last4"] == "4321"
    record = get_account(env, account)
    assert record["account_last4"] == "4321"
    assert "account_number_masked" not in record


@pytest.mark.parametrize("bad", ["123", "12345", "12a4", "XXXX1234"])
def test_last4_must_be_four_digits(env: ApiEnv, bad: str) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    response = patch(env, account, {"account_last4": bad})
    assert response.status_code == 422
    assert get_account(env, account)["account_last4"] is None


def test_last4_is_only_for_bank_accounts(env: ApiEnv) -> None:
    cash = env.account("Wallet", "CASH")
    response = patch(env, cash, {"account_last4": "4321"})
    assert response.status_code == 422
    assert error(response)["message"] == "Only bank accounts have a number here."
    assert get_account(env, cash)["account_last4"] is None


@pytest.mark.parametrize("institution", ["HDFC Bank", "HDFC", "hdfc bank ltd"])
def test_number_held_by_another_open_account_of_the_bank_is_refused(env: ApiEnv, institution: str) -> None:
    first = env.account("HDFC one", "BANK_SAVINGS", institution="HDFC Bank")
    second = env.account("HDFC two", "BANK_SAVINGS", institution=institution)
    assert patch(env, first, {"account_last4": "4321"}).status_code == 200
    before = get_account(env, second)
    response = patch(env, second, {"account_last4": "4321"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_NUMBER_IN_USE"
    assert get_account(env, second) == before


def test_unrecognised_institution_refuses_only_the_same_name(env: ApiEnv) -> None:
    first = env.account("Co-op one", "BANK_SAVINGS", institution=LOCAL_CO_OP)
    second = env.account("Co-op two", "BANK_SAVINGS", institution=LOCAL_CO_OP)
    assert patch(env, first, {"account_last4": "4321"}).status_code == 200
    response = patch(env, second, {"account_last4": "4321"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_NUMBER_IN_USE"


def test_unrecognised_names_are_compared_ignoring_case_and_outer_spaces(env: ApiEnv) -> None:
    first = env.account("Co-op one", "BANK_SAVINGS", institution=LOCAL_CO_OP)
    second = env.account("Co-op two", "BANK_SAVINGS", institution=f"  {LOCAL_CO_OP.upper()} ")
    assert patch(env, first, {"account_last4": "4321"}).status_code == 200
    assert patch(env, second, {"account_last4": "4321"}).status_code == 409


def test_different_unrecognised_names_may_share_a_number(env: ApiEnv) -> None:
    first = env.account("Co-op one", "BANK_SAVINGS", institution=LOCAL_CO_OP)
    second = env.account("Other one", "BANK_SAVINGS", institution="Other Co-op")
    assert patch(env, first, {"account_last4": "4321"}).status_code == 200
    assert patch(env, second, {"account_last4": "4321"}).status_code == 200


def test_blank_institution_refuses_a_number_a_supported_bank_holds(env: ApiEnv) -> None:
    hdfc = env.account("HDFC", "BANK_SAVINGS", institution="HDFC Bank")
    blank = env.account("Blank", "BANK_SAVINGS")
    assert patch(env, hdfc, {"account_last4": "4321"}).status_code == 200
    response = patch(env, blank, {"account_last4": "4321"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_NUMBER_IN_USE"


def test_blank_institution_refuses_a_number_another_blank_account_holds(env: ApiEnv) -> None:
    first = env.account("Blank one", "BANK_SAVINGS")
    second = env.account("Blank two", "BANK_SAVINGS")
    assert patch(env, first, {"account_last4": "4321"}).status_code == 200
    assert patch(env, second, {"account_last4": "4321"}).status_code == 409


def test_blank_institution_may_share_a_number_with_an_unsupported_bank(env: ApiEnv) -> None:
    named = env.account("Co-op", "BANK_SAVINGS", institution=LOCAL_CO_OP)
    blank = env.account("Blank", "BANK_SAVINGS")
    assert patch(env, named, {"account_last4": "4321"}).status_code == 200
    assert patch(env, blank, {"account_last4": "4321"}).status_code == 200


def test_number_set_by_an_approved_statement_is_locked(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    set_column(
        env,
        "UPDATE statements SET account_number_masked = ? WHERE id = ?",
        ("XXXX7777", statement_id),
    )
    before = get_account(env, account)
    response = patch(env, account, {"account_last4": "1111"})
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_NUMBER_IN_USE"
    assert error(response)["message"] == "Imported statements already set this number."
    assert get_account(env, account) == before


def test_stale_version_is_refused_and_changes_nothing(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    assert patch(env, account, {"name": "Renamed"}).status_code == 200
    before = get_account(env, account)
    response = patch(env, account, {"account_last4": "4321"}, version="1")
    assert response.status_code == 409
    assert error(response)["code"] == "VERSION_CONFLICT"
    assert get_account(env, account) == before


# ------------------------------------------------------------ opening balance: reading


def test_opening_of_an_asset_is_reported_with_its_date(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    assert opening(env, account) == {
        "opening_balance_minor": 100_000,
        "opening_date": OPEN_DAY,
        "locked_reason": None,
        "editable": True,
    }


def test_opening_of_a_liability_is_the_positive_amount_owed(env: ApiEnv) -> None:
    card = env.account("Card", "CREDIT_CARD", opening_balance_minor=50_000, opening_date=OPEN_DAY)
    assert opening(env, card)["opening_balance_minor"] == 50_000


def test_no_opening_is_zero_with_no_date(env: ApiEnv) -> None:
    account = env.account("Cash", "CASH")
    assert opening(env, account) == {
        "opening_balance_minor": 0,
        "opening_date": None,
        "locked_reason": None,
        "editable": True,
    }


def test_unknown_account_is_404(env: ApiEnv) -> None:
    response = env.client.get(f"{API}/accounts/no-such-account/opening-balance")
    assert response.status_code == 404
    response = put_opening(env, "no-such-account", 100, OPEN_DAY)
    assert response.status_code == 404


# ------------------------------------------------------------ opening balance: correcting


def test_correcting_an_asset_opening_moves_its_balance_exactly(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    assert get_account(env, account)["current_balance_minor"] == 100_000
    response = put_opening(env, account, 250_000, "2026-11-03", version="1")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["current_balance_minor"] == 250_000
    assert get_account(env, account)["version"] == 2
    assert opening(env, account) == {
        "opening_balance_minor": 250_000,
        "opening_date": "2026-11-03",
        "locked_reason": None,
        "editable": True,
    }


def test_correcting_a_liability_opening_keeps_the_owed_sign(env: ApiEnv) -> None:
    card = env.account("Card", "CREDIT_CARD", opening_balance_minor=50_000, opening_date=OPEN_DAY)
    assert get_account(env, card)["current_balance_minor"] == -50_000
    response = put_opening(env, card, 70_000, "2026-11-02", version="1")
    assert response.status_code == 200, response.text
    assert get_account(env, card)["current_balance_minor"] == -70_000
    assert opening(env, card)["opening_balance_minor"] == 70_000


def test_setting_an_opening_to_zero_clears_it(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    response = put_opening(env, account, 0, None, version="1")
    assert response.status_code == 200, response.text
    assert get_account(env, account)["current_balance_minor"] == 0
    assert opening(env, account) == {
        "opening_balance_minor": 0,
        "opening_date": None,
        "locked_reason": None,
        "editable": True,
    }


def test_an_opening_on_a_new_account_is_set_from_nothing(env: ApiEnv) -> None:
    account = env.account("Wallet", "WALLET")
    response = put_opening(env, account, 4_000, OPEN_DAY, version="1")
    assert response.status_code == 200, response.text
    assert get_account(env, account)["current_balance_minor"] == 4_000


def test_positive_amount_needs_a_date(env: ApiEnv) -> None:
    account = env.account("Wallet", "WALLET")
    response = put_opening(env, account, 4_000, None, version="1")
    assert response.status_code == 422
    assert error(response)["code"] == "VALIDATION_ERROR"


def test_future_opening_date_is_refused(env: ApiEnv) -> None:
    account = env.account("Wallet", "WALLET")
    response = put_opening(env, account, 4_000, TODAY_PLUS_ONE, version="1")
    assert response.status_code == 422
    assert error(response)["message"] == "The opening date cannot be in the future."
    assert get_account(env, account)["version"] == 1


def test_closed_account_is_refused_and_changes_nothing(env: ApiEnv) -> None:
    account = env.account("Old wallet", "WALLET")
    assert patch(env, account, {"is_active": False}).status_code == 200
    before = get_account(env, account)
    response = put_opening(env, account, 4_000, OPEN_DAY, version=str(before["version"]))
    assert response.status_code == 409
    assert error(response)["code"] == "ACCOUNT_CLOSED"
    assert error(response)["message"] == "Reopen this account first."
    assert get_account(env, account) == before
    assert entry_count(env) == 0


def test_approved_statement_locks_the_opening(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS", opening_balance_minor=500_000, opening_date=OPEN_DAY)
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    assert opening(env, account)["editable"] is False
    before = get_account(env, account)
    response = put_opening(env, account, 5_000, OPEN_DAY, version=str(before["version"]))
    assert response.status_code == 409
    assert error(response)["code"] == "OPENING_BALANCE_LOCKED"
    assert get_account(env, account) == before


def test_unchanged_opening_is_a_noop(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    count = entry_count(env)
    response = put_opening(env, account, 100_000, OPEN_DAY, version="1")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["version"] == 1
    assert entry_count(env) == count


def test_replay_with_the_same_key_posts_nothing(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS")
    first = put_opening(env, account, 100_000, OPEN_DAY, version="1", idempotency_key="edit-1")
    assert first.status_code == 200, first.text
    count = entry_count(env)
    replay = put_opening(env, account, 100_000, OPEN_DAY, version="1", idempotency_key="edit-1")
    assert replay.status_code == 200, replay.text
    assert replay.json()["data"]["version"] == 2
    assert entry_count(env) == count
    assert get_account(env, account)["current_balance_minor"] == 100_000


def test_replay_of_a_zero_opening_is_recognised_before_the_version_check(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    assert put_opening(env, account, 0, None, version="1", idempotency_key="zero-1").status_code == 200
    replay = put_opening(env, account, 0, None, version="1", idempotency_key="zero-1")
    assert replay.status_code == 200, replay.text
    assert get_account(env, account)["current_balance_minor"] == 0


def test_same_key_with_another_body_is_a_conflict(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS")
    assert put_opening(env, account, 100_000, OPEN_DAY, idempotency_key="edit-2").status_code == 200
    count = entry_count(env)
    response = put_opening(env, account, 999_000, OPEN_DAY, version="2", idempotency_key="edit-2")
    assert response.status_code == 409
    assert error(response)["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert entry_count(env) == count
    assert get_account(env, account)["current_balance_minor"] == 100_000


def test_stale_version_is_refused_for_the_opening(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS")
    assert patch(env, account, {"name": "Renamed"}).status_code == 200
    before = get_account(env, account)
    response = put_opening(env, account, 100_000, OPEN_DAY, version="1")
    assert response.status_code == 409
    assert error(response)["code"] == "VERSION_CONFLICT"
    assert get_account(env, account) == before


def test_moving_the_opening_earlier_lets_an_older_statement_commit(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS", opening_balance_minor=1_000_000, opening_date="2026-11-05")
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 409
    moved = put_opening(env, account, 1_000_000, OPEN_DAY, version="1")
    assert moved.status_code == 200, moved.text
    committed = commit(env, statement_id)
    assert committed.status_code == 201, committed.text
    assert get_account(env, account)["current_balance_minor"] == CLOSING_MINOR
    env.assert_ledger_clean()


def test_zero_opening_then_statement_import_reaches_the_closing_balance(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS", opening_balance_minor=500_000, opening_date=OPEN_DAY)
    assert put_opening(env, account, 0, None, version="1").status_code == 200
    assert get_account(env, account)["current_balance_minor"] == 0
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    assert get_account(env, account)["current_balance_minor"] == CLOSING_MINOR
    assert opening(env, account)["opening_balance_minor"] == 1_000_000
    assert opening(env, account)["editable"] is False
    env.assert_ledger_clean()


# ------------------------------------------------------------ correction round


def test_locked_reason_is_null_when_nothing_locks_the_opening(env: ApiEnv) -> None:
    account = env.account("Savings", "BANK_SAVINGS", opening_balance_minor=100_000, opening_date=OPEN_DAY)
    state = opening(env, account)
    assert state["locked_reason"] is None
    assert state["editable"] is True


def test_locked_reason_is_closed_for_a_closed_account(env: ApiEnv) -> None:
    account = env.account("Old wallet", "WALLET")
    assert patch(env, account, {"is_active": False}).status_code == 200
    state = opening(env, account)
    assert state["locked_reason"] == "ACCOUNT_CLOSED"
    assert state["editable"] is False


def test_locked_reason_is_statements_after_a_commit(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS", opening_balance_minor=500_000, opening_date=OPEN_DAY)
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    state = opening(env, account)
    assert state["locked_reason"] == "STATEMENTS"
    assert state["editable"] is False


def test_version_conflict_carries_the_last4_of_the_current_record(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    assert patch(env, account, {"account_last4": "4321"}).status_code == 200
    response = patch(env, account, {"name": "Stale"}, version="1")
    assert response.status_code == 409
    current = response.json()["meta"]["current"]
    assert current["account_last4"] == "4321"
    assert "account_number_masked" not in current


def test_opening_version_conflict_carries_the_last4(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS")
    assert patch(env, account, {"account_last4": "4321"}).status_code == 200
    response = put_opening(env, account, 100_000, OPEN_DAY, version="1")
    assert response.status_code == 409
    assert response.json()["meta"]["current"]["account_last4"] == "4321"


def test_reversed_opening_is_not_counted_before_a_statement_start(env: ApiEnv) -> None:
    account = env.account("HDFC", "BANK_SAVINGS", opening_balance_minor=1_000_000, opening_date="2026-10-01")
    transactions = env.client.get(f"{API}/transactions").json()["data"]
    opening_tx = next(
        t for t in transactions if t["entry_type"] == "OPENING_BALANCE" and t["account_id"] == account
    )
    env.post(f"/transactions/{opening_tx['id']}/reverse", {"transaction_date": "2026-11-05"}, **key())
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    assert get_account(env, account)["current_balance_minor"] == CLOSING_MINOR
    env.assert_ledger_clean()
