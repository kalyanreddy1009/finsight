"""Recognises the lines of the assumed CAS layout (see the package docstring)."""

import re
from dataclasses import dataclass
from datetime import date

from app.ingestion.cas.errors import does_not_add_up, unreadable
from app.ingestion.cas.values import (
    DATE,
    MICRO_PLACES,
    MONEY_PLACES,
    NUMBER,
    parse_date,
    printed_step,
    scaled,
)

PERIOD_RE = re.compile(rf"({DATE})\s+to\s+({DATE})", re.IGNORECASE)
DATED_RE = re.compile(rf"({DATE})\b")
OPENING_RE = re.compile(rf"Opening\s+Unit\s+Balance\s*:\s*({NUMBER})", re.IGNORECASE)
CLOSING_START_RE = re.compile(r"Closing\s+Unit\s+Balance", re.IGNORECASE)
_FOLIO_RE = re.compile(r"Folio\s*No\s*:\s*([0-9A-Za-z]+(?:\s*/\s*[0-9A-Za-z]+)?)", re.IGNORECASE)
_FURNITURE_RE = re.compile(
    rf"(Consolidated Account Statement|Page \d+ of \d+|{DATE}\s+to\s+{DATE}|\(INR\).*|Date\b.*\bUnit\b.*)",
    re.IGNORECASE,
)
# The scheme line starts with the registrar's code and a hyphen, and ends with the registrar.
_CODE_RE = re.compile(r"([A-Z0-9]{2,12})\s?-(?=\S)")
_ISIN_RE = re.compile(r"ISIN\s*:\s*([A-Z0-9]+)")
_NAME_END_RE = re.compile(r"\s*-?\s*ISIN\b|\s*\(Advisor|\s*Registrar\b")
_MAX_NAME = 200
_CLOSING_PARTS = {
    "units": re.compile(rf"Closing\s+Unit\s+Balance\s*:\s*({NUMBER})", re.IGNORECASE),
    "nav": re.compile(rf"NAV\s+on\s+({DATE})\s*:\s*(?:INR\s*)?({NUMBER})", re.IGNORECASE),
    "cost": re.compile(rf"Cost\s+Value\s*:\s*(?:INR\s*)?({NUMBER})", re.IGNORECASE),
    "value": re.compile(
        rf"(?:Market\s+Value|Valuation)\s+on\s+{DATE}\s*:\s*(?:INR\s*)?({NUMBER})", re.IGNORECASE
    ),
}
# units_micro x nav_micro is rupees x 10^12; one paisa is 10^10 of that.
_PAISA = 10**10


@dataclass(frozen=True)
class Closing:
    units_micro: int
    nav_micro: int
    nav_date: date
    cost_minor: int


def is_furniture(line: str) -> bool:
    """Titles, column headings and page numbers, which repeat on every page."""
    return _FURNITURE_RE.fullmatch(line) is not None


def folio_of(line: str) -> str | None:
    """The folio of a folio line. A folio number further along a line is not guessed at."""
    found = _FOLIO_RE.match(line)
    if found is None:
        if _FOLIO_RE.search(line):
            raise unreadable("a folio number is not where it is expected")
        return None
    return "".join(found[1].split())


def _heading_start(lines: list[str]) -> tuple[int, re.Match]:
    """Where the scheme line begins, among the lines up to the registrar.

    A registrar's code has a letter and a digit, which "14-B" has not. The last such line is taken, unless
    a later line with another code stands apart from it: an address above the investor's name can look
    like a code, while a wrapped name continues on the very next line.
    """
    codes = [(i, m) for i, line in enumerate(lines) if (m := _CODE_RE.match(line))]
    if not codes:
        raise unreadable("a scheme heading is missing")
    full = [(i, m) for i, m in codes if re.search(r"[A-Z]", m[1]) and re.search(r"\d", m[1])]
    if full and codes[-1][0] - full[-1][0] <= 1:
        return full[-1]
    return codes[-1]


def scheme_of(lines: list[str]) -> tuple[str, str | None]:
    """Name and printed ISIN from the lines above an opening balance.

    Only the text from the scheme code to the registrar is used, so that the investor and nominee
    lines around it are never taken.
    """
    end = next((i for i in range(len(lines) - 1, -1, -1) if "Registrar" in lines[i]), None)
    if end is None:
        raise unreadable("a scheme heading is missing")
    start, code = _heading_start(lines[: end + 1])
    heading = " ".join(lines[start : end + 1])[code.end() :]
    name = _NAME_END_RE.split(heading, maxsplit=1)[0].strip(" -")[:_MAX_NAME]
    if not name:
        raise unreadable("a scheme has no name")
    isin = _ISIN_RE.search(heading)
    return name, None if isin is None else isin[1]


def closing_is_complete(text: str) -> bool:
    return all(pattern.search(text) for pattern in _CLOSING_PARTS.values())


def read_closing(text: str, scheme: str) -> Closing:
    """The closing figures, after checking them against the printed market value.

    Tolerance: the NAV is printed rounded, so units x NAV may be off by half its last printed step per
    unit, and the market value itself is rounded or cut to a paisa (at most one paisa). Units are the
    register's own figure and are not given any slack.
    """
    found = {name: pattern.search(text) for name, pattern in _CLOSING_PARTS.items()}
    if not all(found.values()):
        raise unreadable("a closing line is incomplete")
    units = scaled(found["units"][1], MICRO_PLACES)
    nav_text = found["nav"][2]
    nav, nav_date = scaled(nav_text, MICRO_PLACES), parse_date(found["nav"][1])
    cost = scaled(found["cost"][1], MONEY_PLACES)
    value = scaled(found["value"][1], MONEY_PLACES)
    tolerance = units * printed_step(nav_text) // 2 + _PAISA
    if min(units, nav, cost, value) < 0 or abs(units * nav - value * _PAISA) > tolerance:
        raise does_not_add_up(scheme, nav_date)
    return Closing(units, nav, nav_date, cost)
