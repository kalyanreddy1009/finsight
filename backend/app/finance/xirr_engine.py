"""Portfolio XIRR engine: Newton-Raphson with a bisection fallback over dated cashflows.

Amounts stay whole paise and the rate is a Decimal, so no float touches money. Only the rate itself is
approximate: it needs fractional powers, which have no exact value.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)
from itertools import pairwise

# Enough digits for 64-bit amounts discounted over decades near the lower rate bound.
_PRECISION = 50
_DAYS_PER_YEAR = 365
_BASIS_POINTS = 10_000
_ONE = Decimal(1)
_ZERO = Decimal(0)
_INITIAL_RATE = Decimal("0.12")  # Initial guess: 12% p.a.
_RATE_LOWER_BOUND = Decimal("-0.9999")
_RATE_UPPER_BOUND = Decimal(100)
_NEWTON_TOLERANCE = Decimal("1e-10")
_BISECTION_TOLERANCE = Decimal("1e-12")
_BISECTION_MAX_ITERATIONS = 500
_SCAN_POINTS = 64
# The solver's own error is far below this step. Rounding to it first makes an exact half basis point count
# as a tie; so does a rate within half a step of one.
_RATE_STEP = Decimal("1e-10")
_ARITHMETIC_ERRORS = (Overflow, DivisionByZero, InvalidOperation)

# (signed amount in paise, years since the first cashflow)
Flow = tuple[int, Decimal]


def _npv_and_derivative(rate: Decimal, flows: Sequence[Flow]) -> tuple[Decimal, Decimal]:
    base = _ONE + rate
    log_base = base.ln()  # Once per rate: base**-years is exp(-years * ln(base)).
    value = _ZERO
    derivative = _ZERO
    for amount, years in flows:
        discounted = amount * (-years * log_base).exp()
        value += discounted
        derivative -= years * discounted / base
    return value, derivative


def _newton_raphson(flows: Sequence[Flow], max_iterations: int) -> Decimal | None:
    rate = _INITIAL_RATE
    for _ in range(max_iterations):
        try:
            value, derivative = _npv_and_derivative(rate, flows)
            step = value / derivative
        except _ARITHMETIC_ERRORS:
            return None
        rate -= step
        if not (_RATE_LOWER_BOUND < rate < _RATE_UPPER_BOUND):
            return None
        if abs(step) < _NEWTON_TOLERANCE:
            return rate
    return None


def _bisection(flows: Sequence[Flow], lower: Decimal, upper: Decimal) -> Decimal | None:
    lower_value, _ = _npv_and_derivative(lower, flows)
    upper_value, _ = _npv_and_derivative(upper, flows)
    if lower_value == 0:
        return lower
    if upper_value == 0:
        return upper
    if (lower_value > 0) == (upper_value > 0):
        return None
    for _ in range(_BISECTION_MAX_ITERATIONS):
        middle = (lower + upper) / 2
        middle_value, _ = _npv_and_derivative(middle, flows)
        if middle_value == 0 or (upper - lower) / 2 < _BISECTION_TOLERANCE:
            return middle
        if (middle_value > 0) == (lower_value > 0):
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2


def _scan(flows: Sequence[Flow]) -> Decimal | None:
    """The lowest root found between neighbouring rates of a grid spaced evenly in ln(1 + rate).

    Flows that change sign more than once can have several roots, so the two bounds can agree in sign
    around a pair of them. Roots closer together than a grid step can be missed.
    """
    low, high = (_ONE + _RATE_LOWER_BOUND).ln(), (_ONE + _RATE_UPPER_BOUND).ln()
    step = (high - low) / _SCAN_POINTS
    inner = [(low + step * point).exp() - _ONE for point in range(1, _SCAN_POINTS)]
    for lower, upper in pairwise([_RATE_LOWER_BOUND, *inner, _RATE_UPPER_BOUND]):
        rate = _bisection(flows, lower, upper)
        if rate is not None:
            return rate
    return None


def _solve(flows: Sequence[Flow], max_iterations: int) -> Decimal | None:
    rate = _newton_raphson(flows, max_iterations)
    if rate is None:
        rate = _bisection(flows, _RATE_LOWER_BOUND, _RATE_UPPER_BOUND)
    sign_changes = sum((before > 0) != (after > 0) for (before, _), (after, _) in pairwise(flows))
    # One sign change means at most one root, so the bounds have already settled it.
    if rate is None and sign_changes > 1:
        rate = _scan(flows)
    return rate


def _net_by_day(cashflows: list[tuple[date, int]]) -> list[tuple[date, int]]:
    """One total per day in date order, without the days that come to zero: they fit every rate."""
    totals: dict[date, int] = {}
    for day, amount in cashflows:
        totals[day] = totals.get(day, 0) + amount
    return sorted((day, amount) for day, amount in totals.items() if amount != 0)


def _validate_cashflows(cashflows: list[tuple[date, int]]) -> None:
    for day, amount in cashflows:
        if isinstance(day, datetime) or not isinstance(day, date):
            raise TypeError("cashflow dates must be datetime.date")
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise TypeError("cashflow amounts must be int minor units")


def _to_basis_points(rate: Decimal) -> int:
    settled = rate.quantize(_RATE_STEP, rounding=ROUND_HALF_EVEN)
    return int((settled * _BASIS_POINTS).to_integral_value(rounding=ROUND_HALF_EVEN))


def compute_portfolio_xirr(cashflows: list[tuple[date, int]], max_iterations: int = 100) -> int | None:
    """
    Computes the annualized Internal Rate of Return (XIRR) in whole basis points (1234 is 12.34%)
    over dated cashflows [(date, signed_amount_minor)]: investments are negative and the
    current portfolio valuation is positive.

    Cashflows on the same day are added up first. Returns None when the daily totals do not contain
    both a positive and a negative value (fewer than 2 cashflows, or no time passed between them),
    or when no root is found between -99.99% and 10000%. Cashflows that change direction more than
    once can have several valid rates; the one Newton-Raphson reaches from 12% is returned, else
    the lowest one found.
    The input list is not modified.
    """
    _validate_cashflows(cashflows)
    daily = _net_by_day(cashflows)
    if not (any(amount > 0 for _, amount in daily) and any(amount < 0 for _, amount in daily)):
        return None
    first_day = daily[0][0]

    # A fresh context, so the caller's decimal settings cannot change the result.
    with localcontext(Context(prec=_PRECISION, rounding=ROUND_HALF_EVEN)):
        flows = [(amount, Decimal((day - first_day).days) / _DAYS_PER_YEAR) for day, amount in daily]
        rate = _solve(flows, max_iterations)
        return None if rate is None else _to_basis_points(rate)
