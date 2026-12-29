"""Which saved holding a CAS scheme belongs to, and whether its history is complete afterwards."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from tests.api_helpers import ApiEnv, build_env
from tests.cas_pdfs import buy
from tests.test_cas_import import (
    JUN,
    data,
    error,
    importing,
    manual,
    pdf,
    preview,
    scheme,
    stored,
)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def mf(env: ApiEnv) -> str:
    return env.account("Funds", "INVESTMENT_MF")


def _starts_late(env: ApiEnv, account_id: str, content: bytes) -> bool:
    return data(preview(env, account_id, content))["schemes"][0]["history_starts_after_purchase"]


def _later_statement() -> bytes:
    later = scheme(buy(JUN, 100_000, 90_000), opening=100_000, cost_minor=200_000)
    return pdf(later, start=date(2025, 5, 1))


def test_a_late_start_is_not_reported_when_saved_flows_explain_the_units(env: ApiEnv, mf: str) -> None:
    data(importing(env, mf, pdf(end=date(2025, 4, 30))))

    assert _starts_late(env, mf, _later_statement()) is False


def test_a_late_start_is_reported_when_nothing_explains_the_opening(env: ApiEnv, mf: str) -> None:
    assert _starts_late(env, mf, _later_statement()) is True


@pytest.mark.parametrize(
    ("typed", "printed"),
    [
        ("91234567 / 89", "91234567/89"),
        ("91234567", "91234567 / 89"),
        ("91234567/89", "91234567"),
    ],
)
def test_a_folio_with_or_without_check_digits_is_the_same_holding(
    env: ApiEnv, mf: str, typed: str, printed: str
) -> None:
    manual(env, mf, folio_number=typed)

    data(importing(env, mf, pdf(scheme(folio=printed))))
    assert stored(env) == (1, 1)


def test_other_check_digits_are_another_folio(env: ApiEnv, mf: str) -> None:
    manual(env, mf, folio_number="91234567/12")

    assert data(importing(env, mf, pdf()))["holdings_added"] == 1
    assert stored(env) == (2, 1)


def test_the_exact_folio_wins_over_the_short_one(env: ApiEnv, mf: str) -> None:
    manual(env, mf, folio_number="91234567")
    exact = manual(env, mf, folio_number="91234567/89")

    data(importing(env, mf, pdf()))
    assert env.sql("SELECT holding_id FROM holding_cashflows")[0][0] == exact


def test_two_folios_that_both_fit_one_short_folio_are_refused(env: ApiEnv, mf: str) -> None:
    manual(env, mf, folio_number="91234567")
    content = pdf(scheme(), scheme(folio="91234567 / 12"))

    assert error(importing(env, mf, content)) == (409, "CAS_HOLDING_NEEDS_FOLIO")
    assert stored(env) == (1, 0)


def test_a_short_folio_is_completed_so_other_check_digits_no_longer_match(env: ApiEnv, mf: str) -> None:
    manual(env, mf, folio_number="91234567")
    data(importing(env, mf, pdf()))

    assert env.sql("SELECT folio_number FROM investment_holdings")[0][0] == "91234567/89"
    assert data(importing(env, mf, pdf(scheme(folio="91234567 / 12"))))["holdings_added"] == 1


@pytest.mark.parametrize(("first", "second"), [("91234567 / 89", "91234567"), ("91234567", "91234567 / 89")])
def test_the_same_data_with_or_without_check_digits_adds_no_flow_again(
    env: ApiEnv, mf: str, first: str, second: str
) -> None:
    data(importing(env, mf, pdf(scheme(folio=first))))

    assert data(importing(env, mf, pdf(scheme(folio=second))))["cashflows_added"] == 0
    assert stored(env) == (1, 1)
