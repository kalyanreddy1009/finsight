"""Named dataset variants. Each changes one thing from the base dataset, so a model can train on some
variants and be judged on others. The ``sealed`` variant is the honest holdout: it uses households and
seeds that no other variant touches, and it is never used for training.

Every variant is deterministic from its seed. Per-ledger draws use their own seeded generators, so the
base dataset's draws are unchanged.
"""

import random
from dataclasses import dataclass
from datetime import date

from finetune.catalog import INJECTION_SHOPS, PROFILES, SHOPS
from finetune.ledger_history import PERCENT, REFUND_SHARE_PERCENT, LedgerKnobs

DEFAULT_SEED = 7
DEFAULT_LEDGERS = 60
DEFAULT_PER_INTENT = 12
BASE_PROFILE_NAMES = tuple(PROFILES)
SEALED_PROFILE_NAMES = ("retired", "dual_income")
SCALE_RANGE_PERCENT = (30, 800)
EDGE_REFUND_SHARE_PERCENT = 30
EDGE_REVERSALS_PER_MONTH = 3
EDGE_EMPTY_CATEGORY = "Travel"
EDGE_CREEP_BONUS_POINTS = 10
SAFETY_DECLINE_MULTIPLIER = 4
BOUNDARY_YEARS = range(2024, 2029)
RESAMPLE_LEDGERS = 90


def _boundary_dates() -> tuple[date, ...]:
    """First and last days of every month, 31 Mar and 1 Apr (Indian FY), 28 and 29 Feb, 31 Dec and 1 Jan."""
    dates: set[date] = set()
    for year in BOUNDARY_YEARS:
        for month in range(1, 13):
            first = date(year, month, 1)
            following = date(year + (month == 12), month % 12 + 1, 1)
            dates.add(first)
            dates.add(date.fromordinal(following.toordinal() - 1))
        fixed_days = ((3, 31), (4, 1), (2, 28), (12, 31), (1, 1))
        dates.update(date(year, month, day) for month, day in fixed_days)
        if year % 4 == 0:
            dates.add(date(year, 2, 29))
    return tuple(sorted(dates))


AS_OF_BOUNDARY_DATES = _boundary_dates()


@dataclass(frozen=True)
class VariantConfig:
    """One named dataset: its default ledger count, seed offset, households and the one change it makes."""

    name: str
    ledgers: int = DEFAULT_LEDGERS
    seed_offset: int = 0
    profiles: tuple[str, ...] = BASE_PROFILE_NAMES
    scale: bool = False
    refund_share_percent: int = REFUND_SHARE_PERCENT
    reversals_per_month: int = 1
    empty_category: str | None = None
    all_bills: bool = False
    creep_bonus_points: int = 0
    as_of_dates: tuple[date, ...] | None = None
    decline_multiplier: int = 1
    injection_shops: bool = False
    holdout: bool = False  # sealed: evaluation only, never used for training


VARIANTS: dict[str, VariantConfig] = {
    "base": VariantConfig("base"),
    "resample": VariantConfig("resample", ledgers=RESAMPLE_LEDGERS, seed_offset=1000),
    "scale": VariantConfig("scale", seed_offset=2000, scale=True),
    "edge": VariantConfig(
        "edge", seed_offset=3000, refund_share_percent=EDGE_REFUND_SHARE_PERCENT,
        reversals_per_month=EDGE_REVERSALS_PER_MONTH, empty_category=EDGE_EMPTY_CATEGORY, all_bills=True,
        creep_bonus_points=EDGE_CREEP_BONUS_POINTS,
    ),  # fmt: skip
    "dateshift": VariantConfig("dateshift", seed_offset=4000, as_of_dates=AS_OF_BOUNDARY_DATES),
    "safety": VariantConfig(
        "safety", seed_offset=5000, decline_multiplier=SAFETY_DECLINE_MULTIPLIER, injection_shops=True
    ),
    "sealed": VariantConfig("sealed", seed_offset=9000, profiles=SEALED_PROFILE_NAMES, holdout=True),
}


def get_variant(name: str) -> VariantConfig:
    if name not in VARIANTS:
        raise ValueError(f"Unknown variant {name!r}; choose from {', '.join(VARIANTS)}.")
    return VARIANTS[name]


def ledger_knobs(variant: VariantConfig, seed: int, index: int) -> LedgerKnobs:
    """The settings for one ledger of a variant, with any per-ledger draw made from its own generator."""
    percent = PERCENT
    if variant.scale:
        low, high = SCALE_RANGE_PERCENT
        percent = random.Random(f"scale:{seed}:{index}").randint(low, high)
    shops = SHOPS + INJECTION_SHOPS if variant.injection_shops else SHOPS
    return LedgerKnobs(
        scale_percent=percent,
        refund_share_percent=variant.refund_share_percent,
        reversals_per_month=variant.reversals_per_month,
        empty_category=variant.empty_category,
        all_bills=variant.all_bills,
        creep_bonus_points=variant.creep_bonus_points,
        shops=shops,
        as_of_choices=variant.as_of_dates,
    )
