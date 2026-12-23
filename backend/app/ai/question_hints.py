"""Dates worked out for the model.

A small model often gets the bounds of "last 6 months" or "last financial year" wrong. When a question uses
one of those phrases, the exact dates are added after it. Any other question is sent as the person wrote it.
"""

import re
from datetime import date, timedelta

from app.finance.insights import shift_month
from app.finance.plan_queries import financial_year, financial_year_bounds

MAX_MONTHS = 60
_NUMBER_WORDS = {
    **{"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9},
    **{"ten": 10, "eleven": 11, "twelve": 12, "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4},
    **{"paanch": 5, "panch": 5, "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "barah": 12},
}
_LAST = r"(?:last|past|previous|pichh?l[aei])"
_LAST_MONTHS_RE = re.compile(
    rf"\b{_LAST}\s+(?P<count>\d{{1,2}}|{'|'.join(_NUMBER_WORDS)})\s+(?:months?|mahin[aeo]n?)\b", re.IGNORECASE
)
# "last 3 months of 2024" or "including this month" asks about other dates than the plain phrase.
_QUALIFIED_RE = re.compile(
    r"[\s,']{0,3}(?:of|before|until|till|including|incl|excluding|except|from|ending|last year|and the)\b",
    re.IGNORECASE,
)
_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
# A month name or a year later in the question, but not an amount such as "above 2020 rupees".
_YEAR_RE = re.compile(
    rf"\bin (?:{_MONTHS})[a-z]*\b"
    r"|(?<![₹\d,])(?<!rs )(?<!rs\.)(?<!than )(?<!above )(?<!over )(?<!below )(?<!under )\b20[1-4]\d\b"
    r"(?!\s*(?:rupees|rs|₹|/-|रुप))",
    re.IGNORECASE,
)
_LAST_YEAR_RE = re.compile(rf"\b{_LAST}\s+(?:financial\s+year|fin\s+year|fy|tax\s+year)\b", re.IGNORECASE)


def _is_qualified(question: str, end: int) -> bool:
    return bool(_QUALIFIED_RE.match(question, end) or _YEAR_RE.search(question, end))


def _months_hint(phrase: str, count: int, today: date) -> str:
    """The ``count`` full calendar months before this month."""
    this_month = today.replace(day=1)
    start, end = shift_month(this_month, -count), this_month - timedelta(days=1)
    return f"{phrase} = {start.isoformat()} to {end.isoformat()}"


def _year_hint(phrase: str, today: date) -> str:
    year = financial_year(today) - 1
    start, end = financial_year_bounds(year)
    label = f"{year}-{(year + 1) % 100:02d}"
    return f"{phrase} = {label} ({start.isoformat()} to {end.isoformat()})"


def with_date_hints(question: str, today: date) -> str:
    """The question, followed by the exact dates of any relative period in it."""
    hints: list[str] = []
    months = _LAST_MONTHS_RE.search(question)
    if months is not None and not _is_qualified(question, months.end()):
        word = months.group("count").lower()
        count = _NUMBER_WORDS.get(word) or int(word)
        if 1 <= count <= MAX_MONTHS:
            hints.append(_months_hint(months.group(0), count, today))
    year = _LAST_YEAR_RE.search(question)
    if year is not None and not _is_qualified(question, year.end()):
        hints.append(_year_hint(year.group(0), today))
    return f"{question}\n(Dates: {'; '.join(hints)})" if hints else question
