"""Checks an answer's rupee figures against the user's data.

A figure is supported when a tool returned it, when it is the difference of two comparable amounts, or when
it repeats a limit the person named. Anything else was made up or miscalculated by the model. Direct
comparisons ("₹A, which is below ₹B") are checked as well.

Every step here runs on model output, so its cost must stay in line with the length of the text.
"""

import json
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import combinations, islice
from typing import Any

from app.ai.money_text import Figure, written_amounts
from app.mcp.display import format_rupees

PAISE_PER_RUPEE = 100
MINOR_SUFFIX = "_minor"
# An answer with more amounts than this is refused unchecked, which also bounds the work done here.
MAX_FIGURES = 200
_MAX_COMPARABLE = 40
# With many differences to match, a figure given only to the rupee would match one of them by chance.
_MAX_LOOSE_DIFFERENCES = 100
_MAX_LIMITS = 5
_SLIP_SHARE = Decimal("0.01")
_RUPEE_STEP = Decimal("0.5")
_PAISA_STEP = Decimal("0.005")

_SIGNED_KEY_RE = re.compile(r"balance|net|saving|surplus", re.IGNORECASE)
_OWED_RE = re.compile(
    r"\b(?:ow(?:e|ed|es|ing)|outstanding|debts?|dues?|overdrawn|overspent|deficit|liabilit(?:y|ies)|negative|"
    r"minus|loans?|card|short(?:fall)?|in the red|more than you (?:earn|made|make)\w*|"
    r"bakaya|karz|udhaar|ghata|nuksaan)\b|बकाया|कर्ज|उधार|घाटा",
    re.IGNORECASE,
)
# A limit is named right after one of these ("below ₹50,000") or right before one ("₹50,000 se zyada").
_BEFORE_LIMIT_RE = re.compile(
    r"\b(?:above|below|over|under|than|limit|budget|target|goal|cross\w*|exceed\w*|reach\w*|hit|at least|"
    r"at most|within|afford|not|cannot (?:\w+ ){0,2}(?:spend|pay|cover|buy)|vs|versus|against)\b|"
    r"n['\u2019]t\b|\d (?:out )?of (?:your |the |a )?$",
    re.IGNORECASE,
)
_AFTER_LIMIT_RE = re.compile(
    r"\b(?:limit|budget|target|goal|mark|(?:but|or) (?:less|more)|"
    r"se (?:zyada|jyada|kam|upar|neeche)|paar|cross)\b|"
    r"से (?:ज़्यादा|ज्यादा|कम|ऊपर|नीचे)|पार",
    re.IGNORECASE,
)
_LIMIT_REACH = 30
_CONTEXT = 200
CUT_SHORT_NOTE = "The list is longer, but my answer was cut short here."
_MIN_LIST_LINES = 3
LEFT_OUT_NOTE = "I left out a figure that I could not confirm."
_VERDICT_RE = re.compile(
    r"(?:yes|no|not|haan|han|ji|nahi|nahin|bilkul|you (?:did|have|are|were) not|you \w+n['\u2019]t)\b|"
    r"हाँ|हां|नहीं|जी",
    re.IGNORECASE,
)
_POINTS_BACK_RE = re.compile(
    r"(?:so|thus|hence|therefore|that|this(?! month| year| week)|these|those|which|it|they|both|"
    r"isliye|yeh|ye|yani|iska|iske|isse|isme|dono)\b|इसलिए|यह|ये|इस",
    re.IGNORECASE,
)
# A sentence ends after a digit, a bracket or a word of three letters, so "Dr. Rao" and "1. Food" stay whole.
_PROSE_BREAK_RE = re.compile(r"(?:(?<=\d\d[.])|(?<=[)%][.])|(?<=[^\W\d]{3}[.!?])|(?<=।))\s+(?=[^\W\d_a-z])")
_SENTENCE_END_RE = re.compile(r"[.!?।](?=\s)|\n")
_TOTAL_WORDS = r"(?:total|kul|overall|altogether|sum)\b|कुल"
_TOTAL_RE = re.compile(_TOTAL_WORDS, re.IGNORECASE)
_TOTAL_LINE_RE = re.compile(rf"[\W_]{{0,6}}(?:(?:grand|your|aapka|the) )?(?:{_TOTAL_WORDS})", re.IGNORECASE)

_CHANGE_RE = re.compile(
    r"\b(?:more|less|higher|lower|up|down|increas\w*|decreas\w*|rise|rose|fell|drop\w*|difference|"
    r"zyada|jyada|kam|badh\w*|ghat\w*)\b|ज़्यादा|ज्यादा|कम|बढ़",
    re.IGNORECASE,
)

# What is left after one amount is taken from another.
_REMAINDER_RE = re.compile(
    r"\b(?:leaving|leaves|left|remain(?:s|ing|der)?|bach(?:a|e|i|ta|te|ti|ega|egi|enge)|baaki|baki)\b|"
    r"(?:बाकी|बचा|बचे|बची)(?![\w\u0900-\u097f])",
    re.IGNORECASE,
)
# The amount that something was taken from, and words that say it is itself the amount taken.
_WHOLE_RE = re.compile(r"\b(?:budgets?|limit|income|earn\w*|salary|balance|cash|kama\w*)\b", re.IGNORECASE)
_TAKEN_RE = re.compile(r"\b(?:spen[dt]\w*|expenses?|paid|kharch\w*|used|owe\w*|bills?)\b", re.IGNORECASE)
# A written sum is not checked when it is part of a longer calculation or adds unlike amounts.
_CALCULATION_BEFORE_RE = re.compile(
    r"(?:[+=/\u00d7\u00f7]|\d|\d[ \t]*x|[\d)][ \t]*[-\u2212\u2013]|"
    r"\b(?:minus|plus|less|times|into))[ \t*(]*$",
    re.IGNORECASE,
)
_CALCULATION_AFTER_RE = re.compile(r"[ \t]*[-+x*/\u00d7\u00f7\u2212][ \t]*(?:₹|Rs|\d)", re.IGNORECASE)
_UNLIKE_RE = re.compile(
    r"\b(?:budget|limit|income|earned|balance|net|saved|savings|refund\w*)\b", re.IGNORECASE
)
_COMPARE_RE = re.compile(r"\b(?:compar\w*|vs|versus|change\w*|than|mukable|tulna)\b", re.IGNORECASE)
# A judgement such as "you are over budget" may rest on a figure in another sentence.
_JUDGEMENT_RE = re.compile(
    r"\b(?:over|under|within|exceed\w*|cross\w*|limits?|budgets?|control|enough|afford|paar)\b", re.IGNORECASE
)
_PERIOD_RE = re.compile(
    r"\b(?:(?:this|last|is|pichle) (?:month|year|week|mahine|saal|hafte)|today|yesterday|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)\b",
    re.IGNORECASE,
)
# Lines that must not be added up: a sum with one of them in it is not a total.
_NOT_ADDED_RE = re.compile(r"\b(?:total|budget|limit|income|balance|net|saved|savings)\b|कुल", re.IGNORECASE)

_ABOVE = r"above|over|more than|greater than|higher than"
_BELOW = r"below|under|less than|lower than"
_IS_RE = re.compile(
    rf",? (?:which|that) is (?!not )(?:\w+ )?(?P<word>{_ABOVE}|{_BELOW}) (?:the |your )?", re.IGNORECASE
)
_DELTA_RE = re.compile(rf" ?(?:{_ABOVE}|{_BELOW}|more|less|higher|lower)\b", re.IGNORECASE)


def _holds(amounts: Sequence[int], figure: Figure) -> bool:
    """Whether a sorted list of paise has an amount the figure can stand for."""
    index = bisect_left(amounts, figure.low * PAISE_PER_RUPEE)
    return index < len(amounts) and amounts[index] <= figure.high * PAISE_PER_RUPEE


@dataclass(frozen=True)
class Evidence:
    """What an answer may quote. Amounts are sorted paise without sign; ``negative`` holds balances and
    savings that are below zero. ``limits`` are rupees the conversation states."""

    amounts: tuple[int, ...] = ()
    negative: tuple[int, ...] = ()
    differences: tuple[int, ...] = ()
    limits: tuple[Decimal, ...] = ()
    asks_total: bool = False
    asks_change: bool = False
    asks_judgement: bool = False
    periods: frozenset[str] = frozenset()
    looked_up: bool = False

    def reported(self, figure: Figure, owed: bool) -> bool:
        """The figure is zero, or comes from a tool result directly or as a difference."""
        if figure.rupees == 0 or _holds(self.amounts, figure):
            return True
        if _holds(self.negative, figure):
            return figure.rupees < 0 or owed
        loose = len(self.differences) <= _MAX_LOOSE_DIFFERENCES
        size = abs(figure.rupees)
        exact = replace(figure, low=size - figure.step, high=size + figure.step)
        return figure.step <= (_RUPEE_STEP if loose else _PAISA_STEP) and _holds(self.differences, exact)

    def stated(self, figure: Figure) -> bool:
        return any(figure.low <= limit <= figure.high for limit in self.limits)


@dataclass
class _Amounts:
    """Amounts gathered from tool results, grouped so that only comparable ones are subtracted."""

    positive: set[int]
    negative: set[int]
    by_key: defaultdict[str, set[int]]
    differences: set[int]

    def add(self, value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                self.add(item)
        elif isinstance(value, dict):
            own: list[int] = []
            for key, item in value.items():
                if key.endswith(MINOR_SUFFIX) and isinstance(item, int) and not isinstance(item, bool):
                    own.append(item)
                    self.by_key[key].add(item)
                    below_zero = item < 0 and _SIGNED_KEY_RE.search(key) is not None
                    (self.negative if below_zero else self.positive).add(abs(item))
                else:
                    self.add(item)
            self._subtract(own)

    def _subtract(self, values: Iterable[int]) -> None:
        self.differences.update(abs(abs(a) - abs(b)) for a, b in combinations(values, 2))

    def evidence(self, limits: Sequence[Decimal], asked: Sequence[Decimal]) -> Evidence:
        for values in self.by_key.values():
            if len(values) <= _MAX_COMPARABLE:
                self._subtract(values)
        for limit in asked[:_MAX_LIMITS]:
            paise = int(limit * PAISE_PER_RUPEE)
            self.differences.update(abs(amount - paise) for amount in self.positive | self.negative if amount)
        return Evidence(
            tuple(sorted(self.positive)),
            tuple(sorted(self.negative - self.positive)),
            tuple(sorted(self.differences)),
            tuple(limits),
        )


def collect_evidence(question: str, earlier: Iterable[str], results: Iterable[str]) -> Evidence:
    """``results`` are tool results as the model saw them. ``earlier`` are the chat's previous messages, of
    which only amounts marked as money count."""
    asked = [abs(item.rupees) for item in _figures(question) if item.is_money or item.could_be_amount]
    said = [abs(item.rupees) for text in earlier for item in _figures(text) if item.is_money]
    amounts = _Amounts(set(), set(), defaultdict(set), set())
    seen = [json.loads(result) for result in results]
    for result in seen:
        amounts.add(result)
    return replace(
        amounts.evidence([*asked, *said], asked),
        asks_total=_TOTAL_RE.search(question) is not None,
        asks_change=_CHANGE_RE.search(question) is not None or _COMPARE_RE.search(question) is not None,
        asks_judgement=_JUDGEMENT_RE.search(question) is not None,
        periods=_periods(question),
        looked_up=bool(seen),
    )


def _periods(text: str) -> frozenset[str]:
    return frozenset(match.group(0).casefold() for match in _PERIOD_RE.finditer(text))


def _figures(text: str) -> list[Figure]:
    return list(islice(written_amounts(text), MAX_FIGURES + 1))


def _money(text: str) -> list[Figure]:
    return [figure for figure in _figures(text) if figure.is_money]


def unsupported_figures(answer: str, evidence: Evidence) -> list[Figure]:
    """The rupee figures in ``answer`` that the evidence does not support.

    An amount from the conversation is the person's limit, not their data. Once something was looked up, it
    needs a comparing word next to it. A balance below zero must be described as one near the figure.
    """
    ends = [match.end() for match in _SENTENCE_END_RE.finditer(answer)]
    wrong: list[Figure] = []
    previous_end = 0
    figures = _money(answer)
    for position, figure in enumerate(figures):
        index = bisect_right(ends, figure.start)
        sentence_start = ends[index - 1] if index else 0
        sentence_end = ends[index] if index < len(ends) else len(answer)
        # A heading such as "Credit card:" can stand on the line above its figure.
        start = max(min(sentence_start, previous_end), figure.start - _CONTEXT)
        owed = _OWED_RE.search(answer, start, min(sentence_end, figure.end + _CONTEXT)) is not None
        is_limit = evidence.stated(figure) and (not evidence.looked_up or _beside_limit_word(answer, figure))
        is_known = is_limit or evidence.reported(figure, owed)
        if not is_known and not _is_written_sum(answer, figures[: position + 1], evidence):
            wrong.append(figure)
        previous_end = figure.end
    return wrong


def _is_written_sum(answer: str, figures: Sequence[Figure], evidence: Evidence) -> bool:
    """The last figure is the exact sum of the ones added up right before it, as in "₹10 + ₹5 = ₹15".
    Every part must be a looked-up amount to the paisa, since a rounded part gives a wrong sum."""
    *before, total = figures
    parts: list[Figure] = []
    sign, right = "=", total
    for part in reversed(before):
        if answer[part.end : right.start].strip() != sign:
            break
        parts.append(part)
        sign, right = "+", part
    if len(parts) < 2 or sum(part.rupees for part in parts) != total.rupees:
        return False
    line_start = answer.rfind("\n", 0, right.start) + 1
    lead = answer[max(line_start, right.start - _CONTEXT) : right.start]
    if _CALCULATION_BEFORE_RE.search(lead) or _UNLIKE_RE.search(lead):
        return False
    if _CALCULATION_AFTER_RE.match(answer, total.end):
        return False
    return all(not part.is_rough and _is_exact(evidence.amounts, part) for part in parts)


def _is_exact(amounts: Sequence[int], figure: Figure) -> bool:
    paise = figure.rupees * PAISE_PER_RUPEE
    index = bisect_left(amounts, paise)
    return index < len(amounts) and amounts[index] == paise


def _beside_limit_word(answer: str, figure: Figure) -> bool:
    before = answer[max(0, figure.start - _LIMIT_REACH) : figure.start]
    after = answer[figure.end : figure.end + _LIMIT_REACH]
    return _BEFORE_LIMIT_RE.search(before) is not None or _AFTER_LIMIT_RE.search(after) is not None


def false_comparisons(answer: str) -> list[str]:
    """What is really true, for each statement such as "₹7,26,298, which is below ₹1,00,000" that is not."""
    figures = _money(answer)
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


def without_wrong_total(answer: str, evidence: Evidence) -> str | None:
    """The answer without its last line, when that is a total the model added up wrongly and everything
    above it is supported. A total that is the exact sum of the lines above stays. None when the answer
    cannot be repaired this way."""
    above, _, last = answer.rstrip().rpartition("\n")
    too_long = len(_figures(answer)) > MAX_FIGURES
    if too_long or evidence.asks_total or _TOTAL_LINE_RE.match(last) is None:
        return None
    wrong = unsupported_figures(last, evidence)
    if len(wrong) != len(_money(last)) or not _money(above) or unsupported_figures(above, evidence):
        return None
    listed = [figure.rupees for figure in _money(above)]
    may_add = len(listed) > 1 and _NOT_ADDED_RE.search(above) is None
    is_sum = may_add and len(wrong) == 1 and abs(wrong[0].rupees) == sum(map(abs, listed))
    return answer if is_sum else above.rstrip()


def without_cut_off_line(answer: str, evidence: Evidence) -> str | None:
    """A list without its unfinished last line, and a note that says so. This is only for an answer that the
    model had no room to finish. None unless everything above that line is supported."""
    above = answer.rstrip().rpartition("\n")[0].rstrip()
    if (
        len(_figures(answer)) > MAX_FIGURES
        or unsupported_figures(above, evidence)
        or false_comparisons(above)
    ):
        return None
    if sum(1 for line in above.splitlines() if _money(line)) < _MIN_LIST_LINES:
        return None
    return f"{above}\n\n{CUT_SHORT_NOTE}"


def without_wrong_comparison(answer: str, evidence: Evidence) -> str | None:
    """The answer without a side sentence that compares with a wrong figure, and a note that says so.

    None unless the rest clearly stands alone. The question asked for no comparison or judgement, and the
    sentence that goes is not about the period it named. Every sentence kept has its own looked-up amount,
    makes no judgement and does not point back at another sentence.
    """
    text = answer.strip()
    asks_more = evidence.asks_change or evidence.asks_judgement
    if "\n" in text or asks_more or _VERDICT_RE.match(text) or false_comparisons(text):
        return None
    wrong = {figure.start for figure in unsupported_figures(text, evidence)}
    figures = _money(text)
    if not wrong or len(figures) > MAX_FIGURES:
        return None
    starts = [0, *(match.end() for match in _PROSE_BREAK_RE.finditer(text)), len(text)]
    kept: list[str] = []
    for start, end in zip(starts, starts[1:], strict=False):
        sentence = text[start:end].strip()
        inside = [figure for figure in figures if start <= figure.start < end]
        if any(figure.start in wrong for figure in inside):
            is_comparison = _CHANGE_RE.search(sentence) is not None
            if not kept or not is_comparison or evidence.periods & _periods(sentence):
                return None
            continue
        has_amount = any(evidence.reported(figure, True) for figure in inside)
        if not has_amount or _POINTS_BACK_RE.match(sentence) or _JUDGEMENT_RE.search(sentence):
            return None
        kept.append(sentence)
    return " ".join([*kept, LEFT_OUT_NOTE])


def drops_the_amounts(answer: str, evidence: Evidence) -> bool:
    """The answer names no amount although the lookups returned some."""
    return bool(evidence.amounts or evidence.negative) and not _money(answer)


def with_exact_differences(answer: str, evidence: Evidence) -> str:
    """The answer with a slip in subtraction put right. This applies only when the answer quotes exactly two
    looked-up amounts and one wrong figure, said to be the change, that is a slip away from their difference.
    With more amounts the wrong figure could belong to another pair, so it is left for the retry."""
    wrong = unsupported_figures(answer, evidence)
    known = {abs(item.rupees) for item in _money(answer)} - {abs(item.rupees) for item in wrong}
    if len(known) != 2 or len({abs(item.rupees) for item in wrong}) != 1:
        return answer
    if not all(item.is_marked and _is_change(answer, item, max(known)) for item in wrong):
        return answer
    gap = abs(max(known) - min(known))
    if not _is_slip(abs(wrong[0].rupees), gap):
        return answer
    exact = format_rupees(int(gap * PAISE_PER_RUPEE))
    for figure in reversed(wrong):
        answer = answer[: figure.start] + exact + answer[figure.end :]
    return answer


def _is_change(answer: str, figure: Figure, larger: Decimal) -> bool:
    """The figure is said to be a change, or what is left of ``larger``."""
    before = answer[max(0, figure.start - _LIMIT_REACH) : figure.start]
    after = answer[figure.end : figure.end + _LIMIT_REACH]
    if _CHANGE_RE.search(before) or _CHANGE_RE.search(after):
        return True
    is_left = _REMAINDER_RE.search(before) is not None or _REMAINDER_RE.search(after) is not None
    return is_left and _TOTAL_RE.search(before[-_LIMIT_REACH // 2 :]) is None and _is_whole(answer, larger)


def _is_whole(answer: str, rupees: Decimal) -> bool:
    """The amount is introduced as a budget or income, and not as money spent: after overspending, the
    difference is a shortfall and nothing is left."""
    previous_end = 0
    for figure in _money(answer):
        if abs(figure.rupees) == rupees:
            lead = answer[previous_end : figure.start]
            return _WHOLE_RE.search(lead) is not None and _TAKEN_RE.search(lead) is None
        previous_end = figure.end
    return False


def _is_slip(written: Decimal, exact: Decimal) -> bool:
    """Within 1%, or one digit wrong."""
    if not exact:
        return False
    if abs(written - exact) <= exact * _SLIP_SHARE:
        return True
    first, second = f"{written:.2f}", f"{exact:.2f}"
    return len(first) == len(second) and sum(a != b for a, b in zip(first, second, strict=True)) == 1


def correction_request(answer: str, evidence: Evidence) -> str | None:
    """What to ask the model to fix in its answer, or None when nothing wrong was found."""
    if len(_figures(answer)) > MAX_FIGURES:
        return "That answer is too long. Answer the question again in a few lines."
    problems = [_problem(figure, evidence) for figure in unsupported_figures(answer, evidence)]
    problems += [f"in fact {truth}" for truth in false_comparisons(answer)]
    if not problems:
        return None
    return (
        f"That answer has a mistake: {'; '.join(problems)}. Answer the question again with the "
        "exact amounts from the tool results in their place."
    )


def _problem(figure: Figure, evidence: Evidence) -> str:
    if _holds(evidence.negative, figure):
        return f"{figure.text} is below zero in the tool results"
    return f"{figure.text} is not in the tool results"
