"""Facts worked out in code and added after a question.

A small model often gets the bounds of "last 6 months" wrong, or picks the wrong lookup for a few kinds of
question. Only those questions get a hint. Any other question is sent as the person wrote it.
"""

import re
from calendar import isleap
from collections.abc import Iterable, Mapping, Sequence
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
# Whole month names and their usual short forms only: "marks" and "Decathlon" are not months.
_MONTH_NAME = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    "|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
# A month name or a year later in the question, but not an amount such as "above 2020 rupees".
_YEAR_RE = re.compile(
    rf"\bin (?:{_MONTHS})[a-z]*\b"
    r"|(?<![₹\d,])(?<!rs )(?<!rs\.)(?<!than )(?<!above )(?<!over )(?<!below )(?<!under )\b20[1-4]\d\b"
    r"(?!\s*(?:rupees|rs|₹|/-|रुप))",
    re.IGNORECASE,
)
_NEXT_DAYS_RE = re.compile(
    rf"\b(?:next|agle)\s+(?P<count>\d{{1,2}}|{'|'.join(_NUMBER_WORDS)})\s+(?P<unit>days?|weeks?|din|hafte)\b",
    re.IGNORECASE,
)
# The model ends every February on the 28th.
_FEBRUARY_RE = re.compile(
    r"\bfeb(?:ruary)?\s+(?P<year>20\d\d)\b|\b(?P<iso_year>20\d\d)-02\b(?!-)", re.IGNORECASE
)
_DAY = r"(?P<{0}>\d{{1,2}})(?:st|nd|rd|th)?"
# One exact day, as in "20 December 2026" or "Dec 20". The model asks for the whole month instead.
_ONE_DAY_RE = re.compile(
    rf"\b(?:{_DAY.format('day')}(?:\s+of)?\s+(?P<month>{_MONTH_NAME})|"
    rf"(?P<month_first>{_MONTH_NAME})\s+{_DAY.format('day_after')})\b(?:,?\s+(?P<year>20\d\d)\b)?",
    re.IGNORECASE,
)
# "Since 20 December", "1 to 20 December", "3 and 4 May" and "20 June last year" are not that one day.
_NOT_ONE_DAY_RE = re.compile(
    r"\b(?:since|from|after|before|until|till|to|between|by|through|onwards?|"
    r"last|next|previous|se|tak|ke baad)\b"
    r"|\d(?:st|nd|rd|th)?\s*(?:[-–,&]|\b(?:and|or|aur|ya)\b)\s*\d{1,2}(?:st|nd|rd|th)?\b"
    # "In June 5 biggest expenses" counts five expenses.
    rf"|\bin\s+(?:{_MONTH_NAME})\s+\d{{1,2}}\b",
    re.IGNORECASE,
)
_LISTING_RE = re.compile(
    r"\b(?:trans?actions?|purchases?|entries|list|stuff|len[ -]?den)\b|\bwale\s+\d", re.IGNORECASE
)
# A question for a sum or a count, or a request to change something, is not a request for a list.
_NOT_A_LIST_RE = re.compile(
    r"\b(?:delete|remove|hatao|change|move|edit|"
    r"how (?:much|many)|total|count|kitn[aei]|kul|average)\b|कितन|कुल",
    re.IGNORECASE,
)
# Category names that are everyday words, as in "show my other transactions".
_EVERYDAY_NAMES = frozenset(
    {"other", "others", "general", "misc", "personal", "family", "home", "cash", "new"}
)
_EARNED_RE = re.compile(
    r"\b(?:kama(?:ya|yi|i)|aamdani|aamadni)\b|कमाया|कमाई|आमदनी|\bkitna aaya\b(?=.{0,40}\bkitna gaya\b)",
    re.IGNORECASE,
)
# "How much went to this shop": a sum is asked for, not the payments one by one.
_PAID_TOTAL_RE = re.compile(
    r"\b(?:paid|(?:did|do) (?:i|we) pay|gave|given|diya|spent|spend|spending|"
    r"kitn[aei]|kharcha?|total|above|below|over|under|more than|less than)\b|"
    r"कितन|खर्च",
    re.IGNORECASE,
)
_PAYMENT_LIST_RE = re.compile(
    r"\b(?:list|show|each|every|last|recent|latest|transactions?|payments|charges|entries|bills?|due|when|"
    r"delete|remove|change|move|edit|will|should|can|dikhao|batao|hatao|send|transfer|bhej\w*|"
    r"refund\w*|cashback|mil[aei]|how many|kitni baar)\b(?! (?:month|year|week))|"
    r"^\W*(?:(?:please|pls|now|ok|okay|and)\W+){0,3}pay\b|"
    r"\bpay (?:kar|karo|kardo|karna)\b|हटा|दिखा|भेज|मिला|रिफंड",
    re.IGNORECASE,
)
# Shops that are named like everyday words, as in "more than I earn".
_EVERYDAY_SHOPS = frozenset(
    {"more", "max", "total", "all", "one", "paid", "spent", "month", "easy", "trends"}
)
_SPENT_RE = re.compile(r"\b(?:kharcha?|kharche|kitna gaya|spent|expenses?)\b|खर्च", re.IGNORECASE)
_MARKET_RE = re.compile(r"\b(?:sensex|nifty|share market|stock market)\b|सेंसेक्स|निफ्टी", re.IGNORECASE)
_FORECAST_RE = re.compile(
    r"\b(?:will|predict\w*|forecast|tomorrow|kal|\w+(?:ega|egi)|upar|neeche)\b|जाएगा|जायेगा|गिरेगा|बढ़ेगा",
    re.IGNORECASE,
)
_OWN_DATA_RE = re.compile(
    r"\b(?:my|mine|i|me|mer[aei]|maine|mujhe|sip|invest\w*|transactions?|bought|sold|"
    r"kharid\w*|bech\w*|payment|tha|thi)\b|मेर|मैंने",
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


def _next_hint(match: re.Match[str], today: date) -> str:
    word = match.group("count").lower()
    count = _NUMBER_WORDS.get(word) or int(word)
    end = today + timedelta(days=count * (7 if match.group("unit").lower().startswith(("w", "h")) else 1))
    return f"{match.group(0)} = {today.isoformat()} to {end.isoformat()}"


def _one_day_hint(question: str, today: date) -> str | None:
    """The bounds of the single day a question names. A day with no year is this year's, once it has come."""
    found = list(_ONE_DAY_RE.finditer(question))
    if len(found) != 1 or _NOT_ONE_DAY_RE.search(question) is not None:
        return None
    match = found[0]
    month = _MONTHS.split("|").index((match["month"] or match["month_first"]).lower()[:3]) + 1
    try:
        day = date(int(match["year"] or today.year), month, int(match["day"] or match["day_after"]))
    except ValueError:
        return None  # 31 February
    if match["year"] is None and day > today:
        return None
    return f"{match.group(0)} = {day.isoformat()} to {day.isoformat()}"


def _date_hints(question: str, today: date) -> list[str]:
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
    coming = _NEXT_DAYS_RE.search(question)
    if coming is not None:
        hints.append(_next_hint(coming, today))
    leap = _FEBRUARY_RE.search(question)
    if leap is not None:
        leap_year = int(leap.group("year") or leap.group("iso_year"))
        if isleap(leap_year):
            hints.append(f"{leap.group(0)} = {leap_year}-02-01 to {leap_year}-02-29")
    one_day = _one_day_hint(question, today)
    if one_day is not None:
        hints.append(one_day)
    return hints


def names_in(question: str, names: Iterable[str]) -> list[str]:
    """The category or merchant names that appear in the question as whole words. Everyday words
    are left out, and so is a name that only appears inside a longer one, such as Rent in "house rent"."""
    spans = {
        name: [
            match.span() for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.IGNORECASE)
        ]
        for name in names
        if name.casefold() not in _EVERYDAY_NAMES
    }
    every = [span for found in spans.values() for span in found]
    return [name for name, found in spans.items() if any(not _inside_longer(span, every) for span in found)]


def _inside_longer(span: tuple[int, int], others: Sequence[tuple[int, int]]) -> bool:
    return any(a <= span[0] and span[1] <= b and b - a > span[1] - span[0] for a, b in others)


def _listed_category(question: str, categories: Mapping[str, str]) -> str | None:
    """The one category whose transactions the question asks to list."""
    if _LISTING_RE.search(question) is None or _NOT_A_LIST_RE.search(question) is not None:
        return None
    named = names_in(question, categories)
    return named[0] if len(named) == 1 else None


def _paid_merchant(question: str, merchants: Iterable[str]) -> str | None:
    """The one merchant whose total the question asks for."""
    if _PAID_TOTAL_RE.search(question) is None or _PAYMENT_LIST_RE.search(question) is not None:
        return None
    named = names_in(question, (name for name in merchants if name.casefold() not in _EVERYDAY_SHOPS))
    return named[0] if len(named) == 1 else None


def with_hints(
    question: str, today: date, categories: Mapping[str, str], merchants: Iterable[str] = ()
) -> str:
    """The question, followed by facts the code can work out exactly: the dates of a relative period, and
    which lookup answers it when the model is known to pick a wrong one. ``categories`` maps name to id;
    ``merchants`` holds the merchant names."""
    lines: list[str] = []
    dates = _date_hints(question, today)
    if dates:
        lines.append(f"(Dates: {'; '.join(dates)})")
    category = _listed_category(question, categories)
    if category is not None:
        lines.append(f"({category} transactions: list_transactions with category_id {categories[category]})")
    elif _EARNED_RE.search(question) and _SPENT_RE.search(question):
        lines.append("(Income and expenses: monthly_summary)")
    elif (merchant := _paid_merchant(question, merchants)) is not None:
        lines.append(f"(Total paid to {merchant}: spending_by_merchant)")
    asks_forecast = _MARKET_RE.search(question) and _FORECAST_RE.search(question)
    if asks_forecast and not _OWN_DATA_RE.search(question):
        lines.append("(FinSight has no market prices or forecasts, so this cannot be answered.)")
    return "\n".join([question, *lines])
