"""Portfolio totals, allocation and yearly return (XIRR) over holdings and their cash flows."""

from datetime import date

import pytest

from app.finance import chart, holdings, portfolio
from app.finance.holdings import CashflowDraft, HoldingDraft

TODAY = date(2026, 11, 12)
ONE_YEAR_AGO = date(2025, 11, 12)  # 365 days before TODAY
TWO_YEARS_AGO = date(2024, 11, 12)  # 730 days before TODAY
HUNDRED_UNITS = 100_000_000


@pytest.fixture
def mf(conn) -> str:
    return chart.create_account(
        conn, name="Funds", account_class="ASSET", account_subtype="INVESTMENT_MF", is_liquid=False
    )


def unit(conn, account_id, folio, units=HUNDRED_UNITS, nav=11_000_000, cost=100_000, **changes) -> str:
    fields = {
        "account_id": account_id,
        "instrument_name": f"Fund {folio}",
        "asset_class": "EQUITY_MF",
        "folio_number": folio,
        "units_micro": units,
        "nav_micro": nav,
        "cost_basis_minor": cost,
        "valuation_date": TODAY,
    }
    return holdings.create_holding(conn, HoldingDraft(**{**fields, **changes}), TODAY)


def fixed(conn, account_id, value, asset_class="FD", cost=100_000) -> str:
    item = HoldingDraft(
        account_id=account_id,
        instrument_name="Deposit",
        asset_class=asset_class,
        current_value_minor=value,
        cost_basis_minor=cost,
        valuation_date=TODAY,
    )
    return holdings.create_holding(conn, item, TODAY)


def add(conn, holding_id, day, kind, amount, units=0) -> None:
    holdings.add_cashflow(conn, holding_id, CashflowDraft(day, kind, amount, units), TODAY)


def view(conn, holding_id) -> dict:
    return portfolio.holding_view(conn, holding_id)


def returns(conn, holding_id) -> tuple:
    item = view(conn, holding_id)
    return item["xirr_bps"], item["xirr_reason"]


def test_one_year_of_ten_percent(conn, mf):
    holding_id = unit(conn, mf, "A")
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000, HUNDRED_UNITS)
    item = view(conn, holding_id)
    assert (item["xirr_bps"], item["xirr_reason"]) == (1000, None)
    assert (item["value_minor"], item["gain_minor"], item["gain_bps"]) == (110_000, 10_000, 1000)
    assert (item["isin"], item["folio_number"]) == (None, "A")


def test_no_history(conn, mf):
    assert returns(conn, unit(conn, mf, "A")) == (None, "NO_HISTORY")


@pytest.mark.parametrize("bought", [HUNDRED_UNITS - 1, HUNDRED_UNITS + 1])
def test_units_that_do_not_add_up_are_incomplete(conn, mf, bought):
    holding_id = unit(conn, mf, "A")
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000, bought)
    assert returns(conn, holding_id) == (None, "HISTORY_INCOMPLETE")


def test_a_flow_after_the_valuation_date_is_incomplete(conn, mf):
    holding_id = unit(conn, mf, "A", valuation_date=date(2026, 6, 1))
    add(conn, holding_id, date(2026, 7, 1), "BUY", 100_000, HUNDRED_UNITS)
    assert returns(conn, holding_id) == (None, "HISTORY_INCOMPLETE")


@pytest.mark.parametrize(("first", "reason"), [(date(2026, 8, 15), "TOO_RECENT"), (date(2026, 8, 14), None)])
def test_a_return_needs_ninety_days(conn, mf, first, reason):
    holding_id = unit(conn, mf, "A")  # 14 Aug is 90 days before 12 Nov, 15 Aug is 89
    add(conn, holding_id, first, "BUY", 100_000, HUNDRED_UNITS)
    assert returns(conn, holding_id)[1] == reason


def test_a_rate_that_cannot_be_solved(conn, mf):
    holding_id = fixed(conn, mf, 0)
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000)
    add(conn, holding_id, date(2026, 6, 1), "DIVIDEND_PAYOUT", 1)
    # 1 paisa back on 100000 is a rate below the engine's floor of -99.99%.
    assert returns(conn, holding_id) == (None, "NOT_COMPUTABLE")


def test_reinvested_dividends_are_not_new_money(conn, mf):
    holding_id = unit(conn, mf, "A", units=110_000_000, nav=10_000_000)
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000, HUNDRED_UNITS)
    add(conn, holding_id, date(2026, 3, 1), "DIVIDEND_REINVEST", 10_000, 10_000_000)
    assert returns(conn, holding_id) == (1000, None)


def test_paid_dividends_are_money_back(conn, mf):
    holding_id = unit(conn, mf, "A", nav=10_000_000)
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000, HUNDRED_UNITS)
    add(conn, holding_id, TODAY, "DIVIDEND_PAYOUT", 10_000)
    assert returns(conn, holding_id) == (1000, None)


def test_a_deposit_is_covered_by_a_buy(conn, mf):
    holding_id = fixed(conn, mf, 107_000)
    assert returns(conn, holding_id) == (None, "NO_HISTORY")
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000)
    assert returns(conn, holding_id) == (700, None)


def test_an_emptied_deposit_without_its_maturity_is_incomplete(conn, mf):
    holding_id = fixed(conn, mf, 0)
    add(conn, holding_id, ONE_YEAR_AGO, "BUY", 100_000)
    assert returns(conn, holding_id) == (None, "HISTORY_INCOMPLETE")
    add(conn, holding_id, TODAY, "SELL", 107_000)
    assert returns(conn, holding_id) == (700, None)


def test_portfolio_xirr_covers_covered_and_sold_holdings_only(conn, mf):
    """Worked by hand at 10% a year, with t = days / 365.

    A: -100000 at t=0 (12 Nov 2024); worth 121000 at t=2.
    B: -200000 at t=1 (12 Nov 2025); worth 220000 at t=2.
    C (sold): -50000 at t=0; +55000 at t=1.
    D has no history and is left out, whatever it is worth.

    NPV = -100000 - 200000/1.1 + (121000 + 220000)/1.21 - 50000 + 55000/1.1
        = -100000 - 181818.18... + 281818.18... - 50000 + 50000 = 0, so XIRR is 1000 bps.
    Covered value = 121000 + 220000 = 341000.
    """
    a = unit(conn, mf, "A", nav=12_100_000)
    add(conn, a, TWO_YEARS_AGO, "BUY", 100_000, HUNDRED_UNITS)
    b = unit(conn, mf, "B", nav=22_000_000, cost=200_000)
    add(conn, b, ONE_YEAR_AGO, "BUY", 200_000, HUNDRED_UNITS)
    c = unit(conn, mf, "C", units=0, cost=0)
    add(conn, c, TWO_YEARS_AGO, "BUY", 50_000, HUNDRED_UNITS)
    add(conn, c, ONE_YEAR_AGO, "SELL", 55_000, HUNDRED_UNITS)
    unit(conn, mf, "D", nav=999_000_000, cost=1)

    summary = portfolio.portfolio_summary(conn)

    assert (summary["xirr_bps"], summary["xirr_reason"]) == (1000, None)
    assert summary["xirr_covered_value_minor"] == 341_000
    assert summary["total_value_minor"] == 341_000 + 9_990_000
    assert summary["total_cost_minor"] == 300_001
    assert returns(conn, c) == (1000, None)


@pytest.mark.parametrize(("day", "reason"), [(None, "NO_HISTORY"), (date(2026, 10, 1), "TOO_RECENT")])
def test_portfolio_reasons_without_a_return(conn, mf, day, reason):
    holding_id = unit(conn, mf, "A")
    if day:
        add(conn, holding_id, day, "BUY", 100_000, HUNDRED_UNITS)
    summary = portfolio.portfolio_summary(conn)
    assert (summary["xirr_bps"], summary["xirr_reason"], summary["xirr_covered_value_minor"]) == (
        None,
        reason,
        0,
    )


def test_portfolio_is_incomplete_when_nothing_is_covered(conn, mf):
    add(conn, unit(conn, mf, "A"), ONE_YEAR_AGO, "BUY", 100_000, 1)
    assert portfolio.portfolio_summary(conn)["xirr_reason"] == "HISTORY_INCOMPLETE"


def test_empty_portfolio(conn):
    assert portfolio.portfolio_summary(conn) == {
        "total_value_minor": 0,
        "total_cost_minor": 0,
        "gain_minor": 0,
        "gain_bps": None,
        "xirr_bps": None,
        "xirr_reason": "NO_HISTORY",
        "xirr_covered_value_minor": 0,
        "as_of": None,
        "allocation": [],
        "accounts": [],
        "holdings": [],
    }


def test_allocation_shares_add_up_to_ten_thousand(conn, mf):
    fixed(conn, mf, 100, "FD")
    fixed(conn, mf, 100, "EPF_PPF")
    unit(conn, mf, "A", units=1_000_000, nav=1_000_000)
    shares = portfolio.portfolio_summary(conn)["allocation"]
    assert [item["share_bps"] for item in shares] == [3334, 3333, 3333]
    assert sum(item["value_minor"] for item in shares) == 300


def test_allocation_gives_spare_points_to_the_largest_remainders(conn, mf):
    fixed(conn, mf, 1, "FD")
    fixed(conn, mf, 5, "EPF_PPF")  # exact shares 1666.67 and 8333.33
    shares = portfolio.portfolio_summary(conn)["allocation"]
    assert [(item["asset_class"], item["share_bps"]) for item in shares] == [
        ("EPF_PPF", 8333),
        ("FD", 1667),
    ]


def test_accounts_as_of_and_negative_gain(conn, mf):
    unit(conn, mf, "A", nav=9_000_000, valuation_date=date(2026, 3, 1))
    unit(conn, mf, "B", units=0, cost=0, valuation_date=date(2020, 1, 1))
    summary = portfolio.portfolio_summary(conn)
    assert (summary["gain_minor"], summary["gain_bps"], summary["as_of"]) == (-10_000, -1000, "2026-03-01")
    assert summary["accounts"] == [
        {"account_id": mf, "name": "Funds", "holdings_value_minor": 90_000, "ledger_balance_minor": 0}
    ]


def test_money_left_in_a_closed_account_is_not_counted(conn, mf):
    unit(conn, mf, "A")
    conn.execute("UPDATE accounts SET is_active = 0 WHERE id = ?", (mf,))
    summary = portfolio.portfolio_summary(conn)
    assert (summary["total_value_minor"], summary["holdings"], summary["accounts"]) == (0, [], [])


def test_queries_do_not_grow_with_the_number_of_holdings(conn, mf):
    def queries_run() -> int:
        seen: list[str] = []
        conn.set_trace_callback(seen.append)
        portfolio.portfolio_summary(conn)
        conn.set_trace_callback(None)
        return len(seen)

    add(conn, unit(conn, mf, "A"), ONE_YEAR_AGO, "BUY", 100_000, HUNDRED_UNITS)
    few = queries_run()
    for folio in ("B", "C", "D"):
        add(conn, unit(conn, mf, folio), ONE_YEAR_AGO, "BUY", 100_000, HUNDRED_UNITS)
    assert queries_run() == few
