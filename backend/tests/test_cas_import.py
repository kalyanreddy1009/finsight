"""The two CAS endpoints: preview, atomic import, matching, overlaps and privacy."""

import hashlib
import logging
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.api_helpers import API, ApiEnv, build_env, key
from tests.cas_pdfs import ISIN_A, ISIN_B, PERSONAL, Cas, Row, Scheme, buy, make_cas_pdf, stamp

APR, MAY, JUN = date(2025, 4, 1), date(2025, 5, 2), date(2025, 6, 3)
NAME = "Sample Flexi Cap Fund - Direct Growth"
FOLIO = "91234567/89"


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def mf(env: ApiEnv) -> str:
    return env.account("Funds", "INVESTMENT_MF")


def scheme(*rows: Row, **changes: Any) -> Scheme:
    return Scheme(**{"name": NAME, "rows": rows or (buy(APR, 100_000, 100_000),), **changes})


def pdf(*schemes: Scheme, **changes: Any) -> bytes:
    return make_cas_pdf(Cas(schemes or (scheme(),), **changes))


def preview(env: ApiEnv, account_id: str, content: bytes, **form: str) -> Any:
    return env.client.post(
        f"{API}/wealth/cas/preview",
        data={"account_id": account_id, **form},
        files={"file": ("cas.pdf", content, "application/pdf")},
    )


def importing(env: ApiEnv, account_id: str, content: bytes, headers: dict | None = None, **form: str) -> Any:
    data = {"account_id": account_id, "file_hash": hashlib.sha256(content).hexdigest(), **form}
    return env.client.post(
        f"{API}/wealth/cas/import",
        data=data,
        files={"file": ("cas.pdf", content, "application/pdf")},
        headers=key() if headers is None else headers,
    )


def data(response: Any) -> Any:
    assert response.status_code == 200, response.text
    return response.json()["data"]


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def counts(added: int = 0, updated: int = 0, unchanged: int = 0, flows: int = 0) -> dict:
    return {
        "holdings_added": added,
        "holdings_updated": updated,
        "holdings_unchanged": unchanged,
        "cashflows_added": flows,
    }


def stored(env: ApiEnv) -> tuple[int, int]:
    return (
        env.sql("SELECT COUNT(*) FROM investment_holdings")[0][0],
        env.sql("SELECT COUNT(*) FROM holding_cashflows")[0][0],
    )


def portfolio_of(env: ApiEnv) -> dict:
    return data(env.client.get(f"{API}/wealth/portfolio"))


def manual(env: ApiEnv, account_id: str, **changes: Any) -> str:
    body = {
        "account_id": account_id,
        "instrument_name": NAME,
        "asset_class": "EQUITY_MF",
        "isin": ISIN_A,
        "folio_number": FOLIO,
        "units_micro": 100_000_000,
        "nav_micro": 11_000_000,
        "cost_basis_minor": 100_000,
        "valuation_date": "2026-03-31",
        **changes,
    }
    return env.post("/wealth/holdings", body, **key())["data"]["id"]


def add_flow(env: ApiEnv, holding_id: str, day: str, amount: int, units: int, kind: str = "BUY") -> None:
    body = {"flow_date": day, "kind": kind, "amount_minor": amount, "units_micro": units}
    env.post(f"/wealth/holdings/{holding_id}/cashflows", body, **key())


def test_preview_shows_each_scheme_and_writes_nothing(env: ApiEnv, mf: str) -> None:
    content = pdf()
    shown = data(preview(env, mf, content))

    assert shown == {
        "file_hash": hashlib.sha256(content).hexdigest(),
        "period_start": "2025-04-01",
        "period_end": "2026-03-31",
        "schemes": [
            {
                "instrument_name": NAME,
                "isin": ISIN_A,
                "folio_last4": "4567",
                "asset_class": "EQUITY_MF",
                "units_micro": 100_000_000,
                "nav_micro": 11_000_000,
                "cost_basis_minor": 100_000,
                "value_minor": 110_000,
                "valuation_date": "2026-03-31",
                "new_cashflows": 1,
                "known_cashflows": 0,
                "status": "NEW",
                "history_starts_after_purchase": False,
            }
        ],
        "skipped": [],
    }
    assert stored(env) == (0, 0)


@pytest.mark.parametrize(
    ("name", "asset_class"),
    [
        ("Sample Liquid Fund - Growth", "DEBT_MF"),
        ("Sample Gilt Fund", "DEBT_MF"),
        ("Sample Corporate Bond Fund", "DEBT_MF"),
        ("Sample Equity and Debt Hybrid Fund", "HYBRID_MF"),
        ("Sample Balanced Advantage Fund", "HYBRID_MF"),
        ("Sample Arbitrage Fund", "HYBRID_MF"),
        ("Sample Nifty 50 ETF", "ETF"),
        ("Sample Long Term Equity Fund", "EQUITY_MF"),
        ("Sample Savings Fund", "DEBT_MF"),
        ("Sample Equity Savings Fund", "HYBRID_MF"),
    ],
)
def test_asset_class_is_inferred_from_the_name(env: ApiEnv, mf: str, name: str, asset_class: str) -> None:
    shown = data(preview(env, mf, pdf(scheme(name=name))))

    assert shown["schemes"][0]["asset_class"] == asset_class


def test_import_adds_holdings_and_flows(env: ApiEnv, mf: str) -> None:
    content = pdf(scheme(), scheme(isin=ISIN_B, name="Sample Liquid Fund"))

    assert data(importing(env, mf, content)) == counts(added=2, flows=2)
    held = portfolio_of(env)["holdings"]
    assert {(h["isin"], h["folio_number"], h["valuation_source"]) for h in held} == {
        (ISIN_A, FOLIO, "CAS_PDF"),
        (ISIN_B, FOLIO, "CAS_PDF"),
    }


def test_importing_again_changes_nothing(env: ApiEnv, mf: str) -> None:
    content = pdf()
    data(importing(env, mf, content))

    assert data(importing(env, mf, content)) == counts(unchanged=1)
    assert data(preview(env, mf, content))["schemes"][0]["status"] == "NO_CHANGE"
    assert stored(env) == (1, 1)


def test_the_same_key_replays_the_first_result(env: ApiEnv, mf: str) -> None:
    headers, content = key(), pdf()

    first = data(importing(env, mf, content, headers))
    assert data(importing(env, mf, content, headers)) == first == counts(added=1, flows=1)
    assert error(importing(env, mf, pdf(scheme(isin=ISIN_B)), headers)) == (409, "IDEMPOTENCY_KEY_REUSED")


def test_an_overlapping_cas_adds_only_what_is_new(env: ApiEnv, mf: str) -> None:
    twins = (buy(MAY, 50_000, 50_000), buy(MAY, 50_000, 50_000))
    first = (buy(APR, 100_000, 100_000), *twins)
    data(importing(env, mf, pdf(scheme(*first, cost_minor=200_000), end=date(2025, 5, 31))))
    later = scheme(*twins, buy(JUN, 100_000, 90_000), opening=100_000, cost_minor=300_000)
    content = pdf(later, start=date(2025, 5, 1))

    shown = data(preview(env, mf, content))["schemes"][0]
    assert (shown["new_cashflows"], shown["known_cashflows"], shown["status"]) == (1, 2, "UPDATE")
    assert shown["history_starts_after_purchase"] is False  # the first import holds the start
    assert data(importing(env, mf, content)) == counts(updated=1, flows=1)
    assert stored(env) == (1, 4)
    holding = portfolio_of(env)["holdings"][0]
    assert (holding["units_micro"], holding["xirr_reason"]) == (290_000_000, None)


def test_a_history_that_starts_late_is_reported_incomplete(env: ApiEnv, mf: str) -> None:
    data(importing(env, mf, pdf(scheme(opening=50_000))))

    assert portfolio_of(env)["holdings"][0]["xirr_reason"] == "HISTORY_INCOMPLETE"


def test_an_older_cas_adds_flows_but_keeps_the_newer_figures(env: ApiEnv, mf: str) -> None:
    manual(env, mf, units_micro=200_000_000, valuation_date="2026-11-01")

    assert data(preview(env, mf, pdf()))["schemes"][0]["status"] == "OLDER_THAN_SAVED"
    assert data(importing(env, mf, pdf())) == counts(unchanged=1, flows=1)
    holding = portfolio_of(env)["holdings"][0]
    assert (holding["units_micro"], holding["valuation_date"]) == (200_000_000, "2026-11-01")


def test_an_update_keeps_the_owner_name_and_class(env: ApiEnv, mf: str) -> None:
    manual(env, mf, asset_class="HYBRID_MF", instrument_name="My fund", valuation_date="2026-03-31",
           nav_micro=1_000_000)  # fmt: skip

    assert data(importing(env, mf, pdf())) == counts(updated=1, flows=1)
    holding = portfolio_of(env)["holdings"][0]
    assert (holding["instrument_name"], holding["asset_class"]) == ("My fund", "HYBRID_MF")
    assert (holding["nav_micro"], holding["valuation_source"]) == (11_000_000, "CAS_PDF")


def test_a_manual_flow_like_a_cas_flow_is_known_once(env: ApiEnv, mf: str) -> None:
    holding_id = manual(env, mf, units_micro=200_000_000, cost_basis_minor=200_000)
    add_flow(env, holding_id, "2025-04-01", 100_000, 100_000_000)
    rows = (buy(APR, 99_995, 100_000), stamp(APR, 5), buy(APR, 99_995, 100_000), stamp(APR, 5))
    content = pdf(scheme(*rows, cost_minor=200_000))

    assert data(importing(env, mf, content)) == counts(updated=1, flows=1)
    assert stored(env) == (1, 2)


def test_the_yearly_return_equals_the_same_flows_entered_by_hand(env: ApiEnv, mf: str) -> None:
    rows = (
        buy(APR, 499_975, 500_000),
        stamp(APR, 25),
        Row(MAY, "IDCW Payout", 5_000),
        Row(JUN, "Redemption", -120_000, -100_000),
        Row(JUN, "*** STT Paid ***", 10),
    )
    data(importing(env, mf, pdf(scheme(*rows, cost_minor=400_000))))
    other = env.account("By hand", "INVESTMENT_MF")
    holding_id = manual(env, other, units_micro=400_000_000, cost_basis_minor=400_000)
    add_flow(env, holding_id, "2025-04-01", 500_000, 500_000_000)
    add_flow(env, holding_id, "2025-05-02", 5_000, 0, "DIVIDEND_PAYOUT")
    add_flow(env, holding_id, "2025-06-03", 119_990, 100_000_000, "SELL")

    imported, by_hand = sorted(portfolio_of(env)["holdings"], key=lambda h: h["id"] == holding_id)
    assert imported["xirr_bps"] is not None
    assert imported["xirr_bps"] == by_hand["xirr_bps"]


def test_a_sold_out_scheme_is_imported_with_its_history(env: ApiEnv, mf: str) -> None:
    rows = (buy(APR, 100_000, 100_000), Row(date(2025, 9, 3), "Redemption", -120_000, -100_000))

    assert data(importing(env, mf, pdf(scheme(*rows, cost_minor=0)))) == counts(added=1, flows=2)
    holding = portfolio_of(env)["holdings"][0]
    assert (holding["units_micro"], holding["xirr_reason"]) == (0, None)


@pytest.mark.parametrize("stated", [None, ISIN_A[:-1] + str((int(ISIN_A[-1]) + 1) % 10)])
def test_a_scheme_without_a_valid_isin_is_skipped(env: ApiEnv, mf: str, stated: str | None) -> None:
    content = pdf(scheme(isin=stated, name="Old Fund"), scheme())

    shown = data(preview(env, mf, content))
    assert [s["instrument_name"] for s in shown["skipped"]] == ["Old Fund"]
    assert "ISIN" in shown["skipped"][0]["reason"]
    assert data(importing(env, mf, content)) == counts(added=1, flows=1)


def test_a_purchase_reversed_after_it_was_saved_stops_the_import(env: ApiEnv, mf: str) -> None:
    rows = (buy(APR, 100_000, 100_000), buy(MAY, 50_000, 50_000))
    data(importing(env, mf, pdf(scheme(*rows, cost_minor=150_000), end=date(2025, 5, 31))))
    later = (*rows, Row(JUN, "Purchase - Reversal", -50_000, -50_000))

    response = importing(env, mf, pdf(scheme(*later)))
    assert error(response) == (409, "CAS_REVERSED_FLOW_SAVED")
    assert stored(env) == (1, 2)


def test_a_holding_saved_without_a_folio_is_not_doubled(env: ApiEnv, mf: str) -> None:
    manual(env, mf, folio_number=None)

    assert error(importing(env, mf, pdf())) == (409, "CAS_HOLDING_NEEDS_FOLIO")
    assert stored(env) == (1, 0)


def test_one_refused_write_leaves_nothing(env: ApiEnv, mf: str) -> None:
    good = scheme()
    bad = scheme(isin=ISIN_B, nav_date=date(2027, 3, 31))  # after today

    assert importing(env, mf, pdf(good, bad)).status_code == 422
    assert stored(env) == (0, 0)


def test_a_file_that_does_not_add_up_is_refused(env: ApiEnv, mf: str) -> None:
    content = pdf(scheme(), scheme(isin=ISIN_B, closing=1))

    for response in (preview(env, mf, content), importing(env, mf, content)):
        assert error(response) == (422, "CAS_DOES_NOT_ADD_UP")
    assert stored(env) == (0, 0)


def test_the_hash_must_be_of_the_file_sent(env: ApiEnv, mf: str) -> None:
    response = importing(env, mf, pdf(), file_hash="0" * 64)

    assert error(response) == (409, "CAS_FILE_CHANGED")
    assert stored(env) == (0, 0)


def test_import_needs_a_key_and_a_token(env: ApiEnv, mf: str) -> None:
    assert error(importing(env, mf, pdf(), {})) == (400, "MISSING_IDEMPOTENCY_KEY")
    files = {"file": ("cas.pdf", pdf(), "application/pdf")}
    response = env.anon.post(f"{API}/wealth/cas/preview", data={"account_id": mf}, files=files)
    assert response.status_code == 401


@pytest.mark.parametrize("subtype", ["FIXED_DEPOSIT", "BANK_SAVINGS"])
def test_only_fund_and_demat_accounts(env: ApiEnv, subtype: str) -> None:
    account_id = env.account("Other", subtype)

    for response in (preview(env, account_id, pdf()), importing(env, account_id, pdf())):
        assert response.status_code == 422, response.text
    assert stored(env) == (0, 0)


def test_demat_account_and_unknown_account(env: ApiEnv) -> None:
    assert data(importing(env, env.account("Demat", "INVESTMENT_DEMAT"), pdf()))["holdings_added"] == 1
    assert error(preview(env, "missing", pdf())) == (404, "NOT_FOUND")


def test_password_protected_file(env: ApiEnv, mf: str) -> None:
    content = pdf(password="s3cret-pass")

    assert error(preview(env, mf, content)) == (422, "PDF_PASSWORD_REQUIRED")
    assert error(preview(env, mf, content, password="nope")) == (422, "PDF_PASSWORD_WRONG")
    assert data(importing(env, mf, content, password="s3cret-pass"))["holdings_added"] == 1


def test_non_pdf_and_oversized_uploads(env: ApiEnv, mf: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert error(preview(env, mf, b"date,amount\n")) == (422, "UNSUPPORTED_FILE_TYPE")
    monkeypatch.setattr("app.api.v1.wealth.MAX_UPLOAD_BYTES", 10)
    assert error(preview(env, mf, pdf())) == (413, "FILE_TOO_LARGE")


def test_nothing_personal_reaches_responses_logs_or_the_database(
    env: ApiEnv, mf: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    content = pdf(password="s3cret-pass")
    responses = [
        preview(env, mf, content, password="s3cret-pass"),
        importing(env, mf, content, password="s3cret-pass"),
        preview(env, mf, pdf(scheme(closing=1))),
        preview(env, mf, pdf(scheme(Row(APR, "Mystery", 5)))),
    ]
    with env.db() as conn:
        dump = "\n".join(conn.iterdump())
    seen = "".join(r.text for r in responses) + caplog.text
    for secret in (*PERSONAL, "s3cret-pass"):
        assert secret not in seen + dump
    assert "91234567" not in seen
