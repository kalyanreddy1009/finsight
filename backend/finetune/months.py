"""Calendar helpers on YYYY-MM keys, using integer arithmetic only."""

import calendar
from datetime import date

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
MONTH_ABBREVIATIONS = tuple(name[:3] for name in MONTH_NAMES)


def shift_month(first: date, delta: int) -> date:
    """First day of the month ``delta`` months away from the month of ``first``."""
    year, month_index = divmod(first.year * 12 + first.month - 1 + delta, 12)
    return date(year, month_index + 1, 1)


def month_key(day: date) -> str:
    """YYYY-MM for the month containing ``day``."""
    return f"{day.year:04d}-{day.month:02d}"


def parse_key(key: str) -> date:
    """First day of the month a YYYY-MM key names."""
    year, month = key.split("-")
    return date(int(year), int(month), 1)


def month_bounds(key: str) -> tuple[date, date]:
    """First and last day of the month a YYYY-MM key names."""
    first = parse_key(key)
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])
