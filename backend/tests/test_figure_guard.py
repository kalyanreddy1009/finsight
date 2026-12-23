"""The checks on an answer's figures: support, comparisons, trimming and running time."""

import json
import time
from typing import Any

import pytest

from app.ai.figure_guard import (
    collect_evidence,
    correction_request,
    false_comparisons,
    unsupported_figures,
    with_exact_differences,
    without_cut_off_line,
    without_wrong_comparison,
    without_wrong_total,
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
        "That is about ₹6,090.09 more.",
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


def test_only_a_wrong_last_total_line_is_removed() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    answer = "Food: ₹18,157.65\nLast month: ₹12,067.56\n\n**Total:** ₹99,999.00"
    assert without_wrong_total(answer, evidence) == "Food: ₹18,157.65\nLast month: ₹12,067.56"


@pytest.mark.parametrize(
    "answer",
    [
        "Food was ₹99,999.00.",
        "Total: ₹99,999.00",
        "You spent ₹99,999.00 on food this month.\nLast month it was ₹12,067.56.",
        "1. Food: ₹18,157.65\n2. Rent: ₹99,999.00\n3. Travel: ₹12,067.56",
        "Food: ₹18,157.65\nRent: ₹99,999.00",
        "Food was ₹18,157.65. You also spent ₹99,999 at Dr. Rao.",
        "Your total is ₹99,999.00.\nThat includes food at ₹18,157.65.",
        "Food: ₹88,888.00\nTotal: ₹99,999.00",
        "Food: ₹18,157.65\nTotal: ₹99,999.00, up from ₹12,067.56",
    ],
)
def test_nothing_else_is_ever_removed(answer: str) -> None:
    assert without_wrong_total(answer, collect_evidence("Food?", (), [SPEND])) is None


@pytest.mark.parametrize("question", ["What is the total?", "kul kitna hua?"])
def test_a_wrong_total_is_not_hidden_when_the_question_asked_for_it(question: str) -> None:
    evidence = collect_evidence(question, (), [SPEND])
    assert without_wrong_total("Food: ₹18,157.65\nTotal: ₹99,999.00", evidence) is None


@pytest.mark.parametrize(
    ("answer", "real_minor", "is_known"),
    [
        ("about 80 thousand rupees", 8_058_924, True),
        ("approx. ₹7,26,000", 72_629_820, True),
        ("takreeban ₹7,26,000", 72_629_820, True),
        ("over 1 lakh rupees", 10_539_260, True),
        ("nearly ₹20,000", 1_980_000, True),
        ("roughly one lakh rupees", 10_974_455, True),
        ("roughly one lakh rupees", 11_974_455, False),
        ("about ₹1,00,000", 500_000, False),
        ("about ₹10,000", 500_000, False),
        ("over ₹8 lakh", 72_629_820, False),
        ("nearly ₹20,000", 2_050_000, False),
        ("₹1 lakh", 14_000_000, False),
        ("The turnover ₹10,00,000", 95_100_000, False),
    ],
)
def test_rough_amounts_must_be_close_and_in_the_right_direction(
    answer: str, real_minor: int, is_known: bool
) -> None:
    assert (flagged(answer, "How much?", json.dumps({"spent_minor": real_minor})) == []) is is_known


@pytest.mark.parametrize(
    "answer",
    [
        "99,999 INR",
        "99,999 rs",
        "99,999 Rs.",
        "₹\u00a099,999",
        "₹\u202f99,999",
        "₹  99,999",
        "**₹**99,999",
        "₹(99,999)",
        "₹~99999",
        "रू 99,999",
        "99,999 रुपयों",
        "-99,999 rupees",
        "5 million rupees",
        "five hundred rupees",
        "dedh lakh",
        "99,999/-",
        "99,999/- रू",
        "₹: 99,999",
        "2 and a half lakh rupees",
        "₹18,157.65-99,999",
    ],
)
def test_every_way_of_writing_money_is_checked(answer: str) -> None:
    assert len(flagged(f"It was {answer} in all.", "Food?", SPEND)) == 1


@pytest.mark.parametrize(
    "answer",
    [
        "₹7 lakh 26 thousand",
        "7 lakh and 26 thousand rupees",
        "seven lakh twenty six thousand rupees",
        "about ₹7 lakh 20 thousand",
    ],
)
def test_an_amount_in_parts_is_read_as_one(answer: str) -> None:
    assert flagged(f"Net worth is {answer}.", "Net worth?", NET_WORTH) == []


def test_two_hundred_thousand_is_two_lakh() -> None:
    result = json.dumps({"spent_minor": 20_000_000})
    assert flagged("It was two hundred thousand rupees.", "Food?", result) == []


def test_amounts_side_by_side_stay_separate() -> None:
    assert flagged("₹18,157.65 Rs. 99,999", "Food?", SPEND) == ["Rs. 99,999"]


@pytest.mark.parametrize(
    ("answer", "is_known"),
    [
        ("Your balance is ₹5,000.00.", False),
        ("Your balance is -₹5,000.00.", True),
        ("You owe ₹5,000.00.", True),
        ("The credit card stands at ₹5,000.00.", True),
    ],
)
def test_a_balance_below_zero_must_be_shown_as_one(answer: str, is_known: bool) -> None:
    result = json.dumps({"balance_minor": -500_000})
    assert (flagged(answer, "Balance?", result) == []) is is_known


def test_a_limit_is_not_accepted_as_what_was_spent() -> None:
    question = "Did I spend over 50,000 on food?"
    assert flagged("You spent ₹50,000 on food.", question, SPEND) == ["₹50,000"]
    assert flagged("No, it is below ₹50,000.", question, SPEND) == []
    assert flagged("No, you spent ₹18,157.65, not ₹50,000.", question, SPEND) == []
    assert flagged("You spent ₹50,000 on food, more than usual.", question, SPEND) == ["₹50,000"]
    assert flagged("You spent a total of ₹50,000 on food.", question, SPEND) == ["₹50,000"]
    assert flagged("Your food spend of ₹50,000 is high.", question, SPEND) == ["₹50,000"]
    assert flagged("You spent ₹50,000 on food and ₹12,067.56 on travel.", question, SPEND) == ["₹50,000"]


@pytest.mark.parametrize("result", ['{"items": []}', '{"spent_minor": 0}'])
def test_a_lookup_that_found_nothing_still_counts_as_a_lookup(result: str) -> None:
    assert flagged("You spent ₹50,000 on food.", "Did I spend over 50,000?", result) == ["₹50,000"]


@pytest.mark.parametrize(
    "answer",
    [
        "No, you haven't reached ₹50,000.",
        "Nahi, aapne ₹50,000 paar nahi kiya.",
        "No, you are short of your ₹50,000 target.",
        "Nahi, ₹50,000 se kam hai.",
        "You have used ₹18,157.65 of ₹50,000.",
        "No, you didn't spend ₹50,000; it was ₹18,157.65.",
    ],
)
def test_a_limit_next_to_a_comparing_word_is_supported(answer: str) -> None:
    assert flagged(answer, "Did I spend over 50,000 on food?", SPEND) == []


@pytest.mark.parametrize(
    ("answer", "wrong"),
    [
        ("You spent 99,999 rupees. 3 bills are due.", ["99,999 rupees"]),
        ("99,999 रुपये. 2 बिल बाकी हैं।", ["99,999 रुपये"]),
        ("You spent 18,157.65 rupees 3 times.", []),
        ("You spent five hundred rupees 3 times.", ["five hundred rupees"]),
    ],
)
def test_a_number_after_the_currency_does_not_hide_the_amount(answer: str, wrong: list[str]) -> None:
    assert flagged(answer, "Food?", SPEND) == wrong


def test_a_wrong_line_in_a_very_long_list_is_not_let_through() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    answer = "Food: ₹18,157.65\n" * 250 + "Rent: ₹99,999\nTotal: ₹88,888"
    assert without_wrong_total(answer, evidence) is None


@pytest.mark.parametrize(
    ("answer", "is_known"),
    [
        ("You spent ₹5,000.00 more than you earned.", True),
        ("This month you are ₹5,000.00 in the red.", True),
        ("Is mahine ₹5,000.00 ka ghata hua.", True),
        ("HDFC Card: ₹5,000.00", True),
        ("Credit card\n- Balance: ₹5,000.00", True),
        ("You saved ₹5,000.00. Your dues are clear.", False),
    ],
)
def test_the_word_for_a_loss_must_be_near_the_figure(answer: str, is_known: bool) -> None:
    assert (flagged(answer, "Net?", json.dumps({"net_minor": -500_000})) == []) is is_known


def test_the_gap_to_a_limit_in_the_question_is_supported() -> None:
    answer = "Yes, food was ₹18,157.65, which is ₹3,157.65 over ₹15,000."
    assert flagged(answer, "Is food over my 15000 limit?", SPEND) == []


def test_differences_are_taken_only_between_comparable_amounts() -> None:
    result = json.dumps({"budget": {"limit_minor": 900_000}, "bill": {"due_minor": 200_000}})
    assert flagged("That is ₹7,000 more.", "Food?", result) == ["₹7,000"]
    same_row = json.dumps({"limit_minor": 900_000, "spent_minor": 200_000})
    assert flagged("That is ₹7,000 more.", "Food?", same_row) == []


def test_a_long_list_does_not_make_whole_rupee_figures_match_by_chance() -> None:
    rows = json.dumps([{"amount_minor": 10_007 + 791 * step * step} for step in range(30)])
    assert flagged("That is ₹8 more.", "Food?", rows) == ["₹8"]
    assert flagged("That is ₹7.91 more.", "Food?", rows) == []


def test_an_answer_with_too_many_amounts_is_sent_back() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    assert "too long" in str(correction_request("₹18,157.65 " * 201, evidence))


def test_the_correction_names_the_problem_and_a_sound_answer_needs_none() -> None:
    evidence = collect_evidence("Food?", (), [SPEND])
    assert correction_request("Food was ₹18,157.65.", evidence) is None
    assert "₹99,999 is not in the tool results" in str(correction_request("Food was ₹99,999.", evidence))


@pytest.mark.parametrize(
    "filler",
    [
        " ",
        "₹ ",
        "1",
        "1,",
        "1,00,",
        "a ",
        "\n",
        "₹1 lakh ",
        "one and a ",
        "₹7 ",
        "1 ",
        "a lakh ",
        "₹**",
        "7 lakh 2 thousand ",
    ],
)
def test_long_hostile_text_is_checked_quickly(filler: str) -> None:
    text = (filler * 65_536)[:65_536]
    rows = [{"amount_minor": 10_007 + 7_919 * step} for step in range(460)]
    evidence = collect_evidence("Food?", (text,), [json.dumps(rows)])
    started = time.perf_counter()
    correction_request(text, evidence)
    without_wrong_total(text, evidence)
    without_wrong_comparison(text, evidence)
    with_exact_differences(text, evidence)
    without_cut_off_line(text, evidence)
    assert time.perf_counter() - started < SECONDS_ALLOWED


def test_hundreds_written_with_a_digit_are_read() -> None:
    assert flagged("It was ₹5 hundred.", "Food?", json.dumps({"spent_minor": 50_000})) == []


@pytest.mark.parametrize(
    ("answer", "repaired"),
    [
        (
            "₹18,157.65 against ₹12,067.56, up by ₹6,090.90.",
            "₹18,157.65 against ₹12,067.56, up by ₹6,090.09.",
        ),
        ("₹18,157.65 against ₹12,067.56, ₹7,090.09 more.", "₹18,157.65 against ₹12,067.56, ₹6,090.09 more."),
        ("₹18,157.65 against ₹12,067.56, up by ₹7,000.90.", None),
        ("₹18,157.65 against ₹12,067.56. Rent was ₹6,090.90.", None),
        ("Food went up by ₹6,090.90.", None),
        ("₹18,157.65 against ₹12,067.56, up by ₹6,090.90 from ₹5,000.10.", None),
        ("₹18,157.65 against ₹12,067.56, up by ₹6,090.09.", None),
    ],
)
def test_only_a_slip_in_subtracting_two_quoted_amounts_is_put_right(
    answer: str, repaired: str | None
) -> None:
    assert with_exact_differences(answer, collect_evidence("Food?", (), [SPEND])) == (repaired or answer)


def test_a_slip_is_not_repaired_when_a_third_amount_makes_the_pair_unclear() -> None:
    rows = json.dumps([{"spent_minor": 7_529_081}, {"spent_minor": 4_636_113}, {"spent_minor": 784_633}])
    answer = "Expenses were ₹75,290.81, up by ₹29,054.23. Shopping was ₹46,361.13 and Food ₹7,846.33."
    assert with_exact_differences(answer, collect_evidence("Food?", (), [rows])) == answer


def test_a_total_that_adds_up_is_kept() -> None:
    rows = json.dumps([{"amount_minor": 110_000}, {"amount_minor": 49_900}, {"amount_minor": 1_234}])
    answer = "BESCOM: ₹1,100.00\nAirtel: ₹499.00\nTotal: ₹1,599.00"
    assert without_wrong_total(answer, collect_evidence("Bills?", (), [rows])) == answer


def shorten(answer: str, question: str = "Food?") -> str | None:
    return without_wrong_comparison(answer, collect_evidence(question, (), [SPEND]))


def test_only_a_wrong_side_comparison_is_left_out_and_the_reader_is_told() -> None:
    answer = "Food was ₹18,157.65. That is up from ₹99,999.00 at Dr. Rao. Travel was ₹12,067.56."
    assert shorten(answer) == (
        "Food was ₹18,157.65. Travel was ₹12,067.56. I left out a figure that I could not confirm."
    )


@pytest.mark.parametrize(
    "answer",
    [
        "You spent ₹99,999.00 more on food. Last month it was ₹12,067.56.",
        "You looked at food. It went up by ₹99,999.00. Last month was ₹12,067.56.",
        "Yes, food was ₹18,157.65. That is up from ₹99,999.00.",
        "Ji haan, food par ₹18,157.65 kharch hua. Pichle mahine se ₹99,999 zyada.",
        "Food: ₹18,157.65\nUp by ₹99,999.00",
        "Food spend is ₹18,157.65. It is up by ₹9,999.00. So you have exceeded your budget.",
        "You have exceeded your ₹15,000 budget. Food went up to ₹99,999.00.",
        "Food was ₹18,157.65. Rent was ₹99,999.00. Travel was ₹12,067.56.",
        "Food was ₹18,157.65. Rent went up to ₹99,999.00. That is more than the ₹12,067.56 on travel.",
        "Last month you spent ₹12,067.56 on food. This month you spent ₹99,999.00.",
        "Food was ₹18,157.65. Travel was ₹12,067.56.",
        "You are over budget: food came to ₹18,157.65. There was ₹99,999.00 more than planned.",
        "You have crossed your limit with ₹18,157.65 on food. It is ₹99,999.00 more than planned.",
    ],
)
def test_an_answer_that_may_rest_on_the_wrong_figure_is_not_shortened(answer: str) -> None:
    assert shorten(answer, "Food? My plan was 15000") is None


@pytest.mark.parametrize(
    "question", ["Is food up on last month?", "Compare food with last month", "Food vs May"]
)
def test_a_wrong_comparison_is_not_hidden_when_the_question_asked_for_one(question: str) -> None:
    assert shorten("Food was ₹18,157.65. That is up by ₹99,999.00.", question) is None


@pytest.mark.parametrize(
    "answer",
    [
        "Budget: ₹18,157.65\nSpent: ₹12,067.56\nTotal: ₹30,225.21",
        "Total spending: ₹18,157.65\nFood: ₹12,067.56\nTotal: ₹30,225.21",
        "Food: ₹18,157.65\nTotal: ₹18,157.99",
    ],
)
def test_a_sum_of_lines_that_do_not_belong_together_is_removed(answer: str) -> None:
    assert without_wrong_total(answer, collect_evidence("Food?", (), [SPEND])) == answer.rpartition("\n")[0]


@pytest.mark.parametrize(
    "question", ["Is food under control?", "Am I over budget?", "Can I afford more food?"]
)
def test_nothing_is_left_out_when_the_question_asks_for_a_judgement(question: str) -> None:
    assert shorten("Food was ₹18,157.65. That is up by ₹99,999.00.", question) is None


def test_a_sentence_about_the_period_asked_for_is_not_left_out() -> None:
    answer = "Last month you spent ₹12,067.56 on food. This month you spent ₹99,999.00 more."
    assert shorten(answer, "Food this month?") is None
    assert shorten(answer, "Food last month?") is not None


@pytest.mark.parametrize(
    ("answer", "supported"),
    [
        ("Food: ₹18,157.65 + ₹12,067.56 = ₹30,225.21", True),
        ("Food: ₹18,157.65 + ₹12,067.56 = ₹30,225.99", False),
        ("Food: ₹18,157.65 + ₹99,999.00 = ₹1,18,156.65", False),
        ("Food: ₹18,157.65 = ₹30,225.21", False),
        ("Food ₹18,157.65 and ₹12,067.56 make ₹30,225.21", False),
        ("No, you cannot safely spend ₹50,000.", True),
        ("Yes, you can safely spend ₹50,000.", False),
    ],
)
def test_written_sums_and_the_amount_asked_about(answer: str, supported: bool) -> None:
    evidence = collect_evidence("Can I spend 50000?", (), [SPEND])
    assert (unsupported_figures(answer, evidence) == []) is supported


@pytest.mark.parametrize(
    "answer",
    [
        "₹100 - ₹10 + ₹5 = ₹15",
        "₹100 \u2212 ₹10 + ₹5 = ₹15",
        "3 x ₹10 + ₹5 = ₹15",
        "3 \u00d7 **₹10** + ₹5 = ₹15",
        "500 + ₹10 + ₹5 = ₹15",
        "₹100 minus ₹10 + ₹5 = ₹15",
        "₹10 + ₹5 = ₹15 x 2",
        "Income: ₹10 + ₹5 = ₹15",
        "Kul kamai: ₹10 + ₹5 = ₹15",
        "₹10 + ₹5 = ₹15 is your income",
        "You spent ₹10 + ₹5 = ₹15",
        "**₹100** - ₹10 + ₹5 = ₹15",
        "₹100 rupees - ₹10 + ₹5 = ₹15",
        "₹100/- - ₹10 + ₹5 = ₹15",
        "₹100 -\n₹10 + ₹5 = ₹15",
        "₹100 - fee ₹10 + ₹5 = ₹15",
        "twice ₹10 + ₹5 = ₹15",
        "Twice: ₹10 + ₹5 = ₹15",
        "3 times (each) ₹10 + ₹5 = ₹15",
        "₹10 + ₹5 = ₹15, times 3",
        "₹10 + ₹5 = ₹15\n× 3",
        "**₹100 -**\n₹10 + ₹5 = ₹15",
        "Difference: ₹10 + ₹5 = ₹15",
    ],
)
def test_part_of_a_longer_calculation_is_not_a_sum(answer: str) -> None:
    result = json.dumps({"items": [{"spent_minor": n * 100} for n in (100, 10, 5)]})
    assert "₹15" in [
        figure.text for figure in unsupported_figures(answer, collect_evidence("?", (), [result]))
    ]


@pytest.mark.parametrize(
    ("result", "answer"),
    [
        ({"limit_minor": 1_000_000, "spent_minor": 1_200_000}, "Total spent: ₹10,000 + ₹12,000 = ₹22,000"),
        ({"items": [{"limit_minor": 1_000_000, "spent_minor": 1_200_000}]}, "₹10,000 + ₹12,000 = ₹22,000"),
        ({"items": [{"spent_minor": 50_000}]}, "Total: ₹500 + ₹500 = ₹1,000"),
    ],
)
def test_only_separate_rows_of_one_list_may_be_added(result: dict[str, Any], answer: str) -> None:
    assert unsupported_figures(answer, collect_evidence("?", (), [json.dumps(result)])) != []


@pytest.mark.parametrize(
    "lead", ["", "- ", "- Food: ", "* **Food:** ", "1. Food: ", "Total: ", "**Food:**\n- Uber: "]
)
def test_a_sum_in_a_list_line_is_accepted(lead: str) -> None:
    result = json.dumps({"items": [{"spent_minor": 1_000}, {"spent_minor": 500}]})
    assert unsupported_figures(f"{lead}₹10 + ₹5 = ₹15", collect_evidence("?", (), [result])) == []


@pytest.mark.parametrize(
    ("minor", "answer"),
    [
        ((10_400_000, 5_000), "₹1 lakh + ₹50 = ₹1,00,050"),
        ((1_090_000, 50_000), "You spent about ₹10,000 + ₹500 = ₹10,500"),
        ((1_200_000, 50_000), "Over ₹10,000 + ₹500 = ₹10,500"),
        ((1_000_049, 50_000), "₹10,000 + ₹500 = ₹10,500"),
    ],
)
def test_a_sum_of_rounded_parts_is_refused(minor: tuple[int, int], answer: str) -> None:
    result = json.dumps({"items": [{"spent_minor": n} for n in minor]})
    assert unsupported_figures(answer, collect_evidence("?", (), [result])) != []


@pytest.mark.parametrize(
    ("known", "answer"),
    [
        ((1_000_000, 1_200_000), "Your budget is ₹10,000 and you spent ₹12,000, so ₹2,100 is left."),
        ((1_000_000, 1_200_000), "You spent ₹12,000 against a ₹10,000 budget, leaving ₹2,100."),
        ((2_000_000, 2_500_000), "You earned ₹20,000 and spent ₹25,000, leaving ₹5,100."),
        ((10_000_000, 40_000), "Rent was ₹1,00,000 and water ₹400. The remaining bill total is ₹1,00,400."),
        ((1_000_000, 900_000), "Budget ₹10,000, spent ₹9,000 on bachche, ₹1,100."),
        ((1_000_000, 1_200_000), "Budget status for Food: ₹12,000 of ₹10,000, leaving ₹2,100."),
        ((1_000_000, 1_200_000), "Budget ₹10,000. You are over budget at ₹12,000, ₹2,100 left."),
        ((10_000_000, 40_000), "Income ₹1,00,000 and refunds ₹400. Remaining with refunds: ₹1,00,400."),
    ],
)
def test_a_figure_that_is_not_what_is_left_is_not_rewritten(known: tuple[int, int], answer: str) -> None:
    result = json.dumps({"limit_minor": known[0], "spent_minor": known[1]})
    assert with_exact_differences(answer, collect_evidence("?", (), [result])) == answer


@pytest.mark.parametrize("question", ["Did I pay ₹5000 to Ravi?"])
def test_cannot_elsewhere_does_not_confirm_the_amount_asked_about(question: str) -> None:
    evidence = collect_evidence(question, (), [SPEND])
    assert unsupported_figures("I cannot say why, but you paid ₹5,000 to Ravi.", evidence) != []


LIST = "Food:\n- 1 May: ₹18,157.65\n- 2 May: ₹12,067.56\n- 3 May: ₹18,157.65\n"


@pytest.mark.parametrize("cut", ["- 4 May: ₹3", "- 4 May: ₹12,0", "- 4 M", "- 4 May: ₹18,157.65"])
def test_the_unfinished_last_line_is_left_out_and_the_reader_is_told(cut: str) -> None:
    shortened = without_cut_off_line(LIST + cut, collect_evidence("Food?", (), [SPEND]))
    assert shortened == f"{LIST}\nMy answer was cut short here, so something may be missing."


@pytest.mark.parametrize(
    "answer",
    [
        "- 1 May: ₹18,157.65\n- 2 May: ₹12,0",
        LIST.replace("₹12,067.56", "₹99,999.00") + "- 4 May: ₹12,0",
        "You spent ₹18,157.65 on food and",
    ],
)
def test_a_cut_answer_is_kept_back_unless_the_lines_above_are_right(answer: str) -> None:
    assert without_cut_off_line(answer, collect_evidence("Food?", (), [SPEND])) is None
