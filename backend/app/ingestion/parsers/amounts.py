"""Strict amount cells: Indian grouping, exactly two decimals, never floats."""

import re

from app.core.money import to_minor
from app.ingestion.base_parser import StatementParseError
from app.ingestion.csv_parser import MAX_ROW_AMOUNT_MINOR

_NUMBER = r"(?:\d{1,2}(?:,\d{2})*,\d{3}|\d+)\.\d{2}"
_AMOUNT_RE = re.compile(_NUMBER)
_BALANCE_RE = re.compile(rf"(?P<minus>-)?(?P<number>{_NUMBER})(?:\s?(?P<suffix>Dr|Cr)\.?)?", re.IGNORECASE)
_UNUSED = ("", "-")


def _to_paise(number: str, where: str) -> int:
    try:
        value = to_minor(number.replace(",", ""))
    except ValueError as exc:
        raise StatementParseError(f"PDF_BAD_AMOUNT: {where} has an invalid amount") from exc
    if value > MAX_ROW_AMOUNT_MINOR:
        raise StatementParseError(f"PDF_BAD_AMOUNT: {where} has an amount above the supported limit")
    return value


def parse_amount(text: str, where: str) -> int:
    """An unsigned debit or credit cell; empty and "-" are 0."""
    if text in _UNUSED:
        return 0
    if not _AMOUNT_RE.fullmatch(text):
        raise StatementParseError(f"PDF_BAD_AMOUNT: {where} has an invalid amount")
    return _to_paise(text, where)


def parse_balance(text: str, where: str) -> int:
    """A signed balance; "Dr" or a leading minus means overdrawn."""
    match = _BALANCE_RE.fullmatch(text)
    if not match or (match["minus"] and match["suffix"]):
        raise StatementParseError(f"PDF_BAD_AMOUNT: {where} has an invalid balance")
    value = _to_paise(match["number"], where)
    overdrawn = match["minus"] or (match["suffix"] or "").lower() == "dr"
    return -value if overdrawn else value
