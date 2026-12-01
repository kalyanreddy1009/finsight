"""Build synthetic FinSight ledgers and a labelled question dataset as JSONL.

Usage, from the backend folder:
    uv run python -m finetune.build_dataset --out <dir> --variant base --ledgers 60 --per-intent 12 --seed 7

Each named variant (see finetune.variants) changes one thing; explicit --ledgers, --per-intent and --seed
override the variant's defaults.
"""

import argparse
import hashlib
import json
import random
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from app.ai.assistant import build_facts
from app.mcp.server import open_readonly
from finetune.intents import (
    INTENTS,
    MONEYLESS_INTENTS,
    NONZERO_INTENTS,
    Intent,
    args_flex,
    derived_numbers,
    facts_applicable,
    trajectory_for,
    window_for,
)
from finetune.ledger_factory import LedgerInfo, build_ledger
from finetune.phrasings import Template
from finetune.rendering import render_question
from finetune.splits import SPLITS, TEST, TRAIN, VAL, assert_no_leakage, ledger_splits, template_pools
from finetune.tool_calls import call_tool, count_values, money_values
from finetune.variants import (
    BASE_PROFILE_NAMES,
    DEFAULT_PER_INTENT,
    DEFAULT_SEED,
    VARIANTS,
    VariantConfig,
    get_variant,
    ledger_knobs,
)

GENERATOR_VERSION = "2026.11-4"
LEDGER_SEED_STRIDE = 100_000
QUICK_PER_INTENT = 10
MAX_ATTEMPTS = 20
JSON_NEWLINE = "\n"
HASHED_FILES = (TRAIN, VAL, TEST)
DECLINE = "decline"
HOLDOUT_NOTE_FILE = "HOLDOUT_DO_NOT_TRAIN"
HOLDOUT_NOTE = "Sealed holdout: evaluation only. Do not use these records or ledgers for training.\n"
BASE_VARIANT = VARIANTS["base"]
Pools = dict[str, dict[str, tuple[Template, ...]]]
Key = tuple[str, str, str]


def ledger_seed(seed: int, index: int) -> int:
    return seed * LEDGER_SEED_STRIDE + index


def profile_for(seed: int, index: int, choices: tuple[str, ...] = BASE_PROFILE_NAMES) -> str:
    return random.Random(f"profile:{seed}:{index}").choice(choices)


def _acceptable(intent: Intent) -> list[str]:
    """The tools that genuinely answer the question, the expected one first."""
    if intent.expected_tool is None:
        return []
    return [intent.expected_tool, *intent.extra_tools]


def _attempt(
    conn: sqlite3.Connection,
    info: LedgerInfo,
    index: int,
    intent: Intent,
    template: Template,
    rng: random.Random,
    facts: dict[str, Any],
    seen: set[Key],
    record_id: str,
) -> dict[str, Any] | None:
    """One candidate question. None if it duplicates an earlier one or states no figure it must."""
    scenario = intent.sample(info, rng)
    question = render_question(template, scenario, info, rng)
    states_n = "{n}" in template.text
    args = intent.build_args(info, scenario, states_n)
    ledger = f"ledgers/ledger_{index}.db"
    key = (ledger, question, json.dumps(args, sort_keys=True))
    if key in seen:
        return None
    scenario.update(states_n=states_n, as_of=info.as_of.isoformat(), window_days=window_for(template))
    if args is None:
        truth, required, derived, applicable = None, [], [], False
    else:
        truth = call_tool(conn, intent.expected_tool, args, info.as_of)
        required = [abs(value) for value in intent.required(scenario, truth)]
        if intent.name not in MONEYLESS_INTENTS and not required:
            return None
        if intent.name in NONZERO_INTENTS and not any(required):
            return None
        derived = [abs(value) for value in derived_numbers(intent.name, scenario, truth)]
        applicable = facts_applicable(intent.name, scenario, info, required, facts)
    seen.add(key)
    return {
        "id": record_id,
        "split": "",
        "ledger": ledger,
        "as_of": info.as_of.isoformat(),
        "intent": intent.name,
        "template_id": template.template_id,
        "style": template.style,
        "question": question,
        "expected_tool": intent.expected_tool,
        "acceptable_tools": _acceptable(intent),
        "expected_args": args,
        "args_flex": args_flex(info, intent.name, args),
        "trajectory": trajectory_for(intent.name, intent.expected_tool, args),
        "truth": truth,
        "required_numbers_minor": required,
        "allowed_numbers_minor": [] if truth is None else sorted(
            money_values(truth) | set(required) | set(derived)
        ),
        "truth_counts": [] if truth is None else count_values(truth),
        "facts_applicable": applicable,
        "expected_behavior": intent.behavior,
    }


def _quota(intent: Intent, per_intent: int, decline_multiplier: int) -> int:
    """Questions wanted for one intent on one ledger; decline intents may be drawn more often."""
    if intent.behavior == DECLINE:
        return per_intent * decline_multiplier
    return per_intent


def _ledger_records(
    conn: sqlite3.Connection,
    info: LedgerInfo,
    index: int,
    split: str,
    pools: Pools,
    per_intent: int,
    seed: int,
    facts: dict[str, Any],
    variant: VariantConfig,
) -> tuple[list[dict[str, Any]], int]:
    """Records for one ledger, and how many questions had to be dropped as duplicates or unanswerable."""
    rows: list[dict[str, Any]] = []
    dropped = 0
    seen: set[Key] = set()
    for intent in INTENTS:
        rng = random.Random(f"records:{seed}:{index}:{intent.name}")
        pool = pools[intent.name][split]
        for position in range(_quota(intent, per_intent, variant.decline_multiplier)):
            record_id = f"{split}-{index:03d}-{intent.name}-{position:02d}"
            record = None
            for attempt in range(MAX_ATTEMPTS):
                template = pool[(position + attempt) % len(pool)]
                record = _attempt(conn, info, index, intent, template, rng, facts, seen, record_id)
                if record is not None:
                    break
            if record is None:
                dropped += 1
                continue
            record["split"] = split
            record["variant"] = variant.name
            record["history"] = []
            rows.append(record)
    return rows, dropped


def _quick_sample(records: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    """Up to QUICK_PER_INTENT test records per intent, chosen with a seeded draw."""
    by_intent: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_intent.setdefault(record["intent"], []).append(record)
    chosen: list[dict[str, Any]] = []
    for name, rows in by_intent.items():
        draw = random.Random(f"quick:{seed}:{name}")
        picks = draw.sample(range(len(rows)), min(QUICK_PER_INTENT, len(rows)))
        chosen.extend(rows[i] for i in sorted(picks))
    return chosen


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline=JSON_NEWLINE) as handle:
        for record in records:
            handle.write(json.dumps(record, separators=(",", ":")) + JSON_NEWLINE)


def _dataset_hash(out_dir: Path) -> str:
    """SHA-256 over the bytes of the train, val and test files, in that order."""
    digest = hashlib.sha256()
    for split in HASHED_FILES:
        digest.update((out_dir / f"{split}.jsonl").read_bytes())
    return digest.hexdigest()


def _manifest(
    seed: int,
    ledgers: int,
    per_intent: int,
    splits: dict[int, str],
    details: list[dict[str, Any]],
    records: dict[str, list[dict[str, Any]]],
    dropped: dict[str, int],
    quick: list[dict[str, Any]],
    pools: Pools,
    variant: VariantConfig,
) -> dict[str, Any]:
    counts: dict[str, dict[str, dict[str, dict[str, int]]]] = {}
    for split in SPLITS:
        for record in records[split]:
            by_intent = counts.setdefault(split, {}).setdefault(record["intent"], {})
            by_intent[record["style"]] = by_intent.get(record["style"], 0) + 1
    totals = {split: len(records[split]) for split in SPLITS}
    totals["all"] = sum(totals.values())
    return {
        "generator_version": GENERATOR_VERSION,
        "variant": variant.name,
        "synthetic": True,
        "seed": seed,
        "ledgers": ledgers,
        "per_intent": per_intent,
        "ledger_splits": {str(index): split for index, split in splits.items()},
        "ledger_details": details,
        "totals": totals,
        "dropped_as_duplicate_or_unanswerable": dropped,
        "test_quick": len(quick),
        "counts": counts,
        "templates": {
            intent.name: {
                "total": len(intent.templates),
                TRAIN: len(pools[intent.name][TRAIN]),
                VAL: len(pools[intent.name][VAL]),
                TEST: len(pools[intent.name][TEST]),
            }
            for intent in INTENTS
        },
    }


def build_dataset(
    out_dir: Path,
    ledgers: int,
    per_intent: int,
    seed: int,
    variant: VariantConfig = BASE_VARIANT,
) -> dict[str, Any]:
    """Write ledgers, train/val/test JSONL, test_quick.jsonl and manifest.json into ``out_dir``."""
    if per_intent < 1:
        raise ValueError("per_intent must be at least 1.")
    out_dir = Path(out_dir)
    if (out_dir / "manifest.json").exists():
        raise FileExistsError("The output folder already holds a dataset; choose an empty folder.")
    ledger_dir = out_dir / "ledgers"
    ledger_dir.mkdir(parents=True, exist_ok=True)
    splits = ledger_splits(ledgers, seed)
    pools: Pools = {
        intent.name: template_pools(intent.sealed_templates if variant.holdout else intent.templates)
        for intent in INTENTS
    }
    records: dict[str, list[dict[str, Any]]] = {split: [] for split in SPLITS}
    dropped: dict[str, int] = {split: 0 for split in SPLITS}
    details: list[dict[str, Any]] = []
    for index in range(ledgers):
        split = splits[index]
        profile = profile_for(seed, index, variant.profiles)
        knobs = ledger_knobs(variant, seed, index)
        info = build_ledger(ledger_dir / f"ledger_{index}.db", ledger_seed(seed, index), profile, knobs)
        details.append({"ledger": f"ledgers/ledger_{index}.db", "split": split, "profile": profile,
                        "seed": info.seed, "as_of": info.as_of.isoformat(),
                        "amount_scale_percent": info.amount_scale_percent})  # fmt: skip
        conn = open_readonly(info.path)
        try:
            rows, missing = _ledger_records(
                conn, info, index, split, pools, per_intent, seed, build_facts(conn, info.as_of), variant
            )
        finally:
            conn.close()
        records[split].extend(rows)
        dropped[split] += missing
    held = frozenset(t.template_id for pool in pools.values() for t in pool[VAL])
    assert_no_leakage([record for split in SPLITS for record in records[split]], held)
    quick = _quick_sample(records[TEST], seed)
    for split in SPLITS:
        _write_jsonl(out_dir / f"{split}.jsonl", records[split])
    _write_jsonl(out_dir / "test_quick.jsonl", quick)
    manifest = _manifest(seed, ledgers, per_intent, splits, details, records, dropped, quick, pools, variant)
    manifest["dataset_hash"] = _dataset_hash(out_dir)
    manifest["holdout"] = variant.holdout
    if variant.holdout:
        (out_dir / HOLDOUT_NOTE_FILE).write_text(HOLDOUT_NOTE, encoding="utf-8", newline=JSON_NEWLINE)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + JSON_NEWLINE, encoding="utf-8", newline=JSON_NEWLINE
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build synthetic FinSight ledgers and a question dataset.")
    parser.add_argument("--out", required=True, type=Path, help="Empty output folder.")
    parser.add_argument("--variant", choices=tuple(VARIANTS), default="base", help="Named dataset variant.")
    parser.add_argument("--ledgers", type=int, default=None,
                        help="Number of ledgers (at least 3). Default: the variant's own count.")
    parser.add_argument("--per-intent", type=int, default=DEFAULT_PER_INTENT,
                        help="Questions per intent per ledger.")
    parser.add_argument("--seed", type=int, default=None,
                        help=f"Base seed. Default: {DEFAULT_SEED} plus the variant's seed offset.")
    args = parser.parse_args(argv)
    variant = get_variant(args.variant)
    ledgers = args.ledgers if args.ledgers is not None else variant.ledgers
    seed = args.seed if args.seed is not None else DEFAULT_SEED + variant.seed_offset
    started = time.perf_counter()
    manifest = build_dataset(args.out, ledgers, args.per_intent, seed, variant)
    elapsed = time.perf_counter() - started
    print(f"Wrote {manifest['totals']['all']} records to {args.out} in {elapsed:.1f}s")
    print("Per split:", dict(Counter({k: manifest["totals"][k] for k in SPLITS})))
    return 0


if __name__ == "__main__":
    sys.exit(main())
