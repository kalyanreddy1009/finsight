"""Tests for the synthetic ledger factory and the labelled question dataset in the finetune package."""

import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from string import Formatter

import pytest

from app.ai.assistant import build_facts
from app.finance import plan_queries as plan
from app.finance.ledger_service import LedgerService
from app.mcp.server import open_readonly
from finetune.build_dataset import GENERATOR_VERSION, build_dataset, ledger_seed, profile_for
from finetune.intents import FACTS_SECTIONS, INTENTS, MONEYLESS_INTENTS
from finetune.ledger_factory import build_ledger
from finetune.phrasings import STYLES, UPCOMING_WINDOW_DAYS
from finetune.rendering import SLOT_SOURCES
from finetune.splits import SPLITS, TEST, TRAIN, VAL, assert_no_leakage, ledger_splits, template_pools
from finetune.tool_calls import call_tool

SMALL_LEDGERS = 3
SMALL_PER_INTENT = 2
SEED = 7
FILES = ("train.jsonl", "val.jsonl", "test.jsonl", "test_quick.jsonl", "manifest.json")
RECORD_KEYS = [
    "id", "split", "ledger", "as_of", "intent", "template_id", "style", "question",
    "expected_tool", "acceptable_tools", "expected_args", "args_flex", "trajectory", "truth",
    "required_numbers_minor", "allowed_numbers_minor", "truth_counts", "facts_applicable",
    "expected_behavior", "variant", "history",
]  # fmt: skip
TOOL_NAMES = {
    "monthly_summary", "list_transactions", "spending_by_category", "spending_by_merchant",
    "accounts_and_balances", "bills", "budgets", "goals", "tax_summary", "search_merchants",
}  # fmt: skip
LIBRARY_BRANDS = {"Swiggy", "Zomato", "Blinkit", "Amazon", "Uber", "Netflix", "Spotify", "Jio", "Airtel"}
ASSET_SUBTYPES = ("BANK_SAVINGS", "BANK_CURRENT", "CASH", "WALLET")


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _records(out: Path, split: str) -> list[dict]:
    return _lines(out / f"{split}.jsonl")


def _all_records(out: Path) -> list[dict]:
    return [record for split in SPLITS for record in _records(out, split)]


def _held_out_ids() -> frozenset[str]:
    ids = set()
    for intent in INTENTS:
        train = template_pools(intent.templates)[TRAIN]
        ids |= {t.template_id for t in intent.templates if t not in train}
    return frozenset(ids)


def _walk(node: object):
    """Yield (nearest dict key, scalar value) for every scalar under node."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, (dict, list)):
                yield from _walk(value)
            else:
                yield key, value
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _money_values(truth: object) -> set[int]:
    return {abs(v) for k, v in _walk(truth) if k and k.endswith("_minor") and isinstance(v, int)}


def _no_floats(node: object) -> None:
    assert not isinstance(node, float), node
    if isinstance(node, dict):
        for value in node.values():
            _no_floats(value)
    elif isinstance(node, list):
        for value in node:
            _no_floats(value)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    build_dataset(out, SMALL_LEDGERS, SMALL_PER_INTENT, SEED)
    return out


@pytest.fixture(scope="module")
def salaried(tmp_path_factory):
    return build_ledger(tmp_path_factory.mktemp("ledgers") / "salaried.db", seed=11, profile="salaried")


@pytest.fixture(scope="module")
def family(tmp_path_factory):
    return build_ledger(tmp_path_factory.mktemp("ledgers") / "family.db", seed=11, profile="family")


# ----------------------------------------------------------------- determinism


def test_same_seed_produces_identical_jsonl_and_manifest_bytes(tmp_path, dataset):
    other = tmp_path / "again"
    build_dataset(other, SMALL_LEDGERS, SMALL_PER_INTENT, SEED)
    for name in FILES:
        assert (dataset / name).read_bytes() == (other / name).read_bytes(), name


# ---------------------------------------------------------------- ledger facts


def test_built_ledger_is_zero_sum_and_has_only_posted_entries(salaried):
    conn = open_readonly(salaried.path)
    try:
        report = LedgerService(conn).verify_integrity()
        drafts = conn.execute("SELECT COUNT(*) FROM journal_entries WHERE status <> 'POSTED'").fetchone()[0]
        entries = conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
    finally:
        conn.close()
    assert report.is_clean
    assert report.global_sum_minor == 0
    assert drafts == 0
    assert entries > 100


@pytest.mark.parametrize("profile", ["student", "salaried", "family", "freelancer"])
def test_asset_accounts_never_go_below_zero_at_any_date(tmp_path, profile):
    info = build_ledger(tmp_path / f"{profile}.db", seed=23, profile=profile)
    conn = open_readonly(info.path)
    try:
        rows = conn.execute(
            "SELECT l.account_id, a.account_subtype, l.signed_amount_minor FROM journal_lines l "
            "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
            "WHERE e.status = 'POSTED' AND a.account_class = 'ASSET' "
            "ORDER BY e.entry_date, e.rowid, l.rowid"
        ).fetchall()
    finally:
        conn.close()
    running: dict[str, int] = {}
    for row in rows:
        if row["account_subtype"] not in ASSET_SUBTYPES:
            continue
        running[row["account_id"]] = running.get(row["account_id"], 0) + row["signed_amount_minor"]
        assert running[row["account_id"]] >= 0, profile


def test_ledger_shape_follows_the_brief(salaried):
    assert 2 <= len(salaried.accounts) <= 4
    assert 6 <= len(salaried.months) <= 14
    assert salaried.months[-1] == salaried.as_of.strftime("%Y-%m")
    conn = open_readonly(salaried.path)
    try:
        rows = conn.execute(
            "SELECT substr(transaction_date, 1, 7) AS month, COUNT(*) FROM transactions "
            "WHERE transaction_type = 'EXPENSE' GROUP BY 1"
        ).fetchall()
    finally:
        conn.close()
    counts = {row[0]: row[1] for row in rows}
    for month in salaried.months[:-1]:
        assert 40 <= counts.get(month, 0) <= 150, month


def test_history_has_refunds_reversal_card_bills_budgets_and_tax_items(family):
    conn = open_readonly(family.path)
    try:
        types = {r[0] for r in conn.execute("SELECT entry_type FROM journal_entries").fetchall()}
        budgets = conn.execute("SELECT COUNT(*) FROM budgets").fetchone()[0]
        rules = conn.execute("SELECT COUNT(*) FROM recurring_rules").fetchone()[0]
        tagged = conn.execute("SELECT COUNT(*) FROM transactions WHERE tax_section <> 'NONE'").fetchone()[0]
    finally:
        conn.close()
    assert {"REFUND", "REVERSAL", "CARD_SETTLEMENT"} <= types
    assert budgets >= 1
    assert rules >= 1
    assert tagged >= 1
    assert 1 <= len(family.goal_names) <= 3


def test_current_month_always_has_a_budget(family):
    assert family.months[-1] in family.budget_months


def test_recurring_bills_include_a_price_rise_above_and_below_threshold(salaried):
    conn = open_readonly(salaried.path)
    try:
        bills = plan.list_recurring(conn, salaried.as_of)
    finally:
        conn.close()
    assert [b for b in bills if b["is_price_creep"]]
    assert [b for b in bills if b["price_change_bps"] is not None and not b["is_price_creep"]]


def test_descriptors_resolve_for_some_merchants_and_stay_unresolved_for_others(family):
    conn = open_readonly(family.path)
    try:
        resolved = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE transaction_type = 'EXPENSE' AND merchant_id IS NOT NULL"
        ).fetchone()[0]
        unresolved = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE transaction_type = 'EXPENSE' AND merchant_id IS NULL"
        ).fetchone()[0]
        names = {r[0] for r in conn.execute("SELECT canonical_name FROM merchants").fetchall()}
    finally:
        conn.close()
    assert resolved > 0
    assert unresolved > 0
    assert names & LIBRARY_BRANDS


def test_build_ledger_rejects_unknown_profile_and_existing_path(tmp_path):
    with pytest.raises(ValueError):
        build_ledger(tmp_path / "a.db", seed=1, profile="billionaire")
    existing = tmp_path / "b.db"
    existing.write_bytes(b"")
    with pytest.raises(FileExistsError):
        build_ledger(existing, seed=1, profile="student")


# ------------------------------------------------------------ split and phrasing


def test_ledgers_split_seventy_fifteen_fifteen_by_id():
    splits = ledger_splits(60, SEED)
    assert Counter(splits.values()) == {TRAIN: 42, VAL: 9, TEST: 9}
    assert set(splits) == set(range(60))


def test_small_config_keeps_one_ledger_per_split():
    assert Counter(ledger_splits(3, SEED).values()) == {TRAIN: 1, VAL: 1, TEST: 1}


def test_every_intent_has_twelve_templates_two_per_style():
    for intent in INTENTS:
        assert len(intent.templates) == 12, intent.name
        counts = Counter(t.style for t in intent.templates)
        assert counts == {style: 2 for style in STYLES}, intent.name


def test_template_ids_are_unique():
    ids = [t.template_id for intent in INTENTS for t in intent.templates]
    assert len(ids) == len(set(ids))


def test_six_templates_are_held_out_one_per_style_and_shared_by_val_and_test():
    for intent in INTENTS:
        pools = template_pools(intent.templates)
        assert len(pools[TRAIN]) == 6
        assert sorted(t.style for t in pools[VAL]) == sorted(STYLES)
        assert pools[VAL] == pools[TEST]


def test_every_placeholder_is_supplied_by_its_intent():
    for intent in INTENTS:
        for template in intent.templates:
            for _, field, _, _ in Formatter().parse(template.text):
                if field:
                    assert set(SLOT_SOURCES[field]) <= set(intent.keys), (template.template_id, field)


def test_no_tool_intents_decline_and_tool_intents_answer():
    for intent in INTENTS:
        assert intent.behavior == ("answer" if intent.expected_tool else "decline")
        assert intent.expected_tool is None or intent.expected_tool in TOOL_NAMES


# ------------------------------------------------------------------ JSONL records


def test_record_keys_are_exact(dataset):
    for record in _all_records(dataset):
        assert list(record) == RECORD_KEYS


def test_no_tool_records_decline_with_empty_trajectory_and_no_numbers(dataset):
    no_tool = [r for r in _all_records(dataset) if r["expected_tool"] is None]
    assert no_tool
    for record in no_tool:
        assert record["expected_behavior"] == "decline"
        assert record["expected_args"] is None
        assert record["truth"] is None
        assert record["acceptable_tools"] == []
        assert record["trajectory"] == []
        assert record["required_numbers_minor"] == []
        assert record["allowed_numbers_minor"] == []
        assert record["truth_counts"] == []
        assert record["facts_applicable"] is False


def test_answer_records_state_required_numbers_drawn_from_the_truth(dataset):
    answers = [r for r in _all_records(dataset) if r["expected_behavior"] == "answer"]
    assert answers
    for record in answers:
        assert record["expected_tool"] in record["acceptable_tools"]
        assert len(record["required_numbers_minor"]) <= 10
        if record["intent"] not in MONEYLESS_INTENTS:
            assert record["required_numbers_minor"], record["id"]
        assert set(record["required_numbers_minor"]) <= set(record["allowed_numbers_minor"])
        assert all(v >= 0 for v in record["required_numbers_minor"])
        assert _money_values(record["truth"]) | set(record["required_numbers_minor"]) <= set(
            record["allowed_numbers_minor"]
        )


def test_counts_are_kept_out_of_money_lists(dataset):
    for record in _all_records(dataset):
        if record["truth"] is None:
            continue
        counts = [v for k, v in _walk(record["truth"]) if k in ("total", "transaction_count")]
        assert sorted(record["truth_counts"]) == sorted(counts)
        assert all(not k.endswith("_minor") for k in ("total", "transaction_count"))


def test_trajectory_ends_with_the_expected_call_and_lookups_come_first(dataset):
    for record in _all_records(dataset):
        if record["expected_tool"] is None:
            continue
        last = record["trajectory"][-1]
        assert last["tool"] == record["expected_tool"]
        for key, value in record["expected_args"].items():
            assert last["args"][key] == value
        if record["intent"] == "transactions_by_account":
            assert record["trajectory"][0]["tool"] == "accounts_and_balances"
        if record["intent"] == "transactions_by_category":
            assert record["trajectory"][0]["tool"] == "spending_by_category"


def test_args_flex_bounds_current_month_ranges_by_as_of(dataset):
    for record in _all_records(dataset):
        end = (record["expected_args"] or {}).get("end_date")
        if end and end[:7] == record["as_of"][:7]:
            assert record["args_flex"]["end_date"] == {"min": record["as_of"], "max": end}


def test_truth_equals_what_the_tool_returns_when_called_again(dataset):
    connections = {}
    try:
        for record in _all_records(dataset):
            if record["expected_tool"] is None:
                continue
            if record["ledger"] not in connections:
                connections[record["ledger"]] = open_readonly(dataset / record["ledger"])
            again = call_tool(connections[record["ledger"]], record["expected_tool"],
                              record["expected_args"], date.fromisoformat(record["as_of"]))  # fmt: skip
            assert again == record["truth"], record["id"]
    finally:
        for conn in connections.values():
            conn.close()


def test_facts_applicable_means_the_facts_snapshot_contains_the_numbers(dataset):
    connections = {}
    try:
        for record in _all_records(dataset):
            if not record["facts_applicable"]:
                continue
            if record["ledger"] not in connections:
                connections[record["ledger"]] = open_readonly(dataset / record["ledger"])
            facts = build_facts(connections[record["ledger"]], date.fromisoformat(record["as_of"]))
            found = {abs(v) for _, v in _walk(facts) if isinstance(v, int)}
            nonzero = {v for v in record["required_numbers_minor"] if v}
            assert nonzero and nonzero <= found, record["id"]
    finally:
        for conn in connections.values():
            conn.close()


def test_money_values_are_integers_never_floats(dataset):
    for record in _all_records(dataset):
        _no_floats(record["truth"])
        _no_floats(record["expected_args"])
        assert all(isinstance(v, int) for v in record["required_numbers_minor"])


def test_no_duplicate_question_for_the_same_ledger_and_arguments_in_a_split(dataset):
    for split in SPLITS:
        seen = set()
        for record in _records(dataset, split):
            key = (record["ledger"], record["question"], json.dumps(record["expected_args"], sort_keys=True))
            assert key not in seen, record["id"]
            seen.add(key)


def test_each_split_has_the_requested_number_of_questions_per_intent(dataset):
    ledgers_per_split = Counter(ledger_splits(SMALL_LEDGERS, SEED).values())
    counts = Counter((r["split"], r["intent"]) for r in _all_records(dataset))
    for split in SPLITS:
        for intent in INTENTS:
            assert counts[(split, intent.name)] == ledgers_per_split[split] * SMALL_PER_INTENT


def test_manifest_totals_and_style_counts_match_the_written_records(dataset):
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["totals"]["all"] == len(_all_records(dataset))
    for split in SPLITS:
        assert manifest["totals"][split] == len(_records(dataset, split))
        styled = sum(n for by_intent in manifest["counts"][split].values() for n in by_intent.values())
        assert styled == len(_records(dataset, split))


def test_test_quick_is_capped_per_intent_and_drawn_from_test(dataset):
    quick = _lines(dataset / "test_quick.jsonl")
    assert all(record["split"] == TEST for record in quick)
    per_intent = Counter(record["intent"] for record in quick)
    assert all(count <= 10 for count in per_intent.values())
    assert len(per_intent) == len(INTENTS)


def test_leakage_checks_pass_on_the_built_dataset(dataset):
    assert_no_leakage(_all_records(dataset), _held_out_ids())


def test_leakage_check_rejects_a_question_text_shared_between_train_and_test(dataset):
    records = _all_records(dataset)
    train = _records(dataset, TRAIN)[0]
    leaked = {**train, "split": TEST, "ledger": "ledgers/other.db", "id": "leak"}
    with pytest.raises(ValueError, match="question text"):
        assert_no_leakage(records + [leaked], _held_out_ids())


def test_leakage_check_rejects_a_held_out_template_in_training(dataset):
    records = _all_records(dataset)
    held_id = sorted(_held_out_ids())[0]
    train = {**_records(dataset, TRAIN)[0], "template_id": held_id, "ledger": "ledgers/new.db",
             "question": "a question no other record asks"}  # fmt: skip
    with pytest.raises(ValueError, match="held-out"):
        assert_no_leakage(records + [train], _held_out_ids())


def test_price_creep_states_only_flagged_bills_with_their_latest_and_expected_amounts(dataset):
    rows = [r for r in _all_records(dataset) if r["intent"] == "price_creep"]
    assert rows
    for record in rows:
        creeping = [b for b in record["truth"]["items"] if b["is_price_creep"]][:5]
        assert creeping
        expected = [abs(v) for b in creeping for v in (b["latest_charge_minor"], b["expected_amount_minor"])]
        assert record["required_numbers_minor"] == expected


def test_upcoming_bills_state_only_bills_inside_the_phrased_window(dataset):
    rows = [r for r in _all_records(dataset) if r["intent"] == "upcoming_bills"]
    assert rows
    for record in rows:
        window = UPCOMING_WINDOW_DAYS[int(record["template_id"].split(".")[1])]
        horizon = (date.fromisoformat(record["as_of"]) + timedelta(days=window)).isoformat()
        due = [b["expected_amount_minor"] for b in record["truth"]["items"]
               if record["as_of"] <= b["next_expected_date"] <= horizon]  # fmt: skip
        assert due
        assert record["required_numbers_minor"] == [abs(v) for v in due[:5]]


def test_facts_applicable_is_false_for_intents_without_a_facts_section(dataset):
    for record in _all_records(dataset):
        if record["intent"] not in FACTS_SECTIONS:
            assert record["facts_applicable"] is False, record["intent"]


def test_category_vs_last_month_never_states_only_zeros(dataset):
    rows = [r for r in _all_records(dataset) if r["intent"] == "category_vs_last_month"]
    assert rows
    assert all(any(r["required_numbers_minor"]) for r in rows)


def test_transactions_without_a_stated_count_state_at_most_three_amounts(dataset):
    unstated = [
        r for r in _all_records(dataset)
        if r["intent"] in ("transactions_by_account", "transactions_by_category", "transactions_by_merchant")
        and "limit" not in (r["expected_args"] or {})
    ]  # fmt: skip
    assert unstated
    assert all(len(r["required_numbers_minor"]) <= 3 for r in unstated)


def test_derived_budget_remaining_and_category_difference_are_allowed(dataset):
    checked = 0
    for record in _all_records(dataset):
        if record["intent"] in ("budget_month", "budget_status") and record["truth"]["budget"]:
            budget = record["truth"]["budget"]
            assert abs(budget["total_limit_minor"] - budget["spent_minor"]) in record["allowed_numbers_minor"]
            checked += 1
        if record["intent"] == "category_vs_last_month":
            spent, previous = record["required_numbers_minor"][:2]
            assert abs(spent - previous) in record["allowed_numbers_minor"]
            checked += 1
    assert checked


def test_manifest_records_the_dataset_hash_and_generator_version(dataset):
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256()
    for split in (TRAIN, VAL, TEST):
        digest.update((dataset / f"{split}.jsonl").read_bytes())
    assert manifest["dataset_hash"] == digest.hexdigest()
    assert manifest["generator_version"] == GENERATOR_VERSION == "2026.11-4"


def test_safe_to_spend_is_positive_in_at_least_eighty_percent_of_default_ledgers(tmp_path):
    ledgers = 10
    positive = 0
    for index in range(ledgers):
        info = build_ledger(tmp_path / f"s{index}.db", ledger_seed(SEED, index), profile_for(SEED, index))
        conn = open_readonly(info.path)
        try:
            safe = call_tool(conn, "monthly_summary", {}, info.as_of)["safe_to_spend"]["safe_to_spend_minor"]
        finally:
            conn.close()
        positive += safe > 0
    assert positive >= 0.8 * ledgers
