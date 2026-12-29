"""The holdings write path: validation, units and rounding, cash flows and replays."""

import shutil
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect
from app.finance import chart, holdings
from app.finance.holdings import CashflowDraft, HoldingDraft, WealthError
from app.finance.ledger_service import IdempotencyConflictError

TODAY = date(2026, 11, 12)
ISIN = "INE002A01018"


def account(conn, subtype="INVESTMENT_MF", account_class="ASSET") -> str:
    return chart.create_account(
        conn, name=subtype, account_class=account_class, account_subtype=subtype, is_liquid=False
    )


def draft(account_id: str, **changes) -> HoldingDraft:
    fields = {
        "account_id": account_id,
        "instrument_name": "Index Fund",
        "asset_class": "EQUITY_MF",
        "isin": ISIN,
        "units_micro": 1_000_000,
        "nav_micro": 10_000_000,
        "cost_basis_minor": 900,
        "valuation_date": TODAY,
    }
    return HoldingDraft(**{**fields, **changes})


def deposit(account_id: str, **changes) -> HoldingDraft:
    fields = {
        "account_id": account_id,
        "instrument_name": "Bank FD",
        "asset_class": "FD",
        "current_value_minor": 105_000,
        "cost_basis_minor": 100_000,
        "valuation_date": TODAY,
    }
    return HoldingDraft(**{**fields, **changes})


def row(conn, holding_id):
    return conn.execute("SELECT * FROM investment_holdings WHERE id = ?", (holding_id,)).fetchone()


def create(conn, item: HoldingDraft) -> str:
    return holdings.create_holding(conn, item, TODAY)


def code_of(call) -> str:
    with pytest.raises(WealthError) as caught:
        call()
    return caught.value.code


@pytest.mark.parametrize(
    ("units", "nav", "value"),
    [
        (1_000_000, 1_005_000, 101),  # 1 unit at 1.005 is 100.5 paise: half rounds up
        (1_000_000, 1_004_999, 100),
        (1_500_000, 3_333_333, 500),  # 499.99995 paise
        (0, 10_000_000, 0),
    ],
)
def test_value_is_units_times_nav_rounded_half_up(conn, units, nav, value):
    holding_id = create(conn, draft(account(conn), units_micro=units, nav_micro=nav))
    assert row(conn, holding_id)["current_value_minor"] == value


def test_nav_in_paise_is_kept_rounded_half_up(conn):
    holding_id = create(conn, draft(account(conn), nav_micro=1_005_000))
    stored = row(conn, holding_id)
    assert (stored["current_nav_micro"], stored["current_nav_minor"], stored["version"]) == (
        1_005_000,
        101,
        1,
    )


@pytest.mark.parametrize("isin", ["INE002A01018", "US0378331005", "AU0000XVGZA3"])
def test_valid_isin_is_accepted(conn, isin):
    assert holdings.isin_is_valid(isin)


@pytest.mark.parametrize("isin", ["INE002A01019", "ine002a01018", "INE002A0101", "", "1NE002A01018"])
def test_invalid_isin_is_refused(conn, isin):
    account_id = account(conn)
    assert code_of(lambda: create(conn, draft(account_id, isin=isin))) == "INVALID_ISIN"


@pytest.mark.parametrize("asset_class", ["FD", "EPF_PPF"])
def test_deposits_store_an_internal_isin_and_a_given_value(conn, asset_class):
    account_id = account(conn, "FIXED_DEPOSIT")
    first = create(conn, deposit(account_id, asset_class=asset_class))
    second = create(conn, deposit(account_id, asset_class=asset_class))
    stored = row(conn, first)
    assert stored["isin"].startswith("MANUAL:") and stored["isin"] != row(conn, second)["isin"]
    assert (stored["current_value_minor"], stored["units_micro"], stored["current_nav_micro"]) == (
        105_000,
        0,
        None,
    )


@pytest.mark.parametrize("changes", [{"isin": ISIN}, {"units_micro": 1}, {"nav_micro": 1}])
def test_deposit_refuses_unit_fields(conn, changes):
    account_id = account(conn, "FIXED_DEPOSIT")
    assert code_of(lambda: create(conn, deposit(account_id, **changes))) == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    "changes",
    [
        {"units_micro": None},
        {"nav_micro": None},
        {"current_value_minor": 5},
        {"units_micro": -1},
        {"cost_basis_minor": -1},
        {"instrument_name": "  "},
        {"valuation_date": date(2026, 11, 13)},
        {"asset_class": "CRYPTO"},
        {"units_micro": 10**18},
        {"units_micro": 10**17, "nav_micro": 10**15},  # the value would not fit
        {"cost_basis_minor": 2**63},
    ],
)
def test_bad_unit_holding_is_refused(conn, changes):
    account_id = account(conn)
    assert code_of(lambda: create(conn, draft(account_id, **changes))) == "VALIDATION_ERROR"


@pytest.mark.parametrize("subtype", ["INVESTMENT_DEMAT", "INVESTMENT_MF", "FIXED_DEPOSIT", "PF_EPF_PPF"])
def test_investment_accounts_take_holdings(conn, subtype):
    assert create(conn, draft(account(conn, subtype)))


@pytest.mark.parametrize(
    ("subtype", "account_class"), [("BANK_SAVINGS", "ASSET"), ("LOAN_HOME", "LIABILITY")]
)
def test_other_accounts_and_liabilities_are_refused(conn, subtype, account_class):
    account_id = account(conn, subtype, account_class)
    assert code_of(lambda: create(conn, draft(account_id))) == "NOT_AN_INVESTMENT_ACCOUNT"


def test_unknown_and_closed_accounts_are_refused(conn):
    assert code_of(lambda: create(conn, draft("nope"))) == "NOT_FOUND"
    account_id = account(conn)
    conn.execute("UPDATE accounts SET is_active = 0 WHERE id = ?", (account_id,))
    assert code_of(lambda: create(conn, draft(account_id))) == "ACCOUNT_CLOSED"


def test_same_isin_and_folio_is_refused_but_another_folio_is_not(conn):
    account_id = account(conn)
    create(conn, draft(account_id, folio_number="A1"))
    assert code_of(lambda: create(conn, draft(account_id, folio_number="A1"))) == "DUPLICATE_HOLDING"
    assert create(conn, draft(account_id, folio_number="A2"))


def test_update_recomputes_the_value_and_bumps_the_version(conn):
    holding_id = create(conn, draft(account(conn), valuation_date=date(2026, 1, 1)))
    holdings.update_holding(conn, holding_id, 1, {"nav_micro": 20_000_000}, TODAY)
    stored = row(conn, holding_id)
    assert (stored["current_value_minor"], stored["version"]) == (2000, 2)
    assert (stored["valuation_date"], stored["valuation_source"]) == ("2026-11-12", "MANUAL")


def test_renaming_keeps_the_valuation_date_and_source(conn):
    item = draft(account(conn), valuation_date=date(2026, 1, 1), valuation_source="CAS_PDF")
    holding_id = create(conn, item)
    holdings.update_holding(conn, holding_id, 1, {"instrument_name": "Renamed"}, TODAY)
    stored = row(conn, holding_id)
    assert (stored["valuation_date"], stored["valuation_source"]) == ("2026-01-01", "CAS_PDF")


def test_stale_version_changes_nothing(conn):
    holding_id = create(conn, draft(account(conn)))
    assert code_of(lambda: holdings.update_holding(conn, holding_id, 2, {"cost_basis_minor": 1}, TODAY)) == (
        "VERSION_CONFLICT"
    )
    assert code_of(lambda: holdings.delete_holding(conn, holding_id, 2)) == "VERSION_CONFLICT"
    assert row(conn, holding_id)["cost_basis_minor"] == 900


def flow(**changes) -> CashflowDraft:
    fields = {"flow_date": date(2026, 1, 5), "kind": "BUY", "amount_minor": 900, "units_micro": 1_000_000}
    return CashflowDraft(**{**fields, **changes})


def count_flows(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM holding_cashflows").fetchone()[0]


def test_flows_bump_the_version_and_go_with_their_holding(conn):
    holding_id = create(conn, draft(account(conn)))
    first = holdings.add_cashflow(conn, holding_id, flow(), TODAY)
    holdings.add_cashflow(conn, holding_id, flow(kind="DIVIDEND_PAYOUT", units_micro=0), TODAY)
    assert row(conn, holding_id)["version"] == 3
    assert holdings.delete_cashflow(conn, holding_id, first, 3) == 4
    holdings.delete_holding(conn, holding_id, 4)
    assert count_flows(conn) == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"flow_date": date(2026, 11, 13)},
        {"amount_minor": 0},
        {"amount_minor": 2**63},
        {"units_micro": 0},
        {"units_micro": -1},
        {"kind": "DIVIDEND_PAYOUT"},  # a payout has no units
        {"kind": "BONUS"},
        {"source": "CAS_PDF"},  # imported rows need a fingerprint
        {"source": "EMAIL"},
    ],
)
def test_bad_cashflow_is_refused(conn, changes):
    holding_id = create(conn, draft(account(conn)))
    assert (
        code_of(lambda: holdings.add_cashflow(conn, holding_id, flow(**changes), TODAY)) == "VALIDATION_ERROR"
    )
    assert count_flows(conn) == 0


def test_deposit_flows_carry_no_units(conn):
    holding_id = create(conn, deposit(account(conn, "FIXED_DEPOSIT")))
    assert holdings.add_cashflow(conn, holding_id, flow(units_micro=0), TODAY)
    assert code_of(lambda: holdings.add_cashflow(conn, holding_id, flow(), TODAY)) == "VALIDATION_ERROR"


def test_imported_fingerprint_is_unique_per_holding(conn):
    account_id = account(conn)
    one = create(conn, draft(account_id, folio_number="1"))
    two = create(conn, draft(account_id, folio_number="2"))
    imported = flow(source="CAS_PDF", fingerprint="f1")
    holdings.add_cashflow(conn, one, imported, TODAY)
    holdings.add_cashflow(conn, two, imported, TODAY)
    assert code_of(lambda: holdings.add_cashflow(conn, one, imported, TODAY)) == "DUPLICATE_CASHFLOW"


def test_missing_holding_and_flow_are_not_found(conn):
    holding_id = create(conn, draft(account(conn)))
    assert code_of(lambda: holdings.add_cashflow(conn, "nope", flow(), TODAY)) == "NOT_FOUND"
    assert code_of(lambda: holdings.delete_cashflow(conn, holding_id, "nope", 1)) == "NOT_FOUND"
    assert code_of(lambda: holdings.list_cashflows(conn, "nope")) == "NOT_FOUND"


def test_run_once_replays_and_refuses_a_changed_request(conn):
    calls = []

    def action():
        calls.append(1)
        return {"id": "x"}

    assert holdings.run_once(conn, "k", "h1", action) == {"id": "x"}
    assert holdings.run_once(conn, "k", "h1", action) == {"id": "x"}
    assert len(calls) == 1
    with pytest.raises(IdempotencyConflictError):
        holdings.run_once(conn, "k", "h2", action)


def test_database_refuses_a_non_integer_amount(conn):
    holding_id = create(conn, draft(account(conn)))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO holding_cashflows "
            "(id, holding_id, flow_date, kind, amount_minor, units_micro, source) "
            "VALUES ('c', ?, '2026-01-01', 'BUY', 1.5, 1, 'MANUAL')",
            (holding_id,),
        )


def test_migration_gives_an_older_holding_a_micro_nav_and_version(tmp_path: Path):
    older = tmp_path / "migrations"
    older.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name < "0020":
            shutil.copy(path, older / path.name)
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, older)
    account_id = account(conn)
    conn.execute(
        "INSERT INTO investment_holdings (id, account_id, isin, instrument_name, asset_class, units_micro, "
        "cost_basis_minor, current_nav_minor, current_value_minor, valuation_date) "
        "VALUES ('h', ?, ?, 'Old', 'STOCK', 1000000, 1, 1234, 1234, '2026-01-01')",
        (account_id, ISIN),
    )
    assert apply_migrations(conn, MIGRATIONS_DIR) == ["0020_investments"]
    stored = row(conn, "h")
    assert (stored["current_nav_micro"], stored["version"]) == (12_340_000, 1)
    conn.close()


def test_asset_class_can_change_between_classes_with_units(conn):
    holding_id = create(conn, draft(account(conn, "INVESTMENT_MF")))
    holdings.update_holding(conn, holding_id, 1, {"asset_class": "DEBT_MF"}, TODAY)

    row = holdings.get_holding_row(conn, holding_id)
    assert (row["asset_class"], row["valuation_source"]) == ("DEBT_MF", "MANUAL")


@pytest.mark.parametrize(("start", "target"), [("EQUITY_MF", "FD"), ("FD", "EQUITY_MF"), ("FD", "EPF_PPF")])
def test_asset_class_cannot_change_to_or_from_a_deposit(conn, start, target):
    account_id = account(conn, "INVESTMENT_MF")
    item = draft(account_id) if start == "EQUITY_MF" else deposit(account_id, asset_class=start)
    holding_id = create(conn, item)
    changes = {"asset_class": target, "units_micro": 1, "nav_micro": 1, "isin": None}
    with pytest.raises(WealthError):
        holdings.update_holding(conn, holding_id, 1, changes, TODAY)
    with pytest.raises(WealthError):
        holdings.update_holding(conn, holding_id, 1, {"asset_class": target}, TODAY)
