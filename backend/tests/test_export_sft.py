"""SFT exporter: message validation, no-think copies, de-duplication, seeded shuffle and counted skips."""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from finetune import export_sft as ex


def messages_with_thinking() -> list[dict[str, Any]]:
    return [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "What bills are due?"},
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "Use the bills tool.",
            "tool_calls": [{"type": "function", "function": {"name": "bills", "arguments": {}}}],
        },
        {"role": "tool", "name": "bills", "content": '{"bills": []}'},
        {"role": "assistant", "content": "No bills are due.", "reasoning_content": "Nothing due."},
    ]


def trajectory(
    messages: Any = None, *, think: str = "on", intent: str = "bills", record_id: str = "r1"
) -> dict[str, Any]:
    return {
        "id": record_id,
        "intent": intent,
        "variant": "base",
        "model": "teacher",
        "mode": "tools",
        "think": think,
        "messages": messages_with_thinking() if messages is None else messages,
        "tools": [{"type": "function", "function": {"name": "bills", "parameters": {}}}],
    }


def write_lines(path: Path, lines: list[Any]) -> Path:
    text = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)
    path.write_text(text, encoding="utf-8")
    return path


def user_then_answer(content: str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": content}]


def calling(arguments: Any) -> dict[str, Any]:
    """An assistant message that calls the bills tool with the given arguments."""
    call = {"type": "function", "function": {"name": "bills", "arguments": arguments}}
    return {"role": "assistant", "content": "", "tool_calls": [call]}


@pytest.mark.parametrize(
    ("messages", "reason"),
    [
        ([], "messages missing or empty"),
        ([{"role": "user", "content": "hi"}], "final message is not a non-empty assistant answer"),
        (
            [{"role": "user", "content": "hi"}, {"role": "assistant", "content": " "}],
            "assistant message is empty",
        ),
        ([{"role": "assistant", "content": "hi"}], "no user message"),
        (
            [{"role": "user", "content": "hi"}, {"role": "tool", "name": "x", "content": "{}"}],
            "tool result without a tool call",
        ),
        (
            [
                {"role": "user", "content": "hi"},
                calling({}),
                {"role": "tool", "name": "budgets", "content": "{}"},
                {"role": "assistant", "content": "done"},
            ],
            "tool result does not answer its call",
        ),
        (
            [
                {"role": "user", "content": "hi"},
                calling({}),
                {"role": "assistant", "content": "done"},
            ],
            "tool call without a tool result",
        ),
        (
            [
                {"role": "user", "content": "hi"},
                {"role": "assistant", "content": "a"},
                {"role": "system", "content": "s"},
            ],
            "system message not first",
        ),
        ([{"role": "bot", "content": "x"}, {"role": "user", "content": "hi"}], "unknown role"),
        (
            [
                {"role": "user", "content": "q"},
                {"role": "assistant", "content": "a"},
                {"role": "user", "content": "q2"},
            ],
            "final message is not a non-empty assistant answer",
        ),
    ],
)
def test_check_messages_names_each_invalid_shape(messages: list[dict[str, Any]], reason: str) -> None:
    assert ex.check_messages(messages) == reason


def test_check_messages_accepts_a_valid_exchange_with_history() -> None:
    history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "before"}]
    assert ex.check_messages(messages_with_thinking()) is None
    assert ex.check_messages([{"role": "system", "content": "s"}, *history, *user_then_answer("ok")]) is None


def test_think_on_trajectory_exports_the_original_and_a_no_think_copy(tmp_path: Path) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory()])
    report = ex.export([source], seed=1, think_copies=True)
    assert len(report.examples) == 2
    assert report.think_counts == Counter({"on": 1, ex.NO_THINK_COPY: 1})
    copies = [example for example in report.examples if "reasoning_content" not in json.dumps(example)]
    assert len(copies) == 1
    assert copies[0]["messages"][4] == {"role": "assistant", "content": "No bills are due."}
    assert copies[0]["messages"][2]["tool_calls"] == messages_with_thinking()[2]["tool_calls"]
    assert copies[0]["tools"] == trajectory()["tools"]


def test_no_think_copies_flag_suppresses_the_copy(tmp_path: Path) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory()])
    report = ex.export([source], seed=1, think_copies=False)
    assert len(report.examples) == 1
    assert report.think_counts == Counter({"on": 1})


def test_think_off_trajectory_gets_no_copy(tmp_path: Path) -> None:
    plain = [
        {"role": "user", "content": "What bills are due?"},
        {"role": "assistant", "content": "None."},
    ]
    source = write_lines(tmp_path / "a.jsonl", [trajectory(plain, think="off")])
    report = ex.export([source], seed=1, think_copies=True)
    assert report.examples == [{"messages": plain, "tools": trajectory()["tools"]}]
    assert report.think_counts == Counter({"off": 1})


def test_identical_trajectories_are_de_duplicated(tmp_path: Path) -> None:
    plain = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    lines = [trajectory(plain, think="off"), trajectory(plain, think="off", record_id="r2")]
    report = ex.export([write_lines(tmp_path / "a.jsonl", lines)], seed=1, think_copies=True)
    assert len(report.examples) == 1
    assert report.duplicates == 1


def test_every_exported_example_is_a_valid_exchange(tmp_path: Path) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory(), trajectory(intent="rent", record_id="r2")])
    report = ex.export([source], seed=3, think_copies=True)
    assert report.examples
    for example in report.examples:
        assert ex.check_messages(example["messages"]) is None
        assert isinstance(example["tools"], list)
        for message in example["messages"]:
            for call in message.get("tool_calls", []):
                assert isinstance(call["function"]["arguments"], dict)


def test_malformed_trajectories_are_skipped_with_counted_reasons(tmp_path: Path) -> None:
    unanswered = [
        {"role": "user", "content": "q"},
        calling({}),
        {"role": "assistant", "content": "a"},
    ]
    string_arguments = [
        {"role": "user", "content": "q"},
        calling("{}"),
        {"role": "tool", "name": "bills", "content": "{}"},
        {"role": "assistant", "content": "a"},
    ]
    lines = [
        trajectory(unanswered, think="off"),
        trajectory([{"role": "user", "content": "q"}], think="off"),
        trajectory(string_arguments, think="off"),
        "{not json",
        {"id": "only-an-id"},
        trajectory(user_then_answer("fine"), think="off"),
    ]
    report = ex.export([write_lines(tmp_path / "a.jsonl", lines)], seed=1, think_copies=True)
    assert report.read == 6
    assert report.skipped == Counter(
        {
            "tool call without a tool result": 1,
            "final message is not a non-empty assistant answer": 1,
            "tool call arguments are not an object": 1,
            "not valid JSON": 1,
            "missing keys": 1,
        }
    )
    assert len(report.examples) == 1


def test_the_shuffle_is_repeatable_for_one_seed(tmp_path: Path) -> None:
    lines = [trajectory(user_then_answer(f"answer {n}"), think="off", record_id=f"r{n}") for n in range(8)]
    source = write_lines(tmp_path / "a.jsonl", lines)
    first = ex.export([source], seed=7, think_copies=False).examples
    second = ex.export([source], seed=7, think_copies=False).examples
    assert first == second
    assert len(first) == 8


def test_counts_by_intent_are_kept(tmp_path: Path) -> None:
    lines = [
        trajectory(intent="bills", record_id="a"),
        trajectory(user_then_answer("Nothing due."), think="off", intent="rent", record_id="b"),
    ]
    report = ex.export([write_lines(tmp_path / "a.jsonl", lines)], seed=1, think_copies=False)
    assert report.intent_counts == Counter({"bills": 1, "rent": 1})


def test_main_writes_the_training_file_and_prints_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory(), "{bad"])
    out = tmp_path / "train_sft.jsonl"
    code = ex.main(["--trajectories", str(source), "--out", str(out), "--seed", "5"])
    assert code == 0
    written = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(written) == 2
    printed = capsys.readouterr().out
    assert "by think mode: on=1, on (no-think copy)=1" in printed
    assert "by intent: bills=2" in printed
    assert "skipped trajectories: 1 (not valid JSON=1)" in printed


def test_main_writes_nothing_when_no_example_is_valid(tmp_path: Path) -> None:
    source = write_lines(tmp_path / "a.jsonl", ["{bad"])
    out = tmp_path / "train_sft.jsonl"
    assert ex.main(["--trajectories", str(source), "--out", str(out)]) == 1
    assert not out.exists()


def test_main_refuses_a_missing_trajectory_file(tmp_path: Path) -> None:
    out = tmp_path / "train_sft.jsonl"
    assert ex.main(["--trajectories", str(tmp_path / "none.jsonl"), "--out", str(out)]) == 1
    assert not out.exists()


# ------------------------------------------------------------- review: splits, think tags, messages


def test_sealed_trajectories_are_never_exported_even_with_the_eval_split_flag(tmp_path: Path) -> None:
    sealed = {**trajectory(record_id="s1"), "variant": "sealed"}
    source = write_lines(tmp_path / "a.jsonl", [sealed])
    for allow in (False, True):
        report = ex.export([source], seed=1, think_copies=False, allow_eval_splits=allow)
        assert report.examples == []
        assert report.skipped == Counter({"sealed split": 1})


@pytest.mark.parametrize("record_id", ["val-1", "test-9"])
def test_validation_and_test_ids_are_skipped_unless_allowed(tmp_path: Path, record_id: str) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory(record_id=record_id, think="off")])
    default = ex.export([source], seed=1, think_copies=False)
    assert default.examples == []
    assert default.skipped == Counter({"eval split id": 1})
    allowed = ex.export([source], seed=1, think_copies=False, allow_eval_splits=True)
    assert len(allowed.examples) == 1


def test_a_think_tag_in_content_drops_the_no_think_copy_and_is_counted(tmp_path: Path) -> None:
    tagged = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "<think>x</think> a"},
    ]
    source = write_lines(tmp_path / "a.jsonl", [trajectory(tagged, think="on")])
    report = ex.export([source], seed=1, think_copies=True)
    assert report.think_counts == Counter({"on": 1})
    assert report.no_think_copy_dropped == 1
    assert report.skipped == Counter()


def test_main_reports_dropped_no_think_copies_apart_from_skipped_trajectories(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tagged = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "<think>x</think> a"},
    ]
    source = write_lines(tmp_path / "a.jsonl", [trajectory(tagged, think="on")])
    out = tmp_path / "train_sft.jsonl"
    assert ex.main(["--trajectories", str(source), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "no_think_copy_dropped: 1" in printed
    assert "skipped trajectories: 0 (none)" in printed


def test_main_passes_the_eval_split_flag_through(tmp_path: Path) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory(record_id="val-1", think="off")])
    out = tmp_path / "train_sft.jsonl"
    assert ex.main(["--trajectories", str(source), "--out", str(out)]) == 1
    assert ex.main(["--trajectories", str(source), "--out", str(out), "--allow-eval-splits"]) == 0


def test_a_write_error_names_the_output_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = write_lines(tmp_path / "a.jsonl", [trajectory(think="off")])
    out = tmp_path / "missing_folder" / "train_sft.jsonl"
    assert ex.main(["--trajectories", str(source), "--out", str(out)]) == 1
    assert "train_sft.jsonl" in capsys.readouterr().err
