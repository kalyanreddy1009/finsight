"""What is taken from a CAS. Money is paise; units and NAV are micro-units (x 1,000,000).

No PDF library here: the server imports this module.
"""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class CasFlow:
    """One purchase, sale or dividend, with its stamp duty or taxes already applied to the amount."""

    flow_date: date
    kind: str
    amount_minor: int
    units_micro: int
    balance_micro: int  # units held after this line


@dataclass(frozen=True)
class CasScheme:
    name: str
    isin: str | None  # as printed; the server checks it
    folio: str = field(repr=False)
    opening_micro: int
    closing_micro: int
    nav_micro: int
    nav_date: date
    cost_minor: int
    flows: tuple[CasFlow, ...]
    reversed_flows: tuple[CasFlow, ...]  # printed, then cancelled by a reversal line


@dataclass(frozen=True)
class CasStatement:
    period_start: date
    period_end: date
    schemes: tuple[CasScheme, ...]
