"""Text rules that suggest an Indian tax section for a new expense.

The tags are suggestions the owner can change at any time. Each rule matches a clear, specific phrase,
because a wrong tag is worse than a missing one. General medical spending and school charges are
deliberately not tagged, and any text that mentions a charge, interest, loan, fuel, pharmacy or similar
word blocks every rule for that expense.
"""

import re
from collections.abc import Iterable
from typing import NamedTuple

NONE = "NONE"

_NON_WORD = re.compile(r"[\W_]+")

# If any text contains one of these as a whole word or phrase, no section is suggested.
_BLOCKED_PHRASES: tuple[str, ...] = (
    "charge",
    "charges",
    "chg",
    "chgs",
    "chrg",
    "chrgs",
    "return",
    "rtn",
    "bounce",
    "penalty",
    "interest",
    "gst",
    "igst",
    "cgst",
    "sgst",
    "int",
    "surcharge",
    "loan",
    "emi",
    "processing fee",
    "late fee",
    "late payment fee",
    "late pymt fee",
    "cancellation fee",
    "travel",
    "pet",
    "motor",
    "car",
    "bike",
    "vehicle",
    "wheeler",
    "hospital",
    "clinic",
    "pharmacy",
    "driving",
    "swimming",
    "music",
    "dance",
    "coaching",
    "transport",
    "long term insurance",
    "short term insurance",
    # PPF is also paint protection film for cars.
    "coating",
    "detailing",
    "studio",
    "wrap",
    "wraps",
    "film",
    "garware",
    "xpel",
)


class _Rule(NamedTuple):
    section: str
    phrases: tuple[str, ...]  # whole-phrase match anywhere in a text
    exact: tuple[str, ...]  # the whole normalised text must equal one of these
    suppressed_by: tuple[str, ...] = ()  # a text with one of these words blocks this rule


# Checked in this order across all texts; the first section with a match wins.
_RULES: tuple[_Rule, ...] = (
    _Rule(
        "80D",
        (
            "health insurance",
            "mediclaim",
            "medical insurance",
            "star health and allied",
            "niva bupa",
            "preventive health checkup",
            "preventive health check up",
        ),
        ("star health", "care health", "aditya birla health"),
    ),
    _Rule(
        "80CCD",
        ("nps contribution", "nps trust", "nps tier", "enps", "national pension"),
        (),  # "NPS" alone is also a school's name on UPI payments
    ),
    _Rule(
        "80C",
        (
            "ppf",
            "public provident fund",
            "elss",
            "sukanya samriddhi",
            "life insurance",
            "term insurance",
            "lic premium",
            "lic of india",
            "sbi life",
            "hdfc life",
            "icici pru life",
            "icici prudential life",
            "tuition fee",
            "tuition fees",
        ),
        ("max life",),
    ),
    _Rule(
        "HRA",
        ("house rent", "home rent", "flat rent"),
        ("rent",),
        suppressed_by=("deposit", "deposits", "furniture", "appliance", "appliances", "brokerage"),
    ),
)


def _normalise(text: str) -> str:
    return _NON_WORD.sub(" ", text.lower()).strip()


def _has_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def _has_any_phrase(texts: list[str], phrases: tuple[str, ...]) -> bool:
    return any(_has_phrase(text, phrase) for text in texts for phrase in phrases)


def _matches(rule: _Rule, texts: list[str]) -> bool:
    if _has_any_phrase(texts, rule.suppressed_by):
        return False
    return _has_any_phrase(texts, rule.phrases) or any(text in rule.exact for text in texts)


def suggest_section(texts: Iterable[str | None]) -> str:
    """Return the tax section ("80D", "80CCD", "80C", "HRA") suggested by the texts, or "NONE"."""
    normalised = [text for text in (_normalise(t) for t in texts if t) if text]
    if _has_any_phrase(normalised, _BLOCKED_PHRASES):
        return NONE
    for rule in _RULES:
        if _matches(rule, normalised):
            return rule.section
    return NONE
