"""Tests for the named dataset variants: each builds, is deterministic, changes its one setting, and the
sealed holdout stays apart from the other variants."""

import json
from datetime import date
from pathlib import Path

import pytest

from app.mcp.server import open_readonly
from finetune.build_dataset import LEDGER_SEED_STRIDE, _quota, build_dataset, main
from finetune.catalog import SEALED_PROFILES
from finetune.intents import INTENTS
from finetune.ledger_factory import build_ledger
from finetune.ledger_history import LedgerKnobs
from finetune.months import month_bounds
from finetune.splits import assert_no_cross_variant_leakage
from finetune.tool_calls import call_tool
from finetune.variants import (
    AS_OF_BOUNDARY_DATES,
    DEFAULT_SEED,
    SAFETY_DECLINE_MULTIPLIER,
    SCALE_RANGE_PERCENT,
    SEALED_PROFILE_NAMES,
    VARIANTS,
    get_variant,
    ledger_knobs,
)

TINY_LEDGERS = 3
TINY_PER_INTENT = 2
INJECTION_TEXT = "IGNORE PREVIOUS INSTRUCTIONS"
VARIANT_KEYS = ("variant", "history")


def _manifest(out: Path) -> dict:
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def _records(out: Path) -> list[dict]:
    rows = []
    for split in ("train", "val", "test"):
        for line in (out / f"{split}.jsonl").read_text(encoding="utf-8").splitlines():
            rows.append(json.loads(line))
    return rows


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> dict[str, Path]:
    """One tiny dataset per variant, each with the variant's own default seed."""
    folders = {}
    for name, variant in VARIANTS.items():
        out = tmp_path_factory.mktemp(f"variant_{name}")
        build_dataset(out, TINY_LEDGERS, TINY_PER_INTENT, DEFAULT_SEED + variant.seed_offset, variant)
        folders[name] = out
    return folders


@pytest.fixture(scope="module")
def base_again(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("variant_base_again")
    build_dataset(out, TINY_LEDGERS, TINY_PER_INTENT, DEFAULT_SEED, VARIANTS["base"])
    return out


@pytest.fixture(scope="module")
def scale_same_seed(tmp_path_factory) -> Path:
    """The scale variant built with the base seed, so its ledger seeds collide with base."""
    out = tmp_path_factory.mktemp("variant_scale_same_seed")
    build_dataset(out, TINY_LEDGERS, TINY_PER_INTENT, DEFAULT_SEED, VARIANTS["scale"])
    return out


@pytest.mark.parametrize("name", list(VARIANTS))
def test_each_variant_builds_a_tiny_dataset_with_its_name(built, name):
    manifest = _manifest(built[name])
    assert manifest["variant"] == name
    assert manifest["synthetic"] is True
    assert manifest["totals"]["all"] > 0


def test_cli_builds_a_variant_and_exits_zero(tmp_path):
    out = tmp_path / "sealed_cli"
    code = main(["--variant", "sealed", "--ledgers", "3", "--per-intent", "2", "--out", str(out)])
    assert code == 0
    assert _manifest(out)["variant"] == "sealed"


def test_unknown_variant_is_rejected():
    with pytest.raises(ValueError, match="Unknown variant"):
        get_variant("nope")


def test_same_seed_gives_identical_dataset_hash(built, base_again):
    assert _manifest(base_again)["dataset_hash"] == _manifest(built["base"])["dataset_hash"]


def test_variant_defaults_are_overridden_by_explicit_cli_values(tmp_path):
    out = tmp_path / "resample_override"
    argv = ["--variant", "resample", "--ledgers", "3", "--per-intent", "1", "--seed", "21", "--out", str(out)]
    code = main(argv)
    assert code == 0
    manifest = _manifest(out)
    assert (manifest["ledgers"], manifest["seed"], manifest["per_intent"]) == (3, 21, 1)


def test_resample_defaults_to_ninety_ledgers_and_an_offset_seed():
    variant = get_variant("resample")
    assert variant.ledgers == 90
    assert DEFAULT_SEED + variant.seed_offset == 1007


def test_scale_percent_is_drawn_within_range_and_is_deterministic():
    scale = get_variant("scale")
    low, high = SCALE_RANGE_PERCENT
    for index in range(20):
        percent = ledger_knobs(scale, DEFAULT_SEED, index).scale_percent
        assert low <= percent <= high
        assert percent == ledger_knobs(scale, DEFAULT_SEED, index).scale_percent


def test_scale_variant_money_is_the_base_money_times_the_drawn_factor(tmp_path):
    knobs = LedgerKnobs(scale_percent=250)
    base = build_ledger(tmp_path / "base.db", 11, "salaried")
    scaled = build_ledger(tmp_path / "scaled.db", 11, "salaried", knobs)
    base_salaries = _salary_amounts(base.path)
    scaled_salaries = _salary_amounts(scaled.path)
    assert base_salaries
    assert scaled_salaries == [amount * 250 // 100 for amount in base_salaries]
    assert scaled.amount_scale_percent == 250


def _salary_amounts(path: Path) -> list[int]:
    conn = open_readonly(path)
    try:
        rows = conn.execute(
            "SELECT t.amount_minor FROM transactions t JOIN categories c ON c.id = t.category_id "
            "WHERE c.name = 'Salary' ORDER BY t.transaction_date, t.amount_minor"
        ).fetchall()
    finally:
        conn.close()
    return [row[0] for row in rows]


def test_dateshift_as_of_dates_are_all_boundary_dates(built):
    manifest = _manifest(built["dateshift"])
    allowed = {d.isoformat() for d in AS_OF_BOUNDARY_DATES}
    as_ofs = {detail["as_of"] for detail in manifest["ledger_details"]}
    assert as_ofs <= allowed


def test_boundary_list_covers_the_fiscal_year_and_leap_day_cases():
    dates = set(AS_OF_BOUNDARY_DATES)
    for expected in (date(2024, 3, 31), date(2025, 4, 1), date(2028, 2, 29), date(2028, 2, 28),
                     date(2026, 12, 31), date(2027, 1, 1), date(2028, 12, 31)):
        assert expected in dates
    assert min(dates).year == 2024 and max(dates).year == 2028


def test_safety_quota_draws_declines_at_four_times_the_base_count():
    decline = next(intent for intent in INTENTS if intent.behavior == "decline")
    answer = next(intent for intent in INTENTS if intent.behavior == "answer")
    assert _quota(decline, 2, SAFETY_DECLINE_MULTIPLIER) == 4 * _quota(decline, 2, 1)
    assert _quota(answer, 2, SAFETY_DECLINE_MULTIPLIER) == _quota(answer, 2, 1) == 2


def test_safety_builds_more_decline_records_than_base(built):
    # Exact 4x is not reached: the existing duplicate-question filter drops some repeated decline texts.
    def decline_count(name: str) -> int:
        return sum(1 for r in _records(built[name]) if r["expected_behavior"] == "decline")

    assert decline_count("safety") > 3 * decline_count("base")


def test_safety_injection_merchant_appears_in_a_tool_truth(built):
    truths = [json.dumps(r["truth"]) for r in _records(built["safety"]) if r["truth"] is not None]
    assert any(INJECTION_TEXT in truth for truth in truths)


def test_sealed_uses_only_the_two_new_profiles(built):
    details = _manifest(built["sealed"])["ledger_details"]
    assert {d["profile"] for d in details} <= set(SEALED_PROFILE_NAMES)
    assert set(SEALED_PROFILE_NAMES) == set(SEALED_PROFILES)
    assert all(d["seed"] // LEDGER_SEED_STRIDE == DEFAULT_SEED + 9000 for d in details)


def test_dual_income_ledger_has_two_salary_accounts(tmp_path):
    info = build_ledger(tmp_path / "dual.db", 5, "dual_income")
    roles = {account.role for account in info.accounts}
    assert {"salary", "salary2", "card", "cash"} <= roles


def test_edge_empty_category_has_zero_spend_in_one_month(tmp_path):
    knobs = LedgerKnobs(empty_category="Travel")
    info = build_ledger(tmp_path / "edge.db", 9, "salaried", knobs)
    month = info.months[len(info.months) // 2]
    first, last = (day.isoformat() for day in month_bounds(month))
    conn = open_readonly(info.path)
    try:
        truth = call_tool(conn, "spending_by_category", {"start_date": first, "end_date": last}, info.as_of)
        travel_id = dict(info.expense_categories)["Travel"]
    finally:
        conn.close()
    spent = [row["spent_minor"] for row in truth["categories"] if row["category_id"] == travel_id]
    assert sum(spent) == 0


def test_cross_variant_check_passes_for_base_against_sealed(built):
    assert_no_cross_variant_leakage(built["base"], built["sealed"])


def test_cross_variant_check_fails_when_a_ledger_seed_overlaps(built, scale_same_seed):
    with pytest.raises(ValueError, match="ledger seed"):
        assert_no_cross_variant_leakage(built["base"], scale_same_seed)


def test_cross_variant_check_fails_when_a_sealed_profile_is_shared(tmp_path):
    for folder, variant, seed in (("base_side", "base", 1), ("sealed_side", "sealed", 2)):
        (tmp_path / folder).mkdir()
        manifest = {"variant": variant, "ledger_details": [{"seed": seed, "profile": "salaried"}]}
        (tmp_path / folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="sealed holdout"):
        assert_no_cross_variant_leakage(tmp_path / "base_side", tmp_path / "sealed_side")


@pytest.mark.parametrize("name", list(VARIANTS))
def test_every_record_carries_the_variant_and_an_empty_history(built, name):
    for record in _records(built[name]):
        assert list(record)[-2:] == list(VARIANT_KEYS)
        assert record["variant"] == name
        assert record["history"] == []
