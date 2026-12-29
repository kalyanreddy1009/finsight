"""Printed numbers and dates, turned into scaled integers. No floats anywhere."""

import re
from datetime import date

from app.ingestion.cas.errors import unreadable

# Every figure column carries decimals, which tells a column apart from a count in a description.
NUMBER = r"\(?-?\d[\d,]*\.\d+\)?"
DATE = r"\d{2}-[A-Za-z]{3}-\d{4}"
NUMBER_RE = re.compile(NUMBER)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MAX_DIGITS = 18
MONEY_PLACES = 2
MICRO_PLACES = 6


def scaled(text: str, places: int) -> int:
    """'(1,23,456.789)' with 6 places -> -123456789000. More decimals than ``places`` are refused."""
    negative = text.startswith(("(", "-"))
    whole, _, fraction = text.strip("()-").replace(",", "").partition(".")
    if len(fraction) > places or len(whole) + places > _MAX_DIGITS:
        raise unreadable("a number has too many digits")
    value = int(whole + fraction.ljust(places, "0"))
    return -value if negative else value


def printed_step(text: str) -> int:
    """The smallest step the printed number can show, in micro-units."""
    fraction = text.strip("()").partition(".")[2]
    return 10 ** max(MICRO_PLACES - len(fraction), 0)


def parse_date(text: str) -> date:
    day, month, year = text.split("-")
    try:
        return date(int(year), _MONTHS.index(month.lower()) + 1, int(day))
    except ValueError:
        raise unreadable("a date is not valid") from None
