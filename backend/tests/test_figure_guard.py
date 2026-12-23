"""The checks on an answer's figures: support, comparisons, trimming and running time."""

import json
import time

import pytest

from app.ai.figure_guard import (
    collect_evidence,
    correction_request,
    false_comparisons,
    unsupported_figures,
    without_unsupported,
)

SPEND = json.dumps({"items": [{"name": "Food", "spent_minor": 1_815_765}, {"spent_minor": 1_206_756}]})
NET_WORTH = json.dumps({"net_worth_minor": 72_629_820, "month": "2025-10", "count": 3})
SECONDS_ALLOWED = 2.0


def flagged(
    answer: str, question: str = "How much?", *results: str, earlier: tuple[str, ...] = ()
) -> list[str]:
    evidence = collect_evidence(question, earlier, results)
    return [figure.text.strip() for figure in unsupported_figures(answer, evidence)]


@pytest.mark.parametrize(
    "answer",
    [
        "Food was ₹18,157.65, up from Rs 12,067.56.",
        "That is ₹6,090.09 more.",
        "Food was Rs.18,157.65 and INR12,067.56.",
        "Nothing was spent: ₹0.",
        "About 18 thousand rupees on food.",
        "3 bills are due by 2025-10-30, up 18% since October 2025.",
    ],
)
def test_supported_figures_pass(answer: str) -> None:
    assert flagged(answer, "Food?", SPEND) == []


@pytest.mark.parametrize(
    "answer",
    [
        "₹1,687.34",
        "Rs.99,999",
        "Rs99,999",
        "INR99,999",
        "₹-99,999",
        "99,999 रुपये",
        "nine lakh",
        "₹6,090.90",
        "₹9 करोड़",
    ],
)
def test_unsupported_figures_are_reported_however_they_are_written(answer: str) -> None:
    assert len(flagged(f"It was {answer} in all.", "Food?", SPEND)) == 1


@pytest.mark.parametrize(
    "answer", ["₹7.26 lakh", "₹7.26L", "₹7.26 लाख", "₹7,26,298", "about ₹7,26,000", "-₹7,26,298.20"]
)
def test_rounded_figures_match_at_the_precision_written(answer: str) -> None:
    assert flagged(f"Net worth is {answer}.", "Net worth?", NET_WORTH) == []


def test_a_figure_outside_its_precision_is_reported() -> None:
    assert flagged("It is ₹7.4 lakh.", "Net worth?", NET_WORTH) == ["₹7.4 lakh"]


@pytest.mark.parametrize(
    ("question", "limit"),
    [
        ("Is it above one and a half lakh?", "₹1,50,000"),
        ("Did it stay under ten thousand rupees?", "₹10,000"),
        ("Is it above 0.2 lakh?", "₹20,000"),
        ("Is it above Rs.50,000?", "₹50,000"),
        ("Did it cross 25000?", "₹25,000"),
    ],
)
def test_a_limit_stated_in_the_question_is_supported(question: str, limit: str) -> None:
    assert flagged(f"No, it is below {limit}.", question) == []


@pytest.mark.parametrize("question", ["Food in 2025?", "Food in 2025-04?"])
def test_a_year_in_the_question_is_not_an_amount(question: str) -> None:
    assert flagged("It was ₹2,025.", question) == ["₹2,025"]


def test_only_money_from_earlier_messages_counts() -> None:
    earlier = ("Food was ₹500.00 across 640 purchases.",)
    assert flagged("It was ₹500.00.", earlier=earlier) == []
    assert flagged("It was ₹640.00.", earlier=earlier) == ["₹640.00"]


@pytest.mark.parametrize(
    ("answer", "truth"),
    [
        ("It is ₹7,26,298.20, which is well below ₹1,00,000.", "₹7,26,298.20 is above ₹1,00,000"),
        ("It holds ₹1,51,565.87, which is more than two lakh.", "₹1,51,565.87 is below two lakh"),
        ("It is ₹7.26 lakh, which is below ₹5 lakh.", "₹7.26 lakh is above ₹5 lakh"),
    ],
)
def test_an_untrue_comparison_is_reported_with_the_truth(answer: str, truth: str) -> None:
    assert false_comparisons(answer) == [truth]


@pytest.mark.parametrize(
    "answer",
    [
        "It is ₹2,03,333.35, which is well above one lakh.",
        "It is ₹7.26 lakh, which is above ₹5 lakh.",
        "It is ₹1,20,000, which is below ₹1.5 lakh.",
        "It is ₹1.5 crore, which is above ₹50,000.",
        "It is ₹3,000, which is more than ₹5,000 below your budget.",
        "It is -₹5,000, which is below ₹1,000.",
        "You spent ₹1,17,309.19, which is more than double your limit.",
        "It is ₹15,000.00, which is not above ₹20,000.",
        "It is ₹1,00,000, which is above ₹1,00,000.",
    ],
)
def test_true_or_indirect_comparisons_are_left_alone(answer: str) -> None:
    assert false_comparisons(answer) == []


def test_only_the_line_with_the_wrong_total_is_removed() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    answer = "Food: ₹18,157.65\nLast month: ₹12,067.56\n\nTotal: ₹99,999.00"
    assert without_unsupported(answer, evidence) == "Food: ₹18,157.65\nLast month: ₹12,067.56"


@pytest.mark.parametrize(
    "answer", ["Food was ₹99,999.00.", "Yes, it was ₹18,157.65. That is ₹99,999.00 more."]
)
def test_an_answer_that_depends_on_the_wrong_figure_is_not_trimmed(answer: str) -> None:
    assert without_unsupported(answer, collect_evidence("Food?", (), [SPEND])) is None


def test_the_correction_names_the_problem_and_a_sound_answer_needs_none() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    assert correction_request("Food was ₹18,157.65.", evidence) is None
    assert "₹99,999 is not in the tool results" in str(correction_request("Food was ₹99,999.", evidence))


@pytest.mark.parametrize("filler", [" ", "₹ ", "1", "1,", "1,00,", "a ", "\n", "₹1 lakh ", "one and a "])
def test_long_hostile_text_is_checked_quickly(filler: str) -> None:
    text = (filler * 65_536)[:65_536]
    evidence = collect_evidence("Food?", (), [SPEND])
    started = time.perf_counter()
    correction_request(text, evidence)
    without_unsupported(text, evidence)
    assert time.perf_counter() - started < SECONDS_ALLOWED
