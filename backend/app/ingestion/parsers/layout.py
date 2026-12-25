"""The frozen description of one bank's statement layout."""

import re
from dataclasses import dataclass

from app.ingestion.parsers.header import Column


@dataclass(frozen=True)
class BankLayout:
    institution: str
    bank_name: str
    ifsc_prefix: str
    columns: tuple[Column, ...]
    date_format: str
    account_pattern: re.Pattern[str]
    # Together the groups of these patterns give (start, end).
    period_patterns: tuple[re.Pattern[str], ...]
    period_date_format: str
    newest_first: bool = False
    header_repeated: bool = True
    centred_description: bool = False
    opening_pattern: re.Pattern[str] | None = None
    footer_patterns: tuple[re.Pattern[str], ...] = ()
    summary_marker: re.Pattern[str] | None = None
    opening_row: str | None = None
    totals_row: str | None = None
    closing_row: str | None = None


def pattern(expression: str) -> re.Pattern[str]:
    return re.compile(expression, re.IGNORECASE)


def account_pattern(label: str) -> re.Pattern[str]:
    """Possessive, so a number in an unexpected shape never matches in part."""
    return pattern(rf"{label} *: *((?:[\dX*]++ ?+)++)(?!\S)")


COMMON_FOOTERS = (pattern(r"^page \d+"), pattern(r"^this is (a )?(computer|system)"))
