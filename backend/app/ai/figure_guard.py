"""Finds rupee figures in an answer that the user's data does not support, and comparisons that are untrue.

A figure is supported when a tool returned it, when it is the difference of two amounts a tool returned,
or when the question itself states it. Anything else was made up or miscalculated by the model.
"""

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations
from typing import Any

PAISE_PER_RUPEE = 100
MINOR_SUFFIX = "_minor"
_SCALES = {
    **dict.fromkeys(("lakh", "lakhs", "lac", "lacs", "लाख"), 100_000),
    **dict.fromkeys(("crore", "crores", "cr", "करोड़"), 10_000_000),
    **dict.fromkeys(("thousand", "hazar", "hazaar", "k"), 1_000),
}
_WORDS = {
    **{"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8},
    **{"nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40},
    **{"fifty": 50, "hundred": 100, "ek": 1, "do": 2, "teen": 3, "paanch": 5, "das": 10},
}
_SCALE = "|".join(sorted(_SCALES, key=len, reverse=True))
_NUMBER = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MONEY_RE = re.compile(
    rf"(?P<mark>₹|\bINR\b|\bRs\b\.?|\brupees\b)?\s*(?<![\w.,-])(?P<number>{_NUMBER})"
    rf"(?:\s*(?P<scale>{_SCALE})\b)?(?P<after>\s*rupees?\b)?",
    re.IGNORECASE,
)
_WORDED_RE = re.compile(
    rf"\b(?P<word>{'|'.join(sorted(_WORDS, key=len, reverse=True))})(?P<half>\s+and\s+a\s+half)?"
    rf"\s+(?P<scale>{_SCALE})\b",
    re.IGNORECASE,
)
_PLAIN_MIN = Decimal(100)
# With more amounts than this, some difference would match almost any figure by chance.
_MAX_AMOUNTS_FOR_DIFFERENCES = 60
# Only the plain form "₹A, which is (well) below ₹B" is judged. Anything less direct is left alone.
_ABOVE = "above|over|more than|greater than|higher than"
_BELOW = "below|under|less than|lower than"
_COMPARISON_RE = re.compile(
    rf"(?P<left>₹\s*(?:{_NUMBER}))[^.₹\n]{{0,25}}?,?\s+(?:which|that)\s+is\s+(?:\w+\s+)?"
    rf"(?P<word>{_ABOVE}|{_BELOW})\s+(?:the\s+|your\s+)?(?P<right>[^.;\n]{{1,40}})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Figure:
    """An amount as written. ``tolerance`` is half the last digit shown, so 1.5 lakh matches ₹1,49,800."""

    text: str
    rupees: Decimal
    tolerance: Decimal
    is_money: bool


def _written_figures(text: str) -> Iterator[Figure]:
    for match in _MONEY_RE.finditer(text):
        digits = match.group("number").replace(",", "")
        scale = Decimal(_SCALES[match.group("scale").lower()]) if match.group("scale") else Decimal(1)
        unit = scale.scaleb(-len(digits.partition(".")[2]))
        is_money = any(match.group(name) for name in ("mark", "scale", "after"))
        yield Figure(match.group(0).strip(), Decimal(digits) * scale, unit / 2, is_money)


def worded_figures(text: str) -> Iterator[Figure]:
    """Amounts written in words, such as "one and a half lakh"."""
    for match in _WORDED_RE.finditer(text):
        count = Decimal(_WORDS[match.group("word").lower()]) + (Decimal("0.5") if match.group("half") else 0)
        rupees = count * _SCALES[match.group("scale").lower()]
        yield Figure(match.group(0), rupees, Decimal("0.5"), True)


def _amounts(value: Any) -> Iterator[int]:
    """Every ``*_minor`` amount in a tool result, at any depth, without its sign."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith(MINOR_SUFFIX) and isinstance(item, int) and not isinstance(item, bool):
                yield abs(item)
            else:
                yield from _amounts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _amounts(item)


def _supported_rupees(results: Iterable[str]) -> list[Decimal]:
    paise = {amount for result in results for amount in _amounts(json.loads(result))}
    if len(paise) <= _MAX_AMOUNTS_FOR_DIFFERENCES:
        paise |= {abs(first - second) for first, second in combinations(paise, 2)}
    return [Decimal(amount) / PAISE_PER_RUPEE for amount in paise]


def unsupported_figures(answer: str, question: str, results: Sequence[str]) -> list[str]:
    """The rupee figures in ``answer`` that neither the tool results nor the question support, as written."""
    asked = [*_written_figures(question), *worded_figures(question)]
    allowed = [figure.rupees for figure in asked if figure.is_money or figure.rupees >= _PLAIN_MIN]
    allowed += _supported_rupees(results)
    return [
        figure.text
        for figure in _written_figures(answer)
        if figure.is_money and not any(abs(figure.rupees - rupees) <= figure.tolerance for rupees in allowed)
    ]


def false_comparisons(answer: str) -> list[str]:
    """Statements such as "₹7,26,298, which is below ₹1,00,000" that the two amounts contradict."""
    wrong: list[str] = []
    for match in _COMPARISON_RE.finditer(answer):
        limits = [*worded_figures(match.group("right")), *_written_figures(match.group("right"))]
        limit = next((figure.rupees for figure in limits if figure.is_money), None)
        if limit is None or re.search(r"\bnot\s+$", answer[: match.start("word")], re.IGNORECASE):
            continue
        amount = next(_written_figures(match.group("left"))).rupees
        says_above = re.fullmatch(_ABOVE, match.group("word"), re.IGNORECASE) is not None
        if (amount > limit) != says_above and amount != limit:
            wrong.append(match.group(0).strip())
    return wrong


def correction_request(answer: str, question: str, results: Sequence[str]) -> str | None:
    """What to ask the model to fix in its answer, or None when nothing wrong was found."""
    problems = [
        f"{figure} is not in the tool results" for figure in unsupported_figures(answer, question, results)
    ]
    problems += [f'"{claim}" is not true' for claim in false_comparisons(answer)]
    if not problems:
        return None
    return (
        f"That answer has a mistake: {'; '.join(problems)}. Answer the question again. Use only amounts "
        "written in the tool results, and leave out any amount you worked out yourself."
    )
