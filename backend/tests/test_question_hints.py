"""Exact dates added to questions about relative periods."""

from datetime import date

import pytest

from app.ai.question_hints import with_date_hints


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
    hinted = with_date_hints(question, today)
    assert hinted.startswith(f"{question}\n(Dates: ")
    assert f"= {dates})" in hinted


@pytest.mark.parametrize(
    "question",
    [
        "How much did I spend last month?",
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
    assert with_date_hints(question, date(2026, 6, 22)) == question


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
    assert "(Dates: " in with_date_hints(question, date(2026, 6, 22))
