"""Turns the transaction lines of one scheme into purchases, sales and dividends.

Charges carry money without units and are folded into the line of the same date they belong to:
stamp duty raises what a purchase cost; STT and TDS lower what a sale returned; TDS
lowers a dividend that was paid out. TDS or stamp duty on a reinvested dividend changes nothing: the units
were bought with what was left after them, and no money reached or left the investor. A charge with no line
to belong to refuses the file.

A reversal line (reversed, rejected, cancelled, or a purchase with negative units) cancels the earlier
line with the opposite units and amount, together with that line's charges: the whole payment came back.
"""

import re
from dataclasses import dataclass, replace
from datetime import date

from app.ingestion.cas.errors import at, does_not_add_up, refusal, unknown_line
from app.ingestion.cas.models import CasFlow
from app.ingestion.cas.values import MICRO_PLACES, MONEY_PLACES, printed_step, scaled

_REVERSAL_RE = re.compile(r"\b(revers\w*|reject\w*|cancel\w*|bounced?)\b")
_CHARGE_RE = re.compile(r"\W*(?:less\W+)?(stamp duty|stt|tds|tax deducted)\b")
_SWITCH_RE = re.compile(r"\b(?:switch|stp|systematic transfer)\W*(?:over\W*)?(in|out)\b")
_SALE_RE = re.compile(r"\b(redemption|redeemed|swp|systematic withdrawal)\b")
_PURCHASE_RE = re.compile(r"\b(purchase|sip|systematic investment)\b")
_DIVIDEND_RE = re.compile(r"\b(dividend|idcw|income distribution)\b")
_PAID_RE = re.compile(r"\b(payout|paid|pay out)\b")
# Which lines a charge may belong to, best first.
_CHARGE_TARGETS = {
    "STAMP": (("BUY", "DIVIDEND_REINVEST"),),
    "STT": (("SELL",),),
    "TDS": (("SELL", "DIVIDEND_PAYOUT"), ("DIVIDEND_REINVEST",)),
}


# The amount of a line may differ from units x price by exit or entry loads and duty.
_PRICE_SLACK_PERCENT = 5
# units_micro x price_micro is rupees x 10^12; one paisa is 10^10 of that.
_PAISA = 10**10
_RUPEE = 100 * _PAISA


@dataclass(frozen=True)
class RawRow:
    """A dated line: its description and its number cells (none, one or four)."""

    on: date
    text: str
    cells: tuple[str, ...]


@dataclass(frozen=True)
class _Line:
    on: date
    kind: str  # a flow kind, a charge (STAMP, STT, TDS) or "" for a reversal of unstated kind
    amount: int
    units: int
    balance: int
    reversal: bool = False
    charges: int = 0  # to add to the amount (stamp duty) or to take off it (STT, TDS)


def _kind_with_units(text: str) -> str:
    if "reinvest" in text:
        return "DIVIDEND_REINVEST"
    if switch := _SWITCH_RE.search(text):
        return "BUY" if switch[1] == "in" else "SELL"
    if _SALE_RE.search(text):
        return "SELL"
    return "BUY" if _PURCHASE_RE.search(text) else ""


def _with_units(line: _Line, text: str, scheme: str) -> _Line:
    """Kind and direction of a line that moves units."""
    kind = _kind_with_units(text)
    worded = _REVERSAL_RE.search(text) is not None
    reversal = worded or (kind in ("BUY", "DIVIDEND_REINVEST") and line.units < 0)
    expected_positive = (kind != "SELL") != reversal
    signs_agree = line.amount * line.units > 0
    if not signs_agree or (kind and (line.units > 0) != expected_positive) or not (kind or worded):
        raise unknown_line(scheme, line.on)
    return replace(line, kind=kind, reversal=reversal)


def _without_units(line: _Line, text: str, scheme: str) -> _Line:
    if charge := _CHARGE_RE.match(text):
        kind = {"stamp duty": "STAMP", "stt": "STT"}.get(charge[1], "TDS")
        return replace(line, kind=kind)
    worded = _REVERSAL_RE.search(text) is not None
    if not (_DIVIDEND_RE.search(text) and _PAID_RE.search(text)) or (worded and line.amount > 0):
        raise unknown_line(scheme, line.on)
    return replace(line, kind="DIVIDEND_PAYOUT", reversal=line.amount < 0)


def _check_price(row: RawRow, amount: int, units: int, scheme: str) -> None:
    """The printed amount must be close to units x the printed price, so that a misread column is caught.

    Allowed: 5% for loads and duty, half the last printed step of the units (times the price) and of the
    price (times the units), and one rupee.
    """
    price_text = row.cells[2]
    price = scaled(price_text, MICRO_PLACES)
    units = abs(units)
    value = units * price
    rounding = (printed_step(row.cells[1]) * price + printed_step(price_text) * units) // 2
    limit = value * _PRICE_SLACK_PERCENT // 100 + rounding + _RUPEE
    if price <= 0 or abs(abs(amount) * _PAISA - value) > limit:
        raise does_not_add_up(scheme, row.on)


def _lines(rows: list[RawRow], opening: int, scheme: str) -> tuple[list[_Line], int]:
    """Every money line with its kind, after checking each printed running balance exactly."""
    lines: list[_Line] = []
    balance = opening
    for row in rows:
        if not row.cells:
            continue  # a note: no money, no units
        amount = scaled(row.cells[0], MONEY_PLACES)
        units = 0
        if len(row.cells) > 1:
            units = scaled(row.cells[1], MICRO_PLACES)
            balance += units
            if balance != scaled(row.cells[3], MICRO_PLACES):
                raise does_not_add_up(scheme, row.on)
        if units:
            _check_price(row, amount, units, scheme)
        line = _Line(row.on, "", amount, units, balance)
        classify = _with_units if units else _without_units
        lines.append(classify(line, row.text.lower(), scheme))
    return lines, balance


def _owner_of(lines: list[_Line], index: int) -> int | None:
    """The line a charge belongs to: same date, fitting kind, the nearest above, else the next below."""
    charge = lines[index]
    nearby = [*range(index - 1, -1, -1), *range(index + 1, len(lines))]
    for kinds in _CHARGE_TARGETS[charge.kind]:
        for other in nearby:
            if lines[other].on == charge.on and lines[other].kind in kinds:
                return other
    return None


def _apply_charges(lines: list[_Line], scheme: str) -> list[_Line]:
    charged = list(lines)
    for index, line in enumerate(lines):
        if line.kind not in _CHARGE_TARGETS:
            continue
        owner = _owner_of(lines, index)
        if owner is None:
            found = f"a charge of {at(scheme, line.on)} has no transaction it belongs to"
            raise refusal("CAS_CHARGE_UNMATCHED", found)
        charged[owner] = replace(charged[owner], charges=charged[owner].charges + line.amount)
    return [line for line in charged if line.kind not in _CHARGE_TARGETS]


def _cancel_reversals(lines: list[_Line], scheme: str) -> tuple[list[_Line], list[_Line]]:
    """(lines that stand, lines that were reversed)."""
    open_lines: dict[int, _Line] = {}
    reversed_lines: list[_Line] = []
    for index, line in enumerate(lines):
        if not line.reversal:
            open_lines[index] = line
            continue
        match = next(
            (
                i
                for i, old in reversed(open_lines.items())
                if (old.units, old.amount) == (-line.units, -line.amount) and line.kind in ("", old.kind)
            ),
            None,
        )
        if match is None:
            found = f"a reversal of {at(scheme, line.on)} has no transaction it reverses"
            raise refusal("CAS_REVERSAL_UNMATCHED", found)
        reversed_lines.append(open_lines.pop(match))
    return list(open_lines.values()), reversed_lines


def _flow(line: _Line, scheme: str) -> CasFlow:
    amount = abs(line.amount)
    if line.kind == "BUY":
        amount += line.charges
    elif line.kind in ("SELL", "DIVIDEND_PAYOUT"):
        amount -= line.charges
    if amount <= 0:
        raise does_not_add_up(scheme, line.on)
    return CasFlow(line.on, line.kind, amount, abs(line.units), line.balance)


def read_flows(
    rows: list[RawRow], opening: int, scheme: str
) -> tuple[tuple[CasFlow, ...], tuple[CasFlow, ...], int]:
    """(flows, reversed flows, units held after the last line)."""
    lines, balance = _lines(rows, opening, scheme)
    standing, reversed_lines = _cancel_reversals(_apply_charges(lines, scheme), scheme)
    flows = tuple(_flow(line, scheme) for line in standing)
    return flows, tuple(_flow(line, scheme) for line in reversed_lines), balance
