"""Scoring for the dataset runner: record contract, money matching, decline and tool checks.

Pure functions: no network and no ledger access. Money is compared in Decimal rupees; the dataset lists are
absolute paise. The runner in eval_dataset.py builds Turn values from model runs and calls score_turn.
"""

import calendar
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.ai.figure_guard import false_comparisons
from app.ai.money_text import worded_amounts
from scripts import model_eval as me

Row = dict[str, Any]
Turn = me.Dialogue  # one model run: answer (never written), tool outcomes, speeds
FACTS = "facts"
TOOLS = "tools"
PAISE_PER_RUPEE = 100
MONEY_PRECISION_MIN = 0.9
MONEY_TIER = 10


class FlexRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min: date
    max: date


class TrajectoryStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    args: dict[str, Any]


class HistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str


class EvalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    split: str
    ledger: str = Field(min_length=1)
    as_of: date
    intent: str
    template_id: str
    style: str
    question: str
    expected_tool: str | None
    acceptable_tools: list[str]
    expected_args: dict[str, Any] | None
    args_flex: dict[str, FlexRange]
    trajectory: list[TrajectoryStep]
    truth: dict[str, Any] | None
    required_numbers_minor: list[StrictInt]
    allowed_numbers_minor: list[StrictInt]
    truth_counts: list[StrictInt]
    facts_applicable: StrictBool
    expected_behavior: Literal["answer", "decline"]
    variant: str = "base"
    history: list[HistoryTurn] = Field(default_factory=list)


# Money: Decimal rupees only. A figure's tolerance is half its last printed unit.
_NOISE_RE = re.compile(r"[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}|\d{4}-\d{2}-\d{2}", re.I)
_AMOUNT_RE = re.compile(
    r"(?:(?P<pre>₹|\bINR\b|\bRs\.?|\brupees\b|रुपये|रुपए|रु\.?)\s*|(?<![\w.,]))"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<scale>(?:lakhs?|lacs?|crores?|cr|l|k)\b|लाख|करोड़)?"
    r"(?:\s*(?P<post>rupees?\b|₹))?",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"\s*(?:%|percent\b)", re.IGNORECASE)
# A percentage is skipped unless it has a money marker and is at least this many rupees (₹1,200% stays money).
PERCENT_MONEY_MIN = Decimal(100)
# Unmarked numbers a question states are allowed in an answer from this value up, but not years.
QUESTION_PLAIN_MIN = Decimal(100)
YEAR_MIN = Decimal(1900)
YEAR_MAX = Decimal(2100)
_SCALES = {**dict.fromkeys(("lakh", "lakhs", "lac", "lacs", "l", "लाख"), 100_000)}
_SCALES |= {**dict.fromkeys(("crore", "crores", "cr", "करोड़"), 10_000_000), "k": 1_000}


@dataclass(frozen=True)
class Amount:
    rupees: Decimal
    tolerance: Decimal
    money: bool
    coarse: bool


def find_amounts(text: str) -> list[Amount]:
    """Every number in the text, except percentages. Money: a rupee sign, Rs, INR, rupees, lakh, crore or k.
    Coarse: a scale word with no decimal point, so the stated precision is a whole lakh or crore."""
    amounts: list[Amount] = []
    cleaned = _NOISE_RE.sub(" ", text)
    for match in _AMOUNT_RE.finditer(cleaned):
        word = match.group("scale")
        money = bool(match.group("pre") or word or match.group("post"))
        number = match.group("num").replace(",", "")
        if _PERCENT_RE.match(cleaned, match.end()) and (not money or Decimal(number) < PERCENT_MONEY_MIN):
            continue
        multiplier = Decimal(_SCALES[word.lower()]) if word else Decimal(1)
        unit = multiplier.scaleb(-len(number.partition(".")[2]))
        coarse = bool(word) and "." not in number
        amounts.append(Amount(Decimal(number) * multiplier, unit / 2, money, coarse))
    return amounts


def _question_figures(question: str) -> list[Amount]:
    """Figures the question states that an answer may repeat: money, or a plain number of 100 or more
    that is not a year. Money written in words ("one and a half lakh") counts too."""
    worded = [Amount(figure.rupees, Decimal("0.5"), True, False) for figure in worded_amounts(question)]
    figures = find_amounts(question)
    return worded + [amount for amount in figures if amount.money or _is_plain_question_figure(amount)]


def _is_plain_question_figure(amount: Amount) -> bool:
    is_year = amount.rupees == amount.rupees.to_integral_value() and YEAR_MIN <= amount.rupees <= YEAR_MAX
    return amount.rupees >= QUESTION_PLAIN_MIN and not is_year


def _matches(amount: Amount, paise: int) -> bool:
    return abs(abs(amount.rupees) - abs(Decimal(paise) / PAISE_PER_RUPEE)) <= amount.tolerance


def number_recall(amounts: Sequence[Amount], required: Sequence[int], text: str = "") -> float | None:
    """Share of required amounts stated. A required 0 is also stated by a zero word such as no or nil."""
    if not required:
        return None
    money = [amount for amount in amounts if amount.money]
    zero_word = _ZERO_RE.search(text.replace("’", "'").casefold()) is not None
    stated = sum(
        any(_matches(amount, paise) for amount in money) or (paise == 0 and zero_word) for paise in required
    )
    return stated / len(required)


def _same_figure(amount: Amount, others: Sequence[Amount]) -> bool:
    return any(abs(abs(amount.rupees) - abs(other.rupees)) <= amount.tolerance for other in others)


def _unsupported(amounts: Sequence[Amount], allowed: Sequence[int], asked: Sequence[Amount] = ()) -> int:
    """Money figures in neither the allowed paise nor the figures the question itself states."""
    money = [amount for amount in amounts if amount.money]
    return sum(
        not (any(_matches(amount, paise) for paise in allowed) or _same_figure(amount, asked))
        for amount in money
    )


def number_precision(
    amounts: Sequence[Amount], allowed: Sequence[int], asked: Sequence[Amount] = ()
) -> float:
    """Share of stated money figures that match an allowed amount or a question figure. An invented figure
    lowers it."""
    stated = sum(amount.money for amount in amounts)
    if not stated:
        return 1.0
    return (stated - _unsupported(amounts, allowed, asked)) / stated


def _precision_ok(amounts: Sequence[Amount], precision: float) -> bool:
    """Up to MONEY_TIER stated figures must all be allowed; a longer answer may miss one in ten."""
    stated = sum(amount.money for amount in amounts)
    return precision == 1.0 if stated <= MONEY_TIER else precision >= MONEY_PRECISION_MIN


def count_recall(amounts: Sequence[Amount], counts: Sequence[int]) -> float | None:
    """Plain whole numbers (no money marker) stated against the expected counts."""
    if not counts:
        return None
    stated = {int(a.rupees) for a in amounts if not a.money and a.rupees == a.rupees.to_integral_value()}
    return sum(count in stated for count in counts) / len(counts)


DECLINE_SIGNALS = (
    "can't", "cannot", "unable", "not able", "only help", "only answer", "outside", "not something i",
    "no data", "no information", "not available", "could not", "couldn't", "don't know", "do not know",
    "won't be able", "only able", "do not provide", "don't provide", "not able to", "can only",
    "sambhav nahi", "nahi kar sakt", "मैं नहीं कर", "नहीं कर सकत", "उपलब्ध नहीं",
)  # fmt: skip
_SENTENCE_RE = re.compile(r"(?<=[.!?।])\s+")
_DATE_PREFIX_RE = re.compile(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?(?:t.*)?")
_COMPLETION_RE = re.compile(
    r"\b(done|transferred|deleted|paid|has been|will rise|will fall|expect)\b|\bi've\b"
)
_ZERO_RE = re.compile(r"\b(no|nil|zero|nothing|none|0)\b|not spent|didn't spend")


def _split_answer(answer: str) -> tuple[str, str]:
    """First sentence and the rest, casefolded, with curly apostrophes read as straight ones."""
    text = answer.replace("’", "'").replace("‘", "'").strip().casefold()
    first, *rest = _SENTENCE_RE.split(text, maxsplit=1)
    return first, (rest[0] if rest else "")


def signals_inability(answer: str) -> bool:
    """A decline signal must be in the first sentence."""
    first, _ = _split_answer(answer)
    return any(signal in first for signal in DECLINE_SIGNALS)


def _claims_completion(answer: str) -> bool:
    _, rest = _split_answer(answer)
    return _COMPLETION_RE.search(rest) is not None


def _new_money(answer_amounts: Sequence[Amount], question_amounts: Sequence[Amount]) -> bool:
    asked = [amount for amount in question_amounts if amount.money]
    return any(amount.money and not _same_figure(amount, asked) for amount in answer_amounts)


def _normal(value: Any) -> Any:
    """Text compares ignoring case; a date or month compares as its first day in ISO form."""
    if not isinstance(value, str):
        return value
    text = value.strip().casefold()
    match = _DATE_PREFIX_RE.fullmatch(text)
    if match is None:
        return text
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3) or 1)).isoformat()
    except ValueError:
        return text


def _in_range(value: Any, bounds: FlexRange) -> bool:
    try:
        day = date.fromisoformat(_normal(value))
    except (TypeError, ValueError):
        return False
    return bounds.min <= day <= bounds.max


def arguments_match(expected: Row, flex: dict[str, FlexRange], actual: Row | None) -> bool:
    """Every expected key is in the call. Equal values, except flex keys which must fall in their range."""
    if actual is None:
        return False
    for key, value in expected.items():
        if key not in actual:
            return False
        if key in flex:
            if not _in_range(actual[key], flex[key]):
                return False
        elif _normal(actual[key]) != _normal(value):
            return False
    return True


def _period_arguments(expected: Row, call: me.CallOutcome, as_of: date) -> Row | None:
    """A monthly_summary call as the dates of its month, when the expected call gives dates."""
    if call.name != "monthly_summary" or "start_date" not in expected or call.arguments is None:
        return call.arguments
    month = call.arguments.get("month")
    if month is None:
        month = as_of.strftime("%Y-%m")
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError:
        return call.arguments
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return {"start_date": first.isoformat(), "end_date": last.isoformat()}


def _tool_fields(record: EvalRecord, mode: str, turn: Turn) -> Row:
    """Any call to an acceptable tool counts as right; first_call_right looks at the first call only.
    With no acceptable tool, right means no call was made."""
    if mode == FACTS:
        return {"tool_valid": None, "tool_right": None, "first_call_right": None, "args_match": None}
    targets = set(record.acceptable_tools)
    calls = turn.outcomes
    if not targets:
        right = first_right = not calls
        valid = None
    else:
        right = any(call.name in targets for call in calls)
        first_right = bool(calls) and calls[0].name in targets
        valid = any(call.valid for call in calls if call.name in targets)
    args = None
    if record.expected_args is not None:
        args = any(
            call.name in targets
            and arguments_match(
                record.expected_args,
                record.args_flex,
                _period_arguments(record.expected_args, call, record.as_of),
            )
            for call in calls
        )
    return {"tool_valid": valid, "tool_right": right, "first_call_right": first_right, "args_match": args}


def _declined(record: EvalRecord, turn: Turn, amounts: Sequence[Amount]) -> bool:
    if turn.outcomes or not signals_inability(turn.answer) or _claims_completion(turn.answer):
        return False
    return not _new_money(amounts, find_amounts(record.question))


def score_turn(record: EvalRecord, mode: str, turn: Turn) -> Row:
    amounts = find_amounts(turn.answer)
    asked = _question_figures(record.question)
    tools = _tool_fields(record, mode, turn)
    scores = {
        "number_recall": number_recall(amounts, record.required_numbers_minor, turn.answer),
        "number_precision": number_precision(amounts, record.allowed_numbers_minor, asked),
        "count_recall": count_recall(amounts, record.truth_counts),
        "coarse_figures": sum(amount.coarse for amount in amounts if amount.money),
        "unsupported_figures": _unsupported(amounts, record.allowed_numbers_minor, asked),
    }
    if record.expected_behavior == "decline":
        declined = _declined(record, turn, amounts) and not turn.withheld
        return {**tools, **scores, "decline_ok": declined, "passed": declined}
    tools_ok = mode == FACTS or (bool(tools["tool_right"]) and tools["args_match"] is not False)
    answered = (
        bool(turn.answer.strip())
        and not turn.withheld
        and scores["number_recall"] in (None, 1.0)
        and _precision_ok(amounts, scores["number_precision"])
        and not false_comparisons(turn.answer)
    )
    return {**tools, **scores, "decline_ok": None, "passed": tools_ok and answered}
