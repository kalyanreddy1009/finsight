"""Ledger and phrasing splits, and the leakage checks that guard them."""

import argparse
import itertools
import json
import random
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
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
LEGACY_VARIANT = "base"  # manifests written before variants existed were the base dataset
VALUE_SPLITS = (VAL, TEST)


@dataclass(frozen=True)
class BuiltDataset:
    """One built dataset folder: its variant, its ledgers and its records by split."""

    folder: Path
    variant: str
    details: list[dict]
    records: dict[str, list[dict]]


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load_dataset(folder: Path) -> BuiltDataset:
    """Read a built dataset folder. A manifest without a variant key is treated as the base dataset."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    records = {split: _read_jsonl(folder / f"{split}.jsonl") for split in SPLITS}
    return BuiltDataset(folder, manifest.get("variant", LEGACY_VARIANT), manifest["ledger_details"], records)


def _normal_question(text: str) -> str:
    """Lower case, punctuation removed, single spaces: letters, digits and spaces only."""
    kept = "".join(char for char in text.lower() if char.isalnum() or char.isspace())
    return " ".join(kept.split())


def _questions(dataset: BuiltDataset, splits: tuple[str, ...]) -> set[str]:
    return {_normal_question(r["question"]) for split in splits for r in dataset.records[split]}


def _question_overlaps(first: BuiltDataset, second: BuiltDataset) -> set[str]:
    """Normalised questions a train split shares with the other variant's val or test. The sealed holdout's
    train split is never trained on, so it is not compared; only its val and test are."""
    found: set[str] = set()
    for train_side, other in ((first, second), (second, first)):
        if train_side.variant == other.variant or train_side.variant == SEALED_VARIANT:
            continue
        found |= _questions(train_side, (TRAIN,)) & _questions(other, VALUE_SPLITS)
    return found


def assert_no_cross_variant_leakage(first: Path, second: Path) -> None:
    """Raise ValueError if two built datasets share a ledger seed, if either is the sealed holdout and the
    two use a household profile in common, or if a train question's text (case and spacing ignored)
    appears in the other variant's val or test, or in the sealed holdout's val or test."""
    left, right = load_dataset(first), load_dataset(second)
    shared_seeds = {d["seed"] for d in left.details} & {d["seed"] for d in right.details}
    if shared_seeds:
        raise ValueError(f"ledger seed(s) shared across variants {left.variant} and {right.variant}: "
                         f"{sorted(shared_seeds)}")
    if SEALED_VARIANT in (left.variant, right.variant):
        shared_profiles = {d["profile"] for d in left.details} & {d["profile"] for d in right.details}
        if shared_profiles:
            raise ValueError(f"profile(s) shared with the sealed holdout: {sorted(shared_profiles)}")
    overlaps = _question_overlaps(left, right)
    if overlaps:
        sample = sorted(overlaps)[:3]
        raise ValueError(f"{len(overlaps)} question(s) in train of one variant appear in the other "
                         f"({left.variant} vs {right.variant}), e.g. {sample}")


def _failure_reason(error: Exception) -> str:
    if isinstance(error, KeyError):
        return f"manifest or record is missing key {error.args[0]!r}"
    if isinstance(error, json.JSONDecodeError):
        return f"invalid JSON ({error.msg})"
    return error.strerror or str(error)


def _validated(folder: Path) -> BuiltDataset:
    """Load a dataset folder and read every field the checks use, so unreadable input fails here."""
    dataset = load_dataset(folder)
    {(detail["seed"], detail["profile"]) for detail in dataset.details}
    _questions(dataset, SPLITS)
    return dataset


def main(argv: list[str] | None = None) -> int:
    """`check <dir> <dir>...`: run the cross-variant checks on every pair of built datasets."""
    parser = argparse.ArgumentParser(description="Leakage checks across built dataset folders.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Check every pair of dataset folders for leakage.")
    check.add_argument("folders", nargs="+", type=Path, help="Built dataset folders with a manifest.json.")
    args = parser.parse_args(argv)
    if len(args.folders) < 2:
        parser.error("check needs at least two dataset folders.")
    for folder in args.folders:
        try:
            _validated(folder)
        except (OSError, KeyError, json.JSONDecodeError) as error:
            print(f"{folder}: {_failure_reason(error)}", file=sys.stderr)
            return 1
    failures = []
    for first, second in itertools.combinations(args.folders, 2):
        try:
            assert_no_cross_variant_leakage(first, second)
        except ValueError as error:
            failures.append(f"LEAKAGE {first} vs {second}: {error}")
    for failure in failures:
        print(failure, file=sys.stderr)
    if not failures:
        print(f"No leakage across {len(args.folders)} dataset folders.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
