"""Checks an answer's rupee figures against the user's data.

A figure is supported when a tool returned it, when it is the difference of two amounts a tool returned,
or when the conversation already states it. Anything else was made up or miscalculated by the model.
Direct comparisons ("₹A, which is below ₹B") are checked as well.

Every pattern here runs on model output, so none may backtrack over long runs of the same character.
"""

import json
import re
from bisect import bisect_left
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

PAISE_PER_RUPEE = 100
MINOR_SUFFIX = "_minor"
_THOUSAND, _LAKH, _CRORE = 1_000, 100_000, 10_000_000
_SCALES = {
    **dict.fromkeys(("thousand", "hazar", "hazaar", "k", "हज़ार", "हजार"), _THOUSAND),
    **dict.fromkeys(("lakhs", "lakh", "lacs", "lac", "l", "लाख"), _LAKH),
    **dict.fromkeys(("crores", "crore", "cr", "करोड़", "करोड़"), _CRORE),
}
_WORDS = {
    **{"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8},
    **{"nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "forty": 40},
    **{"fifty": 50, "hundred": 100, "ek": 1, "do": 2, "teen": 3, "paanch": 5, "das": 10},
}


def _either(words: Iterable[str]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


# \b does not end a word after a Devanagari vowel sign, so word ends are spelled out.
_END = r"(?![\w\u0900-\u097f])"
_SCALE = _either(_SCALES)
_DIGITS = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_MARK = r"₹|\bINR|\bRs\.?|\brupees|रुपये|रुपए|रु\.?"
_AFTER = r"rupees?|रुपये|रुपए|₹"
_FIGURE = (
    rf"(?:(?P<mark>{_MARK})[ \t]?(?P<sign>[-\u2212])?|(?<![\w.,-]))(?P<number>{_DIGITS})"
    rf"(?:[ \t]?(?P<scale>{_SCALE}){_END})?(?:[ \t]?(?P<after>{_AFTER}){_END})?"
)
_FIGURE_RE = re.compile(_FIGURE, re.IGNORECASE)
_WORDED_RE = re.compile(
    rf"\b(?P<word>{_either(_WORDS)})(?P<half> and a half)? (?P<scale>{_SCALE}){_END}", re.IGNORECASE
)
_ABOUT_RE = re.compile(
    r"(?:about|around|approximately|roughly|nearly|over|almost|lagbhag|karib|लगभग|~) ?$", re.IGNORECASE
)
_DATE_RE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")
_PLAIN_MIN = Decimal(100)
_YEARS = range(1900, 2101)
# Differences are only accepted for figures given to the rupee or finer; a rounded one would match too much.
_EXACT = Decimal("0.5")

_ABOVE = r"above|over|more than|greater than|higher than"
_BELOW = r"below|under|less than|lower than"
_IS_RE = re.compile(
    rf",? (?:which|that) is (?!not )(?:\w+ )?(?P<word>{_ABOVE}|{_BELOW}) (?:the |your )?", re.IGNORECASE
)
_DELTA_RE = re.compile(rf" ?(?:{_ABOVE}|{_BELOW}|more|less|higher|lower)\b", re.IGNORECASE)
_VERDICT_RE = re.compile(r"(?:yes|no|haan|han|nahi|nahin|हाँ|हां|नहीं)" + _END, re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?।])\s|\n")


@dataclass(frozen=True)
class Figure:
    """An amount as written. ``tolerance`` is half the last digit shown, so 1.5 lakh matches ₹1,49,800."""

    text: str
    rupees: Decimal
    tolerance: Decimal
    is_money: bool
    start: int
    end: int


def _round_unit(digits: str, scale: int) -> Decimal:
    """The size of the last digit that is not a trailing zero: 1000 for 7,26,000."""
    whole, _, fraction = digits.partition(".")
    if fraction:
        return Decimal(scale).scaleb(-len(fraction))
    zeros = len(whole) - len(whole.rstrip("0"))
    return Decimal(scale) * 10 ** min(zeros, max(len(whole) - 1, 0))


def written_figures(text: str) -> Iterator[Figure]:
    for match in _FIGURE_RE.finditer(text):
        digits = match.group("number").replace(",", "")
        word = match.group("scale")
        scale = _SCALES[word.lower()] if word else 1
        tolerance = Decimal(scale).scaleb(-len(digits.partition(".")[2])) / 2
        if _ABOUT_RE.search(text[max(0, match.start() - 16) : match.start()]):
            tolerance = max(tolerance, _round_unit(digits, scale))
        rupees = Decimal(digits) * scale
        if match.group("sign") or text[: match.start()][-1:] in ("-", "\u2212"):
            rupees = -rupees
        is_money = bool(match.group("mark") or word or match.group("after"))
        yield Figure(match.group(0), rupees, tolerance, is_money, match.start(), match.end())


def worded_figures(text: str) -> Iterator[Figure]:
    """Amounts written in words, such as "one and a half lakh"."""
    for match in _WORDED_RE.finditer(text):
        count = Decimal(_WORDS[match.group("word").lower()]) + (Decimal("0.5") if match.group("half") else 0)
        rupees = count * _SCALES[match.group("scale").lower()]
        yield Figure(match.group(0), rupees, _EXACT, True, match.start(), match.end())


def _figures(text: str) -> list[Figure]:
    return [*written_figures(text), *worded_figures(text)]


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


@dataclass(frozen=True)
class Evidence:
    """What an answer may quote: amounts from the tools in sorted paise, and rupees already stated."""

    paise: tuple[int, ...]
    stated: tuple[Decimal, ...]

    def supports(self, figure: Figure) -> bool:
        rupees = abs(figure.rupees)
        if rupees == 0 or any(abs(rupees - known) <= figure.tolerance for known in self.stated):
            return True
        target, tolerance = rupees * PAISE_PER_RUPEE, figure.tolerance * PAISE_PER_RUPEE
        if self._has(target, tolerance):
            return True
        return figure.tolerance <= _EXACT and any(self._has(low + target, tolerance) for low in self.paise)

    def _has(self, target: Decimal, tolerance: Decimal) -> bool:
        index = bisect_left(self.paise, target - tolerance)
        return index < len(self.paise) and self.paise[index] <= target + tolerance


def _is_limit(figure: Figure) -> bool:
    """A plain number in a question that can be an amount: 100 or more, and not a year."""
    return abs(figure.rupees) >= _PLAIN_MIN and figure.rupees not in _YEARS


def collect_evidence(question: str, earlier: Iterable[str], results: Iterable[str]) -> Evidence:
    """``results`` are tool results as the model saw them. ``earlier`` are the chat's previous messages, of
    which only amounts marked as money count."""
    asked = _figures(_DATE_RE.sub(" ", question))
    stated = [abs(figure.rupees) for figure in asked if figure.is_money or _is_limit(figure)]
    stated += [abs(figure.rupees) for text in earlier for figure in _figures(text) if figure.is_money]
    paise = {amount for result in results for amount in _amounts(json.loads(result))}
    return Evidence(tuple(sorted(paise)), tuple(stated))


def unsupported_figures(answer: str, evidence: Evidence) -> list[Figure]:
    """The rupee figures in ``answer`` that the evidence does not support."""
    return [figure for figure in _figures(answer) if figure.is_money and not evidence.supports(figure)]


def false_comparisons(answer: str) -> list[str]:
    """What is really true, for each statement such as "₹7,26,298, which is below ₹1,00,000" that is not."""
    figures = sorted((figure for figure in _figures(answer) if figure.is_money), key=lambda item: item.start)
    starts = {figure.start: figure for figure in figures}
    truths: list[str] = []
    for left in figures:
        link = _IS_RE.match(answer, left.end)
        right = starts.get(link.end()) if link else None
        if link is None or right is None or _DELTA_RE.match(answer, right.end):
            continue
        says_above = re.fullmatch(_ABOVE, link.group("word"), re.IGNORECASE) is not None
        if left.rupees != right.rupees and (left.rupees > right.rupees) != says_above:
            truths.append(f"{left.text} is {'below' if says_above else 'above'} {right.text}")
    return truths


def without_unsupported(answer: str, evidence: Evidence) -> str | None:
    """The answer without the lines or sentences that hold unsupported figures, or None when it cannot
    stand without them: it opens with a yes or no, or no supported figure is left."""
    if _VERDICT_RE.match(answer.lstrip()):
        return None
    lines: list[str] = []
    for line in answer.split("\n"):
        kept = [part for part in _SENTENCE_RE.split(line) if not unsupported_figures(part, evidence)]
        if kept or not line:
            lines.append(" ".join(kept))
    trimmed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if not any(figure.is_money for figure in _figures(trimmed)):
        return None
    return None if unsupported_figures(trimmed, evidence) else trimmed


def correction_request(answer: str, evidence: Evidence) -> str | None:
    """What to ask the model to fix in its answer, or None when nothing wrong was found."""
    unsupported = unsupported_figures(answer, evidence)
    problems = [f"{figure.text} is not in the tool results" for figure in unsupported]
    problems += [f"in fact {truth}" for truth in false_comparisons(answer)]
    if not problems:
        return None
    return (
        f"That answer has a mistake: {'; '.join(problems)}. Look the figures up again and answer the "
        "question again. Use only amounts written in the tool results."
    )
