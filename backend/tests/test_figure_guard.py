"""The guard that finds figures the user's data does not support."""

import json

import pytest

from app.ai.figure_guard import false_comparisons, unsupported_figures

SPEND = json.dumps({"items": [{"name": "Food", "spent_minor": 1_815_765}, {"spent_minor": 1_206_756}]})
NET_WORTH = json.dumps({"net_worth_minor": 72_629_820, "month": "2025-10", "count": 3})


def test_figures_from_the_tool_results_are_supported() -> None:
    assert unsupported_figures("Food was ₹18,157.65, up from Rs 12,067.56.", "Food?", [SPEND]) == []


def test_an_invented_figure_is_reported_as_written() -> None:
    assert unsupported_figures("Insurance was ₹1,687.34.", "Insurance last month?", [SPEND]) == ["₹1,687.34"]


def test_an_exact_difference_is_supported_and_a_miscalculated_one_is_not() -> None:
    assert unsupported_figures("That is ₹6,090.09 more.", "Compare", [SPEND]) == []
    assert unsupported_figures("That is ₹6,090.90 more.", "Compare", [SPEND]) == ["₹6,090.90"]


@pytest.mark.parametrize(
    ("question", "limit"),
    [
        ("Is it above one and a half lakh?", "₹1,50,000"),
        ("Did it stay under ten thousand rupees?", "₹10,000"),
        ("Is it above 0.2 lakh?", "₹20,000"),
        ("Did it cross 25000?", "₹25,000"),
    ],
)
def test_a_limit_stated_in_the_question_is_supported(question: str, limit: str) -> None:
    assert unsupported_figures(f"No, it is below {limit}.", question, []) == []


def test_rounded_figures_match_at_the_precision_written() -> None:
    assert unsupported_figures("About ₹7.26 lakh, or ₹7,26,298.", "Net worth?", [NET_WORTH]) == []
    assert unsupported_figures("About ₹7.4 lakh.", "Net worth?", [NET_WORTH]) == ["₹7.4 lakh"]


def test_negative_balances_are_compared_without_their_sign() -> None:
    owed = json.dumps({"balance_minor": -4_300_510})
    assert unsupported_figures("The card is at -₹43,005.10.", "Balances?", [owed]) == []


def test_dates_counts_and_percentages_are_not_figures() -> None:
    answer = "3 bills are due by 2025-10-30, up 18% since October 2025."
    assert unsupported_figures(answer, "Bills?", [NET_WORTH]) == []


@pytest.mark.parametrize(
    "answer",
    [
        "Your net worth is ₹7,26,298.20, which is well below ₹1,00,000.",
        "HDFC Savings holds ₹1,51,565.87, which is more than two lakh.",
    ],
)
def test_a_comparison_the_amounts_contradict_is_reported(answer: str) -> None:
    assert len(false_comparisons(answer)) == 1


@pytest.mark.parametrize(
    "answer",
    [
        "Your net worth is ₹2,03,333.35, which is well above one lakh.",
        "Spending was ₹16,070.35, which is significantly less than ₹1,50,000.",
        "You spent ₹1,17,309.19, which is more than double your limit.",
        "It is ₹15,000.00, which is not above ₹10,000 by much.",
        "₹1,00,000, which is above ₹1,00,000.",
    ],
)
def test_other_comparisons_are_left_alone(answer: str) -> None:
    assert false_comparisons(answer) == []
