"""Turn saved eval trajectories into chat-format fine-tuning examples (Qwen3.5 chat-template field names).

Run from the backend folder:
    uv run python finetune/export_sft.py --trajectories a.jsonl,b.jsonl --out train_sft.jsonl --seed 42

Each trajectory line from eval_dataset --save-trajectories becomes {"messages": [...], "tools": [...]}. A
think-on trajectory also yields a no-think copy with reasoning_content removed, unless --no-think-copies is
given. Every example is validated; an invalid trajectory is skipped and counted by reason. Identical examples
are dropped, and the rest are shuffled with the seed.
"""

import argparse
import json
import random
import sys
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Row = dict[str, Any]
TRAJECTORY_KEYS = ("id", "intent", "variant", "mode", "think", "messages", "tools")
THINK_ON = "on"
THINK_OFF = "off"
NO_THINK_COPY = "on (no-think copy)"
SEALED_VARIANT = "sealed"
EVAL_ID_PREFIXES = ("val-", "test-")
THINK_TAG = "<think>"
ROLES = frozenset({"system", "user", "assistant", "tool"})
DEFAULT_SEED = 42


class ExportError(Exception):
    """A trajectory file cannot be read. The message says what to fix."""


@dataclass
class ExportReport:
    examples: list[Row] = field(default_factory=list)
    read: int = 0
    duplicates: int = 0
    think_counts: Counter[str] = field(default_factory=Counter)
    intent_counts: Counter[str] = field(default_factory=Counter)
    skipped: Counter[str] = field(default_factory=Counter)
    no_think_copy_dropped: int = 0


def _call_problem(call: Any) -> str | None:
    if not isinstance(call, dict) or call.get("type") != "function":
        return "tool call is not a function call"
    function = call.get("function")
    if not isinstance(function, dict):
        return "tool call has no function"
    name = function.get("name")
    if not isinstance(name, str) or not name:
        return "tool call has no name"
    if not isinstance(function.get("arguments"), dict):
        return "tool call arguments are not an object"
    return None


def _assistant_problem(message: Row) -> str | None:
    calls = message.get("tool_calls", [])
    if not isinstance(calls, list):
        return "tool_calls is not a list"
    problem = next((found for found in map(_call_problem, calls) if found), None)
    if problem is not None:
        return problem
    if not calls and not message["content"].strip():
        return "assistant message is empty"
    reasoning = message.get("reasoning_content")
    if reasoning is not None and not isinstance(reasoning, str):
        return "reasoning_content is not text"
    return None


def check_messages(messages: Any) -> str | None:
    """Why a message list is not a valid exchange, or None when it is. The order must be an optional system
    message, then user and assistant turns. Every tool call is answered, in order, by a tool message with the
    same name. The last message is an assistant answer with text and no tool call."""
    if not isinstance(messages, list) or not messages:
        return "messages missing or empty"
    if any(not isinstance(message, dict) for message in messages):
        return "message is not an object"
    if any(message.get("role") not in ROLES for message in messages):
        return "unknown role"
    if any(message["role"] == "system" for message in messages[1:]):
        return "system message not first"
    if not any(message["role"] == "user" for message in messages):
        return "no user message"
    owed: deque[str] = deque()
    for message in messages:
        role = message["role"]
        if role == "tool":
            if not owed:
                return "tool result without a tool call"
            if message.get("name") != owed.popleft():
                return "tool result does not answer its call"
            if not isinstance(message.get("content"), str):
                return "tool result content is not text"
            continue
        if owed:
            return "tool call without a tool result"
        if not isinstance(message.get("content"), str):
            return f"{role} content is not text"
        if role == "assistant":
            problem = _assistant_problem(message)
            if problem is not None:
                return problem
            owed.extend(call["function"]["name"] for call in message.get("tool_calls", []))
    if owed:
        return "tool call without a tool result"
    last = messages[-1]
    if last["role"] != "assistant" or last.get("tool_calls") or not last["content"].strip():
        return "final message is not a non-empty assistant answer"
    return None


def read_trajectory(line: str, allow_eval_splits: bool = False) -> tuple[Row | None, str | None]:
    """The trajectory, or None with the reason it was skipped. Sealed-split trajectories are never exported;
    validation and test ids only with allow_eval_splits."""
    try:
        item = json.loads(line)
    except ValueError:
        return None, "not valid JSON"
    if not isinstance(item, dict):
        return None, "not a JSON object"
    if any(key not in item for key in TRAJECTORY_KEYS):
        return None, "missing keys"
    if item["variant"] == SEALED_VARIANT:
        return None, "sealed split"
    if not allow_eval_splits and str(item["id"]).startswith(EVAL_ID_PREFIXES):
        return None, "eval split id"
    if item["think"] not in (THINK_ON, THINK_OFF):
        return None, "unknown think mode"
    tools = item["tools"]
    if not isinstance(tools, list) or any(not isinstance(tool, dict) for tool in tools):
        return None, "tools is not a list of objects"
    problem = check_messages(item["messages"])
    if problem is not None:
        return None, problem
    return item, None


def no_think_copy(messages: Sequence[Row]) -> list[Row]:
    return [
        {key: value for key, value in message.items() if key != "reasoning_content"} for message in messages
    ]


def _has_think_tag(messages: Sequence[Row]) -> bool:
    return any(THINK_TAG in message["content"] for message in messages if message["role"] == "assistant")


def examples_for(item: Row, think_copies: bool) -> list[tuple[str, Row]]:
    """(think label, example) pairs for one valid trajectory. A no-think copy is left out when an assistant
    message still carries a literal think tag, because removing reasoning would not remove it."""
    pairs = [(item["think"], {"messages": item["messages"], "tools": item["tools"]})]
    if item["think"] == THINK_ON and think_copies and not _has_think_tag(item["messages"]):
        copy = {"messages": no_think_copy(item["messages"]), "tools": item["tools"]}
        pairs.append((NO_THINK_COPY, copy))
    return pairs


def export(
    paths: Sequence[Path], seed: int, think_copies: bool, allow_eval_splits: bool = False
) -> ExportReport:
    report = ExportReport()
    seen: set[str] = set()
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            raise ExportError(f"{path.name} is not UTF-8 text") from None
        except OSError as error:
            raise ExportError(f"cannot read {path.name}: {error.strerror}") from None
        for line in lines:
            if not line.strip():
                continue
            report.read += 1
            item, reason = read_trajectory(line, allow_eval_splits)
            if item is None:
                report.skipped[reason or "invalid"] += 1
                continue
            if think_copies and item["think"] == THINK_ON and _has_think_tag(item["messages"]):
                report.no_think_copy_dropped += 1
            for label, example in examples_for(item, think_copies):
                key = json.dumps(example, sort_keys=True, ensure_ascii=False)
                if key in seen:
                    report.duplicates += 1
                    continue
                seen.add(key)
                report.examples.append(example)
                report.think_counts[label] += 1
                report.intent_counts[item["intent"]] += 1
    random.Random(seed).shuffle(report.examples)
    return report


def _counts(counter: Counter[str]) -> str:
    return ", ".join(f"{key}={value}" for key, value in sorted(counter.items())) or "none"


def _paths(value: str) -> list[Path]:
    paths = [Path(item.strip()) for item in value.split(",") if item.strip()]
    if not paths:
        raise argparse.ArgumentTypeError("give at least one trajectory file")
    return paths


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export saved eval trajectories as SFT examples.")
    parser.add_argument("--trajectories", required=True, type=_paths, help="comma-separated JSONL files")
    parser.add_argument("--out", required=True, type=Path, help="training JSONL to write")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="seed for the shuffle")
    parser.add_argument(
        "--no-think-copies", action="store_true", help="do not add no-think copies of think-on trajectories"
    )
    parser.add_argument(
        "--allow-eval-splits",
        action="store_true",
        help="also export validation and test ids (sealed trajectories are never exported)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if any(not path.is_file() for path in args.trajectories):
        print("export_sft: a trajectory file was not found.", file=sys.stderr)
        return 1
    try:
        report = export(
            args.trajectories,
            args.seed,
            think_copies=not args.no_think_copies,
            allow_eval_splits=args.allow_eval_splits,
        )
        if not report.examples:
            print("export_sft: no valid examples; nothing written.", file=sys.stderr)
            return 1
        lines = "".join(json.dumps(example, ensure_ascii=False) + "\n" for example in report.examples)
        args.out.write_text(lines, encoding="utf-8")
    except ExportError as error:
        print(f"export_sft: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"export_sft: cannot write {args.out.name}: {error.strerror}", file=sys.stderr)
        return 1
    print(
        f"export_sft: read {report.read} trajectories, wrote {len(report.examples)} examples to {args.out}."
    )
    print(f"  by think mode: {_counts(report.think_counts)}")
    print(f"  by intent: {_counts(report.intent_counts)}")
    print(f"  skipped trajectories: {sum(report.skipped.values())} ({_counts(report.skipped)})")
    print(f"  duplicates dropped: {report.duplicates}")
    print(f"  no_think_copy_dropped: {report.no_think_copy_dropped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
