"""Ledger and phrasing splits, and the leakage checks that guard them."""

import json
import random
from collections.abc import Iterable, Sequence
from pathlib import Path

from finetune.phrasings import Template

TRAIN, VAL, TEST = "train", "val", "test"
SPLITS = (TRAIN, VAL, TEST)
EVAL_LEDGER_PERCENT = 15


def ledger_splits(count: int, seed: int) -> dict[int, str]:
    """Assign each ledger index to train, val or test: about 70, 15 and 15 percent, shuffled by seed."""
    if count < 3:
        raise ValueError("At least 3 ledgers are needed for train, val and test.")
    held = max(1, (count * EVAL_LEDGER_PERCENT + 50) // 100)
    order = list(range(count))
    random.Random(f"split:{seed}").shuffle(order)
    result: dict[int, str] = {}
    for position, ledger in enumerate(order):
        if position < held:
            result[ledger] = TEST
        elif position < 2 * held:
            result[ledger] = VAL
        else:
            result[ledger] = TRAIN
    return dict(sorted(result.items()))


def held_out_indices(templates: Sequence[Template]) -> set[int]:
    """One held-out template per style: the last template of each style, so six of twelve."""
    last: dict[str, int] = {}
    for index, template in enumerate(templates):
        last[template.style] = index
    return set(last.values())


def template_pools(templates: Sequence[Template]) -> dict[str, tuple[Template, ...]]:
    """Train gets the other templates. Val and test both get the held-out templates, split by ledger."""
    held = held_out_indices(templates)
    train = tuple(t for i, t in enumerate(templates) if i not in held)
    evaluation = tuple(t for i, t in enumerate(templates) if i in held)
    return {TRAIN: train, VAL: evaluation, TEST: evaluation}


def assert_no_leakage(records: Iterable[dict], held_out_ids: frozenset[str]) -> None:
    """Raise ValueError if a ledger or a (ledger, template) pair is in two splits, if a question text
    used in training also appears in val or test, or if a held-out template is used in training.
    Val and test share held-out templates, so identical text between them is allowed."""
    owners: dict[str, str] = {}
    pairs: dict[tuple[str, str], str] = {}
    train_questions: set[str] = set()
    eval_questions: set[str] = set()
    for record in records:
        split = record["split"]
        if split == TRAIN and record["template_id"] in held_out_ids:
            raise ValueError(f"held-out template {record['template_id']} is used in training")
        _claim(owners, record["ledger"], split, "ledger")
        _claim(pairs, (record["ledger"], record["template_id"]), split, "ledger and template pair")
        (train_questions if split == TRAIN else eval_questions).add(record["question"])
    shared = train_questions & eval_questions
    if shared:
        raise ValueError(f"question text crosses splits: {len(shared)} question(s) in train and val/test")


def _claim(table: dict, key: object, split: str, label: str) -> None:
    owner = table.setdefault(key, split)
    if owner != split:
        raise ValueError(f"{label} crosses splits: {owner} and {split}")


SEALED_VARIANT = "sealed"


def _manifest_details(folder: Path) -> tuple[str, list[dict]]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return manifest["variant"], manifest["ledger_details"]


def assert_no_cross_variant_leakage(first: Path, second: Path) -> None:
    """Raise ValueError if two built datasets share a ledger seed, or if either is the sealed holdout and
    the two use a household profile in common. Both folders must hold a manifest.json."""
    first_variant, first_details = _manifest_details(Path(first))
    second_variant, second_details = _manifest_details(Path(second))
    shared_seeds = {d["seed"] for d in first_details} & {d["seed"] for d in second_details}
    if shared_seeds:
        raise ValueError(f"ledger seed(s) shared across variants {first_variant} and {second_variant}: "
                         f"{sorted(shared_seeds)}")
    if SEALED_VARIANT in (first_variant, second_variant):
        shared_profiles = {d["profile"] for d in first_details} & {d["profile"] for d in second_details}
        if shared_profiles:
            raise ValueError(f"profile(s) shared with the sealed holdout: {sorted(shared_profiles)}")
