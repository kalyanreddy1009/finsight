import ast
from datetime import date, datetime
from decimal import Context, Decimal, Inexact, localcontext
from pathlib import Path

import pytest

from app.finance import xirr_engine
from app.finance.xirr_engine import compute_portfolio_xirr

ROUNDING_HALF_STEP_BPS = Decimal("0.5")  # The engine rounds to whole basis points.


def _npv_at_bps(cashflows: list[tuple[date, int]], rate_bps: Decimal) -> Decimal:
    """NPV in paise at the given annual rate, using the same 365-day year basis as the engine."""
    t0 = min(day for day, _ in cashflows)
    base = 1 + rate_bps / 10_000
    return sum((amount / base ** (Decimal((day - t0).days) / 365) for day, amount in cashflows), Decimal(0))


def test_single_year_gain_returns_about_ten_percent():
    # Arrange
    cashflows = [(date(2024, 1, 1), -100_000_00), (date(2025, 1, 1), 110_000_00)]

    # Act
    result = compute_portfolio_xirr(cashflows)

    # Assert: 2024 is a leap year, so the gain took 366 days and the yearly rate is just under 10%.
    assert result == 997


def test_sip_style_cashflows_have_near_zero_npv_at_returned_rate():
    # Arrange
    cashflows = [
        (date(2022, 1, 5), -5_000_00),
        (date(2022, 4, 5), -5_000_00),
        (date(2022, 7, 5), -5_000_00),
        (date(2022, 10, 5), -5_000_00),
        (date(2023, 1, 5), -5_000_00),
        (date(2023, 4, 5), -5_000_00),
        (date(2023, 7, 5), -5_000_00),
        (date(2023, 10, 5), -5_000_00),
        (date(2024, 1, 5), 75_000_00),
    ]

    # Act
    result = compute_portfolio_xirr(cashflows)

    # Assert
    assert result is not None
    assert result > 0
    # The true root lies within half a rounding step of the returned rate, so NPV changes sign there.
    lower_npv = _npv_at_bps(cashflows, result - ROUNDING_HALF_STEP_BPS)
    upper_npv = _npv_at_bps(cashflows, result + ROUNDING_HALF_STEP_BPS)
    assert lower_npv * upper_npv < 0


def test_loss_case_returns_negative_rate():
    # Arrange
    cashflows = [(date(2024, 1, 1), -100_000_00), (date(2025, 1, 1), 80_000_00)]

    # Act
    result = compute_portfolio_xirr(cashflows)

    # Assert
    assert result == -1995


def test_result_is_whole_basis_points():
    # 365 days apart, so the rate is exactly the gain: 12.34%.
    result = compute_portfolio_xirr([(date(2025, 1, 1), -100_000_00), (date(2026, 1, 1), 112_340_00)])

    assert type(result) is int
    assert result == 1234


@pytest.mark.parametrize(("returned", "expected"), [(22_001, 1000), (22_003, 1002)])
def test_exact_half_basis_point_rounds_to_even(returned: int, expected: int):
    # 10.005% and 10.015% are exact ties; binary floats cannot hold either.
    assert compute_portfolio_xirr([(date(2025, 1, 1), -20_000), (date(2026, 1, 1), returned)]) == expected


def test_largest_ledger_amounts_are_accepted():
    invested = 2**63 - 1
    cashflows = [(date(2025, 1, 1), -invested), (date(2026, 1, 1), invested)]

    assert compute_portfolio_xirr(cashflows) == 0


def test_money_in_and_out_on_one_day_has_no_yearly_rate():
    same_day = date(2025, 1, 1)

    assert compute_portfolio_xirr([(same_day, -100_00), (same_day, 100_00)]) is None
    assert compute_portfolio_xirr([(same_day, -100_00), (same_day, 110_00)]) is None


@pytest.mark.parametrize(
    "amounts",
    [
        [(1, -100), (1, 100), (2, 0)],
        [(1, 0), (2, -100), (2, 100)],
        [(1, -100), (1, 100), (2, -50), (2, 50)],
    ],
)
def test_days_that_net_to_zero_do_not_look_like_a_total_loss(amounts: list[tuple[int, int]]):
    cashflows = [(date(2024 + year, 1, 1), amount) for year, amount in amounts]

    assert compute_portfolio_xirr(cashflows) is None


def test_zero_amounts_and_split_days_do_not_change_the_rate():
    plain = [(date(2025, 1, 1), -100_000), (date(2026, 1, 1), 110_000)]
    noisy = [(date(2020, 1, 1), 0), (date(2025, 1, 1), -60_000), (date(2025, 1, 1), -40_000), plain[1]]

    assert compute_portfolio_xirr(noisy) == compute_portfolio_xirr(plain) == 1000


def test_two_roots_with_equal_signs_at_both_bounds_return_the_lower_one():
    # The rates -80% and -90% both solve this, and Newton-Raphson from 12% reaches neither.
    cashflows = [(date(2025, 1, 1), -10_000), (date(2026, 1, 1), 3_000), (date(2027, 1, 1), -200)]

    assert compute_portfolio_xirr(cashflows) == -9000


def test_several_sign_changes_without_a_root_return_none():
    cashflows = [(date(2025, 1, 1), -10_000), (date(2026, 1, 1), 1_000), (date(2027, 1, 1), -10_000)]

    assert compute_portfolio_xirr(cashflows) is None


def test_result_does_not_depend_on_the_callers_decimal_context():
    cashflows = [(date(2025, 1, 1), -10_000), (date(2026, 1, 1), 11_000)]

    with localcontext(Context(prec=3, Emax=20, traps=[Inexact])):
        assert compute_portfolio_xirr(cashflows) == 1000


def test_near_total_loss_uses_the_bisection_fallback():
    # 99% lost in a year: Newton-Raphson from 12% leaves the rate interval, so bisection finds it.
    assert compute_portfolio_xirr([(date(2025, 1, 1), -100_000_00), (date(2026, 1, 1), 1_000_00)]) == -9900


def test_engine_source_has_no_floats():
    tree = ast.parse(Path(xirr_engine.__file__).read_text(encoding="utf-8"))
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    float_literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, float)
    ]

    assert "float" not in names
    assert float_literals == []


def test_fewer_than_two_cashflows_returns_none():
    assert compute_portfolio_xirr([(date(2024, 1, 1), -100_000_00)]) is None
    assert compute_portfolio_xirr([]) is None


def test_all_same_sign_returns_none():
    # Arrange
    cashflows = [(date(2024, 1, 1), -100_00), (date(2025, 1, 1), -50_00)]

    # Act
    result = compute_portfolio_xirr(cashflows)

    # Assert
    assert result is None


def test_all_zero_amounts_return_none():
    cashflows = [(date(2024, 1, 1), 0), (date(2025, 1, 1), 0)]

    assert compute_portfolio_xirr(cashflows) is None


def test_no_root_in_rate_interval_returns_none():
    # Arrange: a gain of 100x over one day implies a rate far beyond the 10000% upper bound.
    cashflows = [(date(2024, 1, 1), -1_00), (date(2024, 1, 2), 1_000_000_00)]

    # Act
    result = compute_portfolio_xirr(cashflows)

    # Assert
    assert result is None


def test_input_list_is_not_mutated():
    # Arrange
    cashflows = [(date(2025, 1, 1), 110_000_00), (date(2024, 1, 1), -100_000_00)]
    snapshot = list(cashflows)

    # Act
    compute_portfolio_xirr(cashflows)

    # Assert
    assert cashflows == snapshot


def test_float_amount_raises_type_error():
    cashflows = [(date(2024, 1, 1), -100_000.0), (date(2025, 1, 1), 110_000_00)]

    with pytest.raises(TypeError):
        compute_portfolio_xirr(cashflows)


def test_bool_amount_raises_type_error():
    cashflows = [(date(2024, 1, 1), True), (date(2025, 1, 1), 110_000_00)]

    with pytest.raises(TypeError):
        compute_portfolio_xirr(cashflows)


def test_string_date_raises_type_error():
    cashflows = [("2024-01-01", -100_000_00), (date(2025, 1, 1), 110_000_00)]

    with pytest.raises(TypeError):
        compute_portfolio_xirr(cashflows)


def test_datetime_value_raises_type_error():
    cashflows = [(datetime(2024, 1, 1), -100_000_00), (date(2025, 1, 1), 110_000_00)]

    with pytest.raises(TypeError):
        compute_portfolio_xirr(cashflows)
