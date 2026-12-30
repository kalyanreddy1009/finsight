"""/wealth endpoints, and what the balance match does to the rest of the ledger."""

import json
import logging

import pytest

from app.ai import assistant
from app.finance import category_rollups, queries
from app.mcp import tools
from tests.api_helpers import API, START, ApiEnv, build_env, key

ISIN = "INE002A01018"
TODAY = START.date()


@pytest.fixture
def env(tmp_path) -> ApiEnv:
    return build_env(tmp_path)


@pytest.fixture
def mf(env: ApiEnv) -> str:
    return env.account("Funds", "INVESTMENT_MF")


def body(account_id: str, **changes) -> dict:
    fields = {
        "account_id": account_id,
        "instrument_name": "Index Fund",
        "asset_class": "EQUITY_MF",
        "isin": ISIN,
        "folio_number": "SECRET-FOLIO-9",
        "units_micro": 100_000_000,
        "nav_micro": 11_000_000,
        "cost_basis_minor": 100_000,
        "valuation_date": "2026-11-12",
    }
    return {**fields, **changes}


def make(env: ApiEnv, account_id: str, **changes) -> dict:
    return env.post("/wealth/holdings", body(account_id, **changes), **key())["data"]


BUY = {"flow_date": "2025-11-12", "kind": "BUY", "amount_minor": 100_000, "units_micro": 100_000_000}


def portfolio_of(env: ApiEnv) -> dict:
    response = env.client.get(f"{API}/wealth/portfolio")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def match(env: ApiEnv, account_id: str, expected: int, headers: dict | None = None):
    return env.client.post(
        f"{API}/wealth/accounts/{account_id}/match-balance",
        json={"expected_value_minor": expected},
        headers=headers or key(),
    )


def error(response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/wealth/portfolio"),
        ("post", "/wealth/holdings"),
        ("patch", "/wealth/holdings/x"),
        ("delete", "/wealth/holdings/x"),
        ("get", "/wealth/holdings/x/cashflows"),
        ("post", "/wealth/holdings/x/cashflows"),
        ("delete", "/wealth/holdings/x/cashflows/y"),
        ("post", "/wealth/accounts/x/match-balance"),
    ],
)
def test_every_endpoint_needs_a_token(env: ApiEnv, method: str, path: str) -> None:
    assert env.anon.request(method, f"{API}{path}", json={}).status_code == 401


def test_create_then_read_the_portfolio(env: ApiEnv, mf: str) -> None:
    created = make(env, mf)
    assert (created["value_minor"], created["version"], created["xirr_reason"]) == (110_000, 1, "NO_HISTORY")
    summary = portfolio_of(env)
    assert summary["holdings"] == [created]
    assert summary["total_value_minor"] == 110_000
    assert summary["as_of"] == "2026-11-12"
    assert summary["allocation"] == [
        {"asset_class": "EQUITY_MF", "value_minor": 110_000, "share_bps": 10_000}
    ]
    env.assert_ledger_clean()
    assert env.sql("SELECT COUNT(*) FROM journal_entries")[0][0] == 0


def test_create_replay_makes_one_holding(env: ApiEnv, mf: str) -> None:
    headers = key()
    first = env.post("/wealth/holdings", body(mf), **headers)["data"]
    assert env.post("/wealth/holdings", body(mf), **headers)["data"] == first
    changed = env.client.post(f"{API}/wealth/holdings", json=body(mf, cost_basis_minor=1), headers=headers)
    assert error(changed) == (409, "IDEMPOTENCY_KEY_REUSED")
    assert len(portfolio_of(env)["holdings"]) == 1


def test_create_needs_a_key(env: ApiEnv, mf: str) -> None:
    response = env.client.post(f"{API}/wealth/holdings", json=body(mf))
    assert error(response) == (400, "MISSING_IDEMPOTENCY_KEY")


@pytest.mark.parametrize(
    "changes",
    [
        {"units_micro": 1.5},
        {"units_micro": "100"},
        {"cost_basis_minor": 2**64},
        {"nav_micro": 2**64},
        {"units_micro": 10**17, "nav_micro": 10**15},
        {"valuation_date": "2026-11-13"},
        {"isin": "INE002A01019"},
        {"surprise": 1},
    ],
)
def test_bad_holding_body_is_a_422(env: ApiEnv, mf: str, changes: dict) -> None:
    response = env.client.post(f"{API}/wealth/holdings", json=body(mf, **changes), headers=key())
    assert response.status_code == 422, response.text


def test_liability_and_duplicate_are_refused(env: ApiEnv, mf: str) -> None:
    card = env.account("Card", "CREDIT_CARD")
    refused = env.client.post(f"{API}/wealth/holdings", json=body(card), headers=key())
    assert error(refused) == (422, "NOT_AN_INVESTMENT_ACCOUNT")
    make(env, mf)
    again = env.client.post(f"{API}/wealth/holdings", json=body(mf), headers=key())
    assert error(again) == (409, "DUPLICATE_HOLDING")


def test_update_and_delete_need_the_current_version(env: ApiEnv, mf: str) -> None:
    url = f"{API}/wealth/holdings/{make(env, mf)['id']}"
    change = {"nav_micro": 12_000_000}
    assert error(env.client.patch(url, json=change)) == (428, "PRECONDITION_REQUIRED")
    updated = env.client.patch(url, json=change, headers={"If-Match": "1"}).json()["data"]
    assert (updated["value_minor"], updated["version"]) == (120_000, 2)
    stale = env.client.patch(url, json=change, headers={"If-Match": "1"})
    assert error(stale) == (409, "VERSION_CONFLICT")
    assert stale.json()["meta"]["current"]["version"] == 2
    assert error(env.client.delete(url, headers={"If-Match": "1"})) == (409, "VERSION_CONFLICT")
    assert env.client.delete(url, headers={"If-Match": "2"}).json()["data"] == {"deleted": True}
    assert env.client.delete(url, headers={"If-Match": "2"}).status_code == 404


@pytest.mark.parametrize("change", [{}, {"nav_micro": None}, {"account_id": "x"}, {"asset_class": "FD"}])
def test_bad_patch_is_a_422(env: ApiEnv, mf: str, change: dict) -> None:
    url = f"{API}/wealth/holdings/{make(env, mf)['id']}"
    assert env.client.patch(url, json=change, headers={"If-Match": "1"}).status_code == 422


def test_cashflows_are_listed_added_and_deleted(env: ApiEnv, mf: str) -> None:
    holding_id = make(env, mf)["id"]
    url = f"{API}/wealth/holdings/{holding_id}/cashflows"
    headers = key()
    first = env.client.post(url, json=BUY, headers=headers)
    assert first.status_code == 201, first.text
    assert env.client.post(url, json=BUY, headers=headers).json() == first.json()
    listed = env.client.get(url).json()
    assert [item["kind"] for item in listed["data"]] == ["BUY"]
    assert listed["data"][0]["source"] == "MANUAL" and "fingerprint" not in listed["data"][0]
    assert listed["meta"] == {"holding_version": 2}
    assert portfolio_of(env)["xirr_bps"] == 1000
    one = f"{url}/{listed['data'][0]['id']}"
    assert error(env.client.delete(one)) == (428, "PRECONDITION_REQUIRED")
    assert error(env.client.delete(one, headers={"If-Match": "1"})) == (409, "VERSION_CONFLICT")
    deleted = env.client.delete(one, headers={"If-Match": "2"}).json()["data"]
    assert deleted == {"deleted": True, "holding_version": 3}
    assert env.client.get(url).json()["data"] == []


def test_the_same_key_for_another_holding_is_refused(env: ApiEnv, mf: str) -> None:
    one, two = make(env, mf)["id"], make(env, mf, folio_number="2")["id"]
    headers = key()
    env.post(f"/wealth/holdings/{one}/cashflows", BUY, **headers)
    other = env.client.post(f"{API}/wealth/holdings/{two}/cashflows", json=BUY, headers=headers)
    assert error(other) == (409, "IDEMPOTENCY_KEY_REUSED")


@pytest.mark.parametrize(
    "changes",
    [{"flow_date": "2026-11-13"}, {"amount_minor": 2**63}, {"amount_minor": 0}, {"source": "CAS_PDF"}],
)
def test_bad_cashflow_body_is_a_422(env: ApiEnv, mf: str, changes: dict) -> None:
    url = f"{API}/wealth/holdings/{make(env, mf)['id']}/cashflows"
    assert env.client.post(url, json={**BUY, **changes}, headers=key()).status_code == 422


def test_folio_stays_out_of_logs_and_assistant_reads(env: ApiEnv, mf: str, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    make(env, mf)
    other = make(env, mf, folio_number="2", units_micro=0)
    refused = [
        env.client.post(f"{API}/wealth/holdings", json=body(mf), headers=key()),
        env.client.patch(
            f"{API}/wealth/holdings/{other['id']}",
            json={"folio_number": "SECRET-FOLIO-9"},
            headers={"If-Match": "1"},
        ),
    ]
    assert [error(response) for response in refused] == [(409, "DUPLICATE_HOLDING")] * 2
    assert not any("SECRET-FOLIO-9" in response.text for response in refused)
    assert match(env, mf, 110_000).status_code == 200
    with env.db() as conn:
        seen = json.dumps(
            [
                assistant.build_facts(conn, TODAY),
                tools.accounts_and_balances(conn),
                tools.list_transactions(conn, limit=200),
                tools.monthly_summary(conn, None, TODAY),
            ]
        )
    assert "SECRET-FOLIO-9" not in seen
    assert "SECRET-FOLIO-9" not in caplog.text


# ------------------------------------------------------------- balance match


def spending_picture(env: ApiEnv) -> str:
    """Everything that reports income or spending, plus safe-to-spend."""
    with env.db() as conn:
        dashboard = queries.dashboard_summary(conn, TODAY)
        dashboard.pop("net_worth_minor")
        facts = assistant.build_facts(conn, TODAY)
        summary = tools.monthly_summary(conn, None, TODAY)
        summary.pop("net_worth_minor")
        return json.dumps(
            [
                dashboard,
                facts["spending"],
                facts["safe_to_spend"],
                category_rollups.monthly_totals(conn, TODAY),
                summary,
                tools.spending_by_category(conn, "2026-09-01", "2026-11-30"),
                tools.spending_by_merchant(conn, "2026-09-01", "2026-11-30"),
                tools.list_transactions(conn, limit=200),
                tools.tax_summary(conn, None, TODAY),
            ],
            sort_keys=True,
        )


def history(env: ApiEnv) -> dict[str, int]:
    points = env.client.get(f"{API}/net-worth/history").json()["data"]["points"]
    return {point["month"]: point["net_worth_minor"] for point in points}


def balance(env: ApiEnv, account_id: str) -> int:
    return env.sql("SELECT current_balance_minor FROM accounts WHERE id = ?", (account_id,))[0][0]


def test_match_posts_the_difference_without_income_or_spending(env: ApiEnv) -> None:
    bank = env.account("Bank", opening_balance_minor=500_000, opening_date="2026-09-01")
    funds = env.account("Funds", "INVESTMENT_MF", opening_balance_minor=100_000, opening_date="2026-09-01")
    env.expense(bank, env.category("Food"), 2_000, "2026-11-03")
    make(env, funds)
    before, months = spending_picture(env), history(env)

    data = match(env, funds, 110_000).json()["data"]

    assert (data["posted_minor"], data["ledger_balance_minor"]) == (10_000, 110_000)
    assert balance(env, funds) == 110_000
    assert spending_picture(env) == before
    after = history(env)
    assert (after["2026-09"], after["2026-10"]) == (months["2026-09"], months["2026-10"])
    assert after["2026-11"] == months["2026-11"] + 10_000
    entry = env.sql(
        "SELECT entry_type, entry_date, status FROM journal_entries WHERE id = ?", (data["journal_entry_id"],)
    )[0]
    assert tuple(entry) == ("STANDARD", "2026-11-12", "POSTED")
    lines = env.sql(
        "SELECT account_id, signed_amount_minor, memo FROM journal_lines WHERE journal_entry_id = ? "
        "ORDER BY signed_amount_minor",
        (data["journal_entry_id"],),
    )
    assert [tuple(line) for line in lines] == [
        ("sys-opening-equity", -10_000, "Investment value update"),
        (funds, 10_000, "Investment value update"),
    ]
    assert (
        env.sql("SELECT COUNT(*) FROM transactions WHERE journal_entry_id = ?", (data["journal_entry_id"],))[
            0
        ][0]
        == 0
    )
    env.assert_ledger_clean()


def test_match_lowers_a_balance_and_skips_a_zero_difference(env: ApiEnv) -> None:
    funds = env.account("Funds", "INVESTMENT_MF", opening_balance_minor=150_000, opening_date="2026-09-01")
    make(env, funds)
    assert match(env, funds, 110_000).json()["data"]["posted_minor"] == -40_000
    entries = env.sql("SELECT COUNT(*) FROM journal_entries")[0][0]
    again = match(env, funds, 110_000).json()["data"]
    assert (again["posted_minor"], again["journal_entry_id"]) == (0, None)
    assert env.sql("SELECT COUNT(*) FROM journal_entries")[0][0] == entries
    env.assert_ledger_clean()


def test_match_replay_posts_once(env: ApiEnv, mf: str) -> None:
    holding_id = make(env, mf)["id"]
    headers = key()
    first = match(env, mf, 110_000, headers).json()
    changed = env.client.patch(
        f"{API}/wealth/holdings/{holding_id}", json={"nav_micro": 1}, headers={"If-Match": "1"}
    )
    assert changed.status_code == 200
    assert match(env, mf, 110_000, headers).json() == first
    assert error(match(env, mf, 5, headers)) == (409, "IDEMPOTENCY_KEY_REUSED")
    assert balance(env, mf) == 110_000


def test_match_refusals(env: ApiEnv, mf: str) -> None:
    assert error(match(env, mf, 0)) == (409, "NO_HOLDINGS")
    make(env, mf)
    assert error(match(env, mf, 109_999)) == (409, "HOLDINGS_CHANGED")
    assert error(match(env, "nope", 0)) == (404, "NOT_FOUND")
    bank = env.account("Bank")
    assert error(match(env, bank, 0)) == (422, "NOT_AN_INVESTMENT_ACCOUNT")
    assert match(env, mf, 2**63).status_code == 422
    keyless = env.client.post(
        f"{API}/wealth/accounts/{mf}/match-balance", json={"expected_value_minor": 110_000}
    )
    assert error(keyless) == (400, "MISSING_IDEMPOTENCY_KEY")
    assert env.sql("SELECT COUNT(*) FROM journal_entries")[0][0] == 0


def test_match_on_a_closed_account_is_refused(env: ApiEnv, mf: str) -> None:
    make(env, mf)
    # Closing is refused now, but an older database can hold such an account.
    env.sql("UPDATE accounts SET is_active = 0 WHERE id = ?", (mf,))
    assert error(match(env, mf, 110_000)) == (409, "ACCOUNT_CLOSED")
    refused = env.client.post(f"{API}/wealth/holdings", json=body(mf, folio_number="2"), headers=key())
    assert error(refused) == (409, "ACCOUNT_CLOSED")


def delete_holding(env: ApiEnv, holding_id: str) -> None:
    url = f"{API}/wealth/holdings/{holding_id}"
    assert env.client.delete(url, headers={"If-Match": "1"}).status_code == 200


def test_match_clears_the_balance_after_every_holding_is_deleted(env: ApiEnv, mf: str) -> None:
    holding_id = make(env, mf)["id"]
    assert match(env, mf, 110_000).status_code == 200
    delete_holding(env, holding_id)
    assert error(match(env, mf, 110_000)) == (409, "NO_HOLDINGS")

    data = match(env, mf, 0).json()["data"]

    assert (data["posted_minor"], data["holdings_value_minor"], data["ledger_balance_minor"]) == (
        -110_000,
        0,
        0,
    )
    assert balance(env, mf) == 0
    again = match(env, mf, 0).json()["data"]
    assert (again["posted_minor"], again["journal_entry_id"]) == (0, None)
    env.assert_ledger_clean()


def test_a_never_matched_account_without_holdings_keeps_its_balance(env: ApiEnv) -> None:
    funds = env.account("Funds", "INVESTMENT_MF", opening_balance_minor=100_000, opening_date="2026-09-01")
    delete_holding(env, make(env, funds)["id"])
    assert error(match(env, funds, 0)) == (409, "NO_HOLDINGS")
    assert balance(env, funds) == 100_000


def test_an_emptied_account_stays_listed_until_its_old_value_is_cleared(env: ApiEnv, mf: str) -> None:
    def listed() -> list[dict]:
        return env.client.get(f"{API}/wealth/portfolio").json()["data"]["accounts"]

    never_matched = env.account(
        "Other funds", "INVESTMENT_MF", opening_balance_minor=100_000, opening_date="2026-09-01"
    )
    delete_holding(env, make(env, never_matched, folio_number="2")["id"])
    holding_id = make(env, mf)["id"]
    assert match(env, mf, 110_000).status_code == 200
    delete_holding(env, holding_id)

    before = listed()
    assert match(env, mf, 0).status_code == 200

    assert [(a["account_id"], a["holdings_value_minor"], a["ledger_balance_minor"]) for a in before] == [
        (mf, 0, 110_000)
    ]
    assert listed() == []


def patch_account(env: ApiEnv, account_id: str, version: int, **changes):
    return env.client.patch(f"{API}/accounts/{account_id}", json=changes, headers={"If-Match": str(version)})


def test_an_account_with_valued_holdings_cannot_be_closed(env: ApiEnv, mf: str) -> None:
    holding_id = make(env, mf)["id"]

    assert error(patch_account(env, mf, 1, is_active=False)) == (409, "ACCOUNT_HAS_HOLDINGS")

    delete_holding(env, holding_id)
    assert patch_account(env, mf, 1, is_active=False).status_code == 200


def test_an_account_whose_holdings_are_all_sold_can_be_closed_but_keeps_its_kind(
    env: ApiEnv, mf: str
) -> None:
    make(env, mf, units_micro=0, cost_basis_minor=0)

    assert error(patch_account(env, mf, 1, account_subtype="CASH")) == (409, "ACCOUNT_HAS_HOLDINGS")
    assert patch_account(env, mf, 1, account_subtype="INVESTMENT_DEMAT").status_code == 200
    assert patch_account(env, mf, 2, is_active=False).status_code == 200
