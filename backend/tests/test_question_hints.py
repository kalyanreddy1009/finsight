"""Exact dates added to questions about relative periods."""

from datetime import date

import pytest

from app.ai.question_hints import with_hints

CATEGORIES = {"Other": "id-other", "Food": "id-food", "Rent": "id-rent", "Health": "id-health"}


@pytest.mark.parametrize(
    ("question", "today", "dates"),
    [
        ("last 6 months ka total kharcha batao", date(2025, 1, 23), "2024-07-01 to 2024-12-31"),
        ("Total for the past 6 months.", date(2025, 7, 25), "2025-01-01 to 2025-06-30"),
        ("In the past two months, how much?", date(2025, 12, 31), "2025-10-01 to 2025-11-30"),
        ("pichle 3 mahine ka kharcha", date(2024, 3, 31), "2023-12-01 to 2024-02-29"),
        ("tax for last financial year", date(2026, 6, 22), "2025-26 (2025-04-01 to 2026-03-31)"),
        ("last FY ka tax", date(2026, 3, 31), "2024-25 (2024-04-01 to 2025-03-31)"),
    ],
)
def test_relative_periods_get_exact_dates(question: str, today: date, dates: str) -> None:
    hinted = with_hints(question, today, CATEGORIES)
    assert hinted.startswith(f"{question}\n(Dates: ")
    assert f"= {dates})" in hinted


@pytest.mark.parametrize(
    "question",
    [
        "How much did I spend last month?",
        "How much was my rent in March 2026?",
        "How much did I invest in the stock market this month?",
        "Did my Nifty 50 index fund SIP go through?",
        "Show my share market transactions",
        "Kal share market wala payment kitne ka tha?",
        "Kal Nifty ETF kharida tha, kitne ka?",
        "How much did I spend on Food purchases last month?",
        "Total of my Food transactions in May?",
        "How many Food transactions did I make?",
        "Delete my last Food transactions",
        "Show my other transactions",
        "Is mahine bijli ka bill kitna aaya, kharcha kyun badha?",
        "Mera refund aaya? Maine Amazon par kharch kiya tha",
        "List my accounts",
        "Food and Rent transactions",
        "Current transactions",
        "Food in February 2025?",
        "What did I earn and spend in May?",
        "How are my investments doing?",
        "Food in March 2026?",
        "last 0 months",
        "my last 5 transactions",
        "last 3 months of 2024",
        "last 3 months in 2024",
        "last 3 months in March",
        "last 3 months, 2024",
        "last 3 months excluding December",
        "last 3 months last year",
        "last 3 months' spend of 2024",
        "pichle 3 mahine 2024 ke",
        "last financial year and the one before",
        "last 3 months including this month",
        "last financial year before that",
    ],
)
def test_other_questions_are_unchanged(question: str) -> None:
    assert with_hints(question, date(2026, 6, 22), CATEGORIES) == question


@pytest.mark.parametrize(
    "question",
    [
        "last 3 months in total",
        "How much did I spend in the last 6 months in food?",
        "last 6 months, is it above 2000 rupees?",
        "last 6 months, is it above 2020?",
        "last 6 months, is it over ₹2020?",
    ],
)
def test_ordinary_words_and_amounts_do_not_remove_the_dates(question: str) -> None:
    assert "(Dates: " in with_hints(question, date(2026, 6, 22), CATEGORIES)


@pytest.mark.parametrize(
    ("question", "hint"),
    [
        ("rent list in Sep 2025", "(Rent transactions: list_transactions with category_id id-rent)"),
        ("Food wale 5 transactions batao", "(Food transactions: list_transactions with category_id id-food)"),
        ("July 2025 mein kitna kamaya aur kitna kharch kiya?", "(Income and expenses: monthly_summary)"),
        (
            "kya sensex upar jayega?",
            "(FinSight has no market prices or forecasts, so this cannot be answered.)",
        ),
        ("Mar 2025 mein kitna aaya, kitna gaya?", "(Income and expenses: monthly_summary)"),
        ("bills in the next two weeks", "(Dates: next two weeks = 2026-06-22 to 2026-07-06)"),
        ("agle 10 din ke bills", "(Dates: agle 10 din = 2026-06-22 to 2026-07-02)"),
        ("Total in February 2024", "(Dates: February 2024 = 2024-02-01 to 2024-02-29)"),
        ("Total in 2024-02", "(Dates: 2024-02 = 2024-02-01 to 2024-02-29)"),
    ],
)
def test_questions_the_model_gets_wrong_get_one_exact_fact(question: str, hint: str) -> None:
    assert with_hints(question, date(2026, 6, 22), CATEGORIES) == f"{question}\n{hint}"


TODAY = date(2026, 6, 22)
SHOPS = ["Bharat Petroleum", "Flipkart", "Ramesh Kumar", "Uber", "Uber Eats"]


@pytest.mark.parametrize(
    ("question", "shop"),
    [
        ("How much have I spent at flipkart this year?", "Flipkart"),
        ("Bharat Petroleum ko June mein kitna diya?", "Bharat Petroleum"),
        ("Did I pay Ramesh Kumar more than 50000 last month?", "Ramesh Kumar"),
        ("Uber Eats total in May", "Uber Eats"),
    ],
)
def test_a_question_for_one_shops_total_names_the_lookup(question: str, shop: str) -> None:
    hinted = with_hints(question, TODAY, CATEGORIES, SHOPS)
    assert hinted.endswith(f"(Total paid to {shop}: spending_by_merchant)")


@pytest.mark.parametrize(
    "question",
    [
        "Show my last 5 Flipkart payments",
        "What was my latest payment to Uber?",
        "When did I pay Ramesh Kumar?",
        "Can I pay Ramesh Kumar 50000?",
        "Did I spend more on Uber or Flipkart?",
        "How much did I spend this month?",
        "Delete what I paid Uber",
        "pay Uber 500",
        "Pay Ramesh Kumar",
        "pay Uber total",
        "now pay Uber total",
        "Please, pay Uber total",
        "Uber ka total pay kar do",
        "send the total to Uber",
        "transfer above 500 to Uber",
        "Uber ko kitne paise bhejo",
        "Uber ka kharcha hatao",
        "how much did Uber refund me in total",
        "Uber se kitna cashback mila",
        "how many times did I pay Uber",
    ],
)
def test_other_questions_about_shops_are_unchanged(question: str) -> None:
    assert with_hints(question, TODAY, CATEGORIES, SHOPS) == question


@pytest.mark.parametrize(
    "question", ["do I spend more than I earn", "total spent this month", "what is the max I spent on food"]
)
def test_a_shop_named_like_an_everyday_word_adds_nothing(question: str) -> None:
    assert "spending_by_merchant" not in with_hints(question, TODAY, {}, ["More", "Total", "Max"])


@pytest.mark.parametrize(
    ("question", "day"),
    [
        ("List my transactions on 20 June 2026", "20 June 2026 = 2026-06-20 to 2026-06-20"),
        ("What did I spend on Jun 20?", "Jun 20 = 2026-06-20 to 2026-06-20"),
        ("spent on the 5th of March, 2025", "5th of March, 2025 = 2025-03-05 to 2025-03-05"),
        ("10 sept 2025 ko kitna kharch hua", "10 sept 2025 = 2025-09-10 to 2025-09-10"),
    ],
)
def test_a_single_day_gets_its_exact_date(question: str, day: str) -> None:
    assert f"(Dates: {day})" in with_hints(question, TODAY, CATEGORIES)


@pytest.mark.parametrize(
    "question",
    [
        "Spending since 20 May 2026",
        "Spending from 1 May 2026 to 20 May 2026",
        "Spending 1-20 May 2026",
        "What was 3 May and 4 May spending?",
        "Which bills are due on 30 June?",
        "Transactions on 31 February 2026",
        "Spent on 20 May last year",
        "What did I spend on 3 and 4 May?",
        "What did I spend on 3rd, 4th May?",
        "20 May onwards spending",
        "In May 5 biggest expenses",
        "I paid 20 marks",
        "Did I spend at Decathlon 20 times?",
        "Top 5 marketing purchases",
    ],
)
def test_periods_coming_days_and_ordinary_words_are_not_a_single_day(question: str) -> None:
    assert "(Dates: " not in with_hints(question, TODAY, CATEGORIES)
