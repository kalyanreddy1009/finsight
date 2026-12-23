"""Text rules that suggest an Indian tax section for a new expense.

The tags are suggestions the owner can change at any time. Each rule matches a specific phrase, because
a wrong tag is worse than a missing one. General medical spending (pharmacy, hospital bills) is deliberately
not tagged: it is only deductible under 80D when it is a preventive checkup or an insurance premium.
"""

import re
from collections.abc import Iterable

NONE = "NONE"

_NON_WORD = re.compile(r"[\W_]+")

# Checked in this order across all texts; the first section with a match wins.
_PHRASE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "80D",
        (
            "health insurance",
            "mediclaim",
            "medical insurance",
            "star health",
            "niva bupa",
            "care health",
            "aditya birla health",
            "preventive health checkup",
            "preventive health check up",
        ),
    ),
    ("80CCD", ("nps", "national pension")),
    (
        "80C",
        (
            "ppf",
            "public provident fund",
            "elss",
            "tax saver",
            "sukanya samriddhi",
            "life insurance",
            "term insurance",
            "lic premium",
            "lic of india",
            "sbi life",
            "hdfc life",
            "max life",
            "icici pru life",
            "icici prudential life",
            "tuition fee",
            "tuition fees",
            "school fee",
            "school fees",
        ),
    ),
    (
        "HRA",
        ("house rent", "home rent", "flat rent", "room rent", "monthly rent"),
    ),
)

# A text that is exactly "rent" (for example a category named Rent) is HRA; "car rent" is not.
_EXACT_RENT = "rent"


def _normalise(text: str) -> str:
    return _NON_WORD.sub(" ", text.lower()).strip()


def _has_phrase(normalised: str, phrase: str) -> bool:
    return f" {phrase} " in f" {normalised} "


def suggest_section(texts: Iterable[str | None]) -> str:
    """Return the tax section ("80D", "80CCD", "80C", "HRA") suggested by the texts, or "NONE"."""
    normalised = [text for text in (_normalise(t) for t in texts if t) if text]
    for section, phrases in _PHRASE_RULES:
        if any(_has_phrase(text, phrase) for text in normalised for phrase in phrases):
            return section
    if _EXACT_RENT in normalised:
        return "HRA"
    return NONE
