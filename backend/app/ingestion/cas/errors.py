"""Refusals of a CAS. A message names at most a scheme and a date: never anything about the owner."""

from datetime import date

from app.ingestion.base_parser import StatementParseError

MAX_NAME_IN_MESSAGE = 120


def refusal(code: str, message: str) -> StatementParseError:
    return StatementParseError(f"{code}: {message}")


def at(scheme: str, on: date) -> str:
    return f"{scheme[:MAX_NAME_IN_MESSAGE]} on {on:%d-%m-%Y}"


def does_not_add_up(scheme: str, on: date) -> StatementParseError:
    return refusal("CAS_DOES_NOT_ADD_UP", f"the figures of {at(scheme, on)} do not add up")


def unknown_line(scheme: str, on: date) -> StatementParseError:
    return refusal("CAS_UNKNOWN_LINE", f"a line of {at(scheme, on)} is of a kind that is not understood")


def unreadable(what: str) -> StatementParseError:
    """``what`` is fixed text from this package, never text from the file."""
    return refusal("CAS_UNREADABLE_LAYOUT", f"the statement is laid out in an unexpected way ({what})")
