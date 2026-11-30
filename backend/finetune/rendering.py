"""Turns a template and a sampled scenario into question text, choosing a surface form for each slot."""

import random
from datetime import date
from string import Formatter

from finetune.ledger_factory import LedgerInfo
from finetune.months import MONTH_ABBREVIATIONS, MONTH_NAMES, parse_key, shift_month
from finetune.phrasings import Template

# Which scenario keys each placeholder reads. Intents must sample every key their templates use.
SLOT_SOURCES: dict[str, tuple[str, ...]] = {
    "when": ("month",),
    "when_hi": ("month",),
    "category": ("category",),
    "merchant": ("merchant",),
    "account": ("account",),
    "bill": ("bill",),
    "n": ("n",),
    "range": ("n",),
    "amount": ("amount_minor",),
    "query": ("query",),
    "fy": ("fy_kind", "fy_label"),
}
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 10: "ten", 15: "fifteen"}
LOWERCASE_STYLES = frozenset({"casual", "short", "typo"})
LAKH_RUPEES = 100_000


def render_question(template: Template, scenario: dict, ledger: LedgerInfo, rng: random.Random) -> str:
    """Fill the template's slots. Slots are drawn in sorted order so the result is deterministic."""
    fields = sorted({name for _, name, _, _ in Formatter().parse(template.text) if name})
    values = {name: _slot(name, template.style, scenario, ledger, rng) for name in fields}
    return template.text.format(**values)


def _slot(name: str, style: str, scenario: dict, ledger: LedgerInfo, rng: random.Random) -> str:
    if name in ("when", "when_hi"):
        return rng.choice(_when_forms(name, scenario["month"], ledger.as_of))
    if name == "fy":
        return rng.choice(_fy_forms(scenario["fy_kind"], scenario["fy_label"]))
    if name == "range":
        return rng.choice(_range_forms(scenario["n"], style))
    if name == "amount":
        return rng.choice(_amount_forms(scenario["amount_minor"], style))
    if name == "n":
        return _count(scenario["n"], style)
    if name == "query":
        return scenario["query"]
    return _name(scenario[name], style)


def _when_forms(name: str, key: str, as_of: date) -> list[str]:
    month = parse_key(key)
    current = as_of.replace(day=1)
    previous = shift_month(current, -1)
    long = f"{MONTH_NAMES[month.month - 1]} {month.year}"
    short = f"{MONTH_ABBREVIATIONS[month.month - 1]} {month.year}"
    if name == "when_hi":
        if month == current:
            return ["is mahine"]
        if month == previous:
            return ["pichle mahine"]
        return [f"{long} mein", f"{short} mein"]
    if month == current:
        return ["this month", f"in {long}"]
    if month == previous:
        return ["last month", f"in {long}", f"in {short}"]
    return [f"in {long}", f"in {short}", f"in {key}", f"during {long}"]


def _fy_forms(kind: str, label: str) -> list[str]:
    head = "this financial year" if kind == "current" else "last financial year"
    return [head, f"FY {label}"]


def _range_forms(months: int, style: str) -> list[str]:
    count = _count(months, style)
    return [f"last {count} months", f"past {count} months"]


def _count(value: int, style: str) -> str:
    if style == "number_words" and value in NUMBER_WORDS:
        return NUMBER_WORDS[value]
    return str(value)


def _name(text: str, style: str) -> str:
    return text.lower() if style in LOWERCASE_STYLES else text


def _amount_forms(minor: int, style: str) -> list[str]:
    rupees = minor // 100
    lakh = _lakh(rupees)
    if style == "number_words" and rupees >= LAKH_RUPEES:
        return [lakh]
    return [f"Rs {_inr(rupees)}", lakh, str(rupees)]


def _lakh(rupees: int) -> str:
    whole, remainder = divmod(rupees, LAKH_RUPEES)
    tenth = remainder * 10 // LAKH_RUPEES
    return f"{whole} lakh" if tenth == 0 else f"{whole}.{tenth} lakh"


def _inr(value: int) -> str:
    """Indian digit grouping: 150000 becomes 1,50,000."""
    digits = str(value)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])
