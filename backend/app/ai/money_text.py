"""Reads rupee amounts out of text: "₹7,26,298.20", "Rs.500", "1.5 lakh", "7 lakh 26 thousand", "do lakh".

The text is model output, so every pattern is bounded and none backtracks over long runs of a character.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from heapq import merge

_THOUSAND, _LAKH, _MILLION, _CRORE = 1_000, 100_000, 1_000_000, 10_000_000
_LONG_SCALES = {
    **dict.fromkeys(("thousand", "hazar", "hazaar", "हज़ार", "हजार"), _THOUSAND),
    **dict.fromkeys(("lakhs", "lakh", "lacs", "lac", "लाख"), _LAKH),
    **dict.fromkeys(("million",), _MILLION),
    **dict.fromkeys(("crores", "crore", "करोड़", "करोड़"), _CRORE),
}
_SCALES = {**_LONG_SCALES, "hundred": 100, "sau": 100, "k": _THOUSAND, "l": _LAKH, "cr": _CRORE}
_HUNDREDS = ("hundred", "sau")
_WORDS = {
    **{"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8},
    **{"nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15},
    **{"sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30},
    **{"forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "ek": 1, "do": 2},
    **{"teen": 3, "char": 4, "chaar": 4, "paanch": 5, "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10},
    **{"bees": 20, "pachas": 50, "dedh": Decimal("1.5"), "dhai": Decimal("2.5")},
    **dict.fromkeys(_HUNDREDS, 100),
}


def _either(words: Iterable[str]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


# \b does not end a word after a Devanagari vowel sign, so word ends are spelled out.
_END = r"(?![\w\u0900-\u097f])"
_DIGITS = r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?"
# After a worded amount ("five lakh rupees 3 times") the word belongs to that amount, not to the next number.
_MARK = (
    r"₹|\bINR|\bRs\.?|(?<!hundred )(?<!thousand )(?<!lakh )(?<!crore )\brupees|"
    r"रुपये|रुपए|रु\.?|रू\.?"
)
_AFTER = r"rupees?|रुपयों|रुपये|रुपए|/-"
# These also stand before a number, so with one behind them they may belong to it instead.
_EITHER_SIDE = r"(?:INR|Rs|₹)(?!\.?[ \t]?\d)\.?"
# Between a mark and its number: spaces, markdown bold, a bracket, a colon or a tilde.
_GAP = r"[ \t*(~:]{0,4}"
_FIGURE_RE = re.compile(
    rf"(?:(?P<mark>{_MARK}){_GAP}(?P<sign>[-\u2212])?{_GAP}|(?<![\w.,])(?<![^\W\d]-))(?P<number>{_DIGITS})"
    rf"(?P<half> and a half)?(?:[ \t]?(?P<scale>{_either(_SCALES)}){_END})?"
    rf"(?:[ \t*]{{0,3}}(?:(?P<after>{_AFTER}|{_EITHER_SIDE}){_END}|(?P<maybe>(?=(?:Rs|INR)\b))))?",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z\u0900-\u097f]+", re.IGNORECASE)
# "and" and "half" are part of an amount in words: "one and a half", "two hundred and fifty".
_JOINING = ("and", "half")
_MAX_WORDS = 6
_RANGE_GAPS = ("-", "\u2013")
_JOIN_RE = re.compile(r",? (?:and |aur )?")
_ABOUT_RE = re.compile(
    r"(?<!\w)(?:about|around|approximately|approx\.?|roughly|close to|lagbhag|takreeban|karib|लगभग|~"
    r"|(?P<over>over)|(?P<under>almost|nearly|just under)) ?$",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"(?<!\d)\d{4}-\d{2}(?:-\d{2})?(?!\d)")
_SPACES = str.maketrans(dict.fromkeys("\u00a0\u2007\u2009\u202f", " "))
_LOOK_BACK = 20
_PLAIN_MIN = 100
_YEARS = range(1900, 2101)
_HALF_RUPEE = Decimal("0.5")
# A rounded amount may differ from the real one by this share at most, and "over" may understate it by more.
_ROUGH_SHARE = Decimal("0.05")
_OVER_SHARE = Decimal("0.25")


@dataclass(frozen=True)
class Figure:
    """An amount as written. It can stand for anything from ``low`` to ``high`` rupees. ``step`` is half the
    last digit shown, so 1.5 lakh can stand for ₹1,49,800. ``is_rough`` means "about", "over" or similar."""

    text: str
    rupees: Decimal
    low: Decimal
    high: Decimal
    step: Decimal
    scale: int
    is_money: bool
    is_marked: bool
    is_rough: bool
    start: int
    end: int

    @property
    def could_be_amount(self) -> bool:
        """A plain number that can be an amount: 100 or more, and not a year."""
        return abs(self.rupees) >= _PLAIN_MIN and self.rupees not in _YEARS


def _figure(
    text: str,
    span: tuple[int, int],
    rupees: Decimal,
    step: Decimal,
    scale: int,
    is_money: bool,
    is_marked: bool,
) -> Figure:
    start, end = span
    size = abs(rupees)
    step = min(step, max(_HALF_RUPEE, size * _ROUGH_SHARE))
    low, high = size - step, size + step
    rough = _ABOUT_RE.search(text[max(0, start - _LOOK_BACK) : start])
    if rough:
        low = size if rough.group("over") else min(low, size * (1 - _ROUGH_SHARE))
        if rough.group("under"):
            high = size
        else:
            high = max(high, size * (1 + (_OVER_SHARE if rough.group("over") else _ROUGH_SHARE)))
    return Figure(
        text[start:end], rupees, low, high, step, scale, is_money, is_marked, bool(rough), start, end
    )


def _in_digits(text: str) -> Iterator[Figure]:
    for match in _FIGURE_RE.finditer(text):
        digits = match.group("number").replace(",", "")
        word = match.group("scale")
        scale = _SCALES[word.lower()] if word else 1
        rupees = (Decimal(digits) + (_HALF_RUPEE if match.group("half") else 0)) * scale
        step = Decimal(scale).scaleb(-len(digits.partition(".")[2])) / 2
        before = text[match.start() - 1] if match.start() else ""
        if match.group("sign") or before in ("-", "\u2212"):
            rupees = -rupees
        is_marked = match.group("mark") is not None
        # "99,999 Rs. 3 bills": the mark may belong to either number, so a large one is checked too.
        maybe = match.group("maybe") is not None and abs(rupees) >= _PLAIN_MIN
        is_money = is_marked or maybe or bool(word or match.group("after"))
        yield _figure(text, match.span(), rupees, step, scale, is_money, is_marked)


def _count(words: list[str]) -> Decimal | None:
    """The number some words stand for, or None when they are not one."""
    if words[-3:] == ["and", "a", "half"]:
        whole = _count(words[:-3]) if words[:-3] else None
        return None if whole is None else whole + _HALF_RUPEE
    if words in (["half"], ["half", "a"]):
        return _HALF_RUPEE
    total = Decimal(0)
    for word in words:
        if word == "half":
            return None
        if word in _HUNDREDS:
            total = max(total, Decimal(1)) * 100
        else:
            total += _WORDS.get(word, 0)
    return total


def worded_amounts(text: str) -> Iterator[Figure]:
    """Amounts written in words. One pass over the words keeps the cost in line with the text."""
    run: list[re.Match[str]] = []
    for token in _TOKEN_RE.finditer(text):
        word = token.group(0).lower()
        if run and text[run[-1].end() : token.start()] not in (" ", "-"):
            run = []
        if word in _WORDS or (word in _JOINING and (run or word == "half")):
            run = [*run[1 - _MAX_WORDS :], token]
            continue
        if run and (word in _LONG_SCALES or word == "rupees"):
            count = _count([item.group(0).lower() for item in run])
            scale = _LONG_SCALES.get(word, 1)
            if count:
                step = Decimal(scale) / 2
                yield _figure(text, (run[0].start(), token.end()), count * scale, step, scale, True, False)
        run = []


def written_amounts(text: str) -> Iterator[Figure]:
    """Every number that could be an amount, in order, with "7 lakh 26 thousand" read as one."""
    text = _DATE_RE.sub(lambda match: "." * len(match.group(0)), text.translate(_SPACES))
    held: Figure | None = None
    for figure in merge(_in_digits(text), worded_amounts(text), key=lambda item: item.start):
        if held is None:
            held = figure
        elif _continues(text, held, figure):
            held = _joined(text, held, figure)
        else:
            yield held
            is_range = held.is_marked and text[held.end : figure.start] in _RANGE_GAPS
            held = replace(figure, is_money=True) if is_range and figure.could_be_amount else figure
    if held is not None:
        yield held


def _continues(text: str, first: Figure, second: Figure) -> bool:
    smaller = 1 < second.scale < first.scale and abs(second.rupees) < first.scale
    return smaller and not second.is_marked and _JOIN_RE.fullmatch(text, first.end, second.start) is not None


def _joined(text: str, first: Figure, second: Figure) -> Figure:
    size = abs(first.rupees) + abs(second.rupees)
    rupees = size if first.rupees >= 0 else -size
    return _figure(text, (first.start, second.end), rupees, second.step, second.scale, True, first.is_marked)
