"""TPU smoke kernel: SFT building, loss mask, manifest discovery, summary assembly, metadata privacy."""

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

KERNEL_DIR = Path(__file__).resolve().parent.parent / "kaggle" / "tpu_smoke"
spec = importlib.util.spec_from_file_location("tpu_smoke", KERNEL_DIR / "tpu_smoke.py")
assert spec is not None and spec.loader is not None
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def record(tool: str = "spending_by_category", **overrides: Any) -> dict[str, Any]:
    base = {
        "id": "train-001",
        "as_of": "2026-03-14",
        "question": "What was my total spending on Health in 2025-11?",
        "expected_behavior": "answer",
        "expected_tool": tool,
        "expected_args": {"start_date": "2025-11-01", "end_date": "2025-11-30"},
    }
    return {**base, **overrides}


FIXTURE = [
    record(),
    record("account_balances", id="train-002", question="show balances", expected_args={}),
    record(id="train-003", expected_behavior="decline", expected_tool=None, expected_args={}),
]


def test_tool_schemas_cover_only_trainable_tools() -> None:
    tools = smoke.tool_schemas(FIXTURE)

    assert [tool["function"]["name"] for tool in tools] == ["account_balances", "spending_by_category"]
    properties = tools[1]["function"]["parameters"]["properties"]
    assert properties == {"end_date": {"type": "string"}, "start_date": {"type": "string"}}


def test_build_messages_has_exact_shape() -> None:
    tools = smoke.tool_schemas(FIXTURE)

    messages = smoke.build_messages(FIXTURE[0], tools)

    assert [message["role"] for message in messages] == ["system", "user", "assistant"]
    assert "account_balances" in messages[0]["content"] and "2026-03-14" in messages[0]["content"]
    assert messages[1]["content"] == FIXTURE[0]["question"]
    assert messages[2] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "type": "function",
                "function": {
                    "name": "spending_by_category",
                    "arguments": {"start_date": "2025-11-01", "end_date": "2025-11-30"},
                },
            }
        ],
    }


def test_select_records_skips_declines_and_splits_held_out() -> None:
    chosen, held_out = smoke.select_records(FIXTURE, limit=1, seed=1)

    assert len(chosen) == 1
    assert held_out["id"] != chosen[0]["id"]
    assert all(smoke.is_trainable(item) for item in [*chosen, held_out])


def test_select_records_needs_two_usable_records() -> None:
    with pytest.raises(smoke.StepError):
        smoke.select_records([FIXTURE[0], FIXTURE[2]], limit=5, seed=1)


def test_mask_labels_supervises_only_tokens_after_the_prompt() -> None:
    ids, labels = smoke.mask_labels([1, 2, 3], [1, 2, 3, 7, 8], max_len=10)

    assert ids == [1, 2, 3, 7, 8]
    assert labels == [-100, -100, -100, 7, 8]


def test_mask_labels_truncates_and_handles_diverging_prompt() -> None:
    ids, labels = smoke.mask_labels([1, 2, 9], [1, 2, 3, 7, 8], max_len=4)

    assert ids == [1, 2, 3, 7]
    assert labels == [-100, -100, 3, 7]


def test_padded_length_rounds_up_and_caps() -> None:
    assert smoke.padded_length([100, 300]) == 384
    assert smoke.padded_length([5000]) == smoke.MAX_LEN


def test_render_uses_template_then_falls_back() -> None:
    class Good:
        def apply_chat_template(self, messages: Any, **kwargs: Any) -> str:
            assert kwargs["enable_thinking"] is False and kwargs["tools"] == []
            return "templated"

    class Broken:
        def apply_chat_template(self, messages: Any, **kwargs: Any) -> str:
            raise ValueError("no tools support")

    messages = smoke.build_messages(FIXTURE[0], smoke.tool_schemas(FIXTURE))

    assert smoke.render(Good(), messages, [], generation=False) == ("templated", True)
    text, used_template = smoke.render(Broken(), messages, [], generation=False)
    assert used_template is False
    assert "<tool_call>" in text and text.endswith("<|im_end|>\n")
    prompt, _ = smoke.render(Broken(), messages[:-1], [], generation=True)
    assert prompt.endswith("<|im_start|>assistant\n")


def test_parse_tool_name_reads_both_qwen_formats() -> None:
    xml = "<tool_call>\n<function=monthly_summary>\n<parameter=month>x</parameter>\n</function>\n</tool_call>"
    as_json = '<tool_call>\n{"name": "bills", "arguments": {}}\n</tool_call>'

    assert smoke.parse_tool_name(xml) == "monthly_summary"
    assert smoke.parse_tool_name(as_json) == "bills"
    assert smoke.parse_tool_name("plain answer") is None


def test_summarize_training_excludes_warmup_steps() -> None:
    result = smoke.summarize_training([3.0, 2.0, 1.0, 0.5], [60.0, 5.0, 1.0, 1.0], [100, 100, 100, 100])

    assert result["loss_step_1"] == 3.0 and result["loss_last_step"] == 0.5
    assert result["first_step_s"] == 60.0 and result["median_step_s"] == 1.0
    assert result["tokens_per_s"] == 100.0


def write_manifest(folder: Path, variant: str, with_train: bool = True) -> None:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"variant": variant}), encoding="utf-8")
    if with_train:
        (folder / "train.jsonl").write_text("", encoding="utf-8")


def test_find_dataset_root_matches_variant(tmp_path: Path) -> None:
    write_manifest(tmp_path / "other", "d1")
    write_manifest(tmp_path / "empty", "base", with_train=False)
    write_manifest(tmp_path / "ds" / "synth", "base")
    (tmp_path / "ds" / "broken").mkdir()
    (tmp_path / "ds" / "broken" / "manifest.json").write_text("{not json", encoding="utf-8")

    assert smoke.find_dataset_root("base", tmp_path) == tmp_path / "ds" / "synth"


def test_find_dataset_root_reports_missing(tmp_path: Path) -> None:
    write_manifest(tmp_path / "other", "d1")

    with pytest.raises(smoke.StepError, match="base"):
        smoke.find_dataset_root("base", tmp_path)


def test_stage_records_failure_and_summary_keeps_going() -> None:
    steps: dict[str, str] = {}

    def boom() -> None:
        raise smoke.StepError("pip exploded")

    assert smoke.stage(steps, "install", boom) is None
    assert smoke.stage(steps, "env_report", lambda: {"ok": True}) == {"ok": True}
    summary = smoke.assemble_summary(steps, {"path_used": None})

    assert steps["install"] == "failed: pip exploded"
    assert summary["failed_stages"] == ["install"]
    assert summary["overall"] == "failed" and summary["path_used"] is None
    assert smoke.assemble_summary({"a": "ok"}, {})["overall"] == "ok"


def test_kernel_metadata_is_private_tpu_only_and_names_the_dataset() -> None:
    meta = json.loads((KERNEL_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))

    assert meta["is_private"] is True
    assert meta["enable_tpu"] is True and meta["enable_gpu"] is False
    assert meta["enable_internet"] is True
    assert meta["code_file"] == "tpu_smoke.py" and meta["kernel_type"] == "script"
    assert meta["id"] == "pavanmasani/finsight-tpu-smoke"
    assert meta["dataset_sources"] == ["pavanmasani/finsight-synth-base"]
    assert meta["competition_sources"] == [] and meta["kernel_sources"] == []


class FakeLayer:
    def __init__(self) -> None:
        self._gradient_checkpointing_func = "torch.utils.checkpoint"


class FakeModel:
    def __init__(self, layers: list[object]) -> None:
        self.layers = layers

    def modules(self) -> list[object]:
        return [self, *self.layers]


def test_xla_checkpointing_replaces_torch_checkpoint_on_every_layer() -> None:
    layers = [FakeLayer(), FakeLayer(), object()]

    def xla_checkpoint(*args: object, **kwargs: object) -> None:
        return None

    count = smoke.use_xla_checkpointing(FakeModel(layers), xla_checkpoint)

    assert count == 2
    assert all(layer._gradient_checkpointing_func is xla_checkpoint for layer in layers[:2])


def test_xla_checkpointing_without_checkpointed_layers_fails_loudly() -> None:
    with pytest.raises(smoke.StepError, match="no gradient-checkpointed layers"):
        smoke.use_xla_checkpointing(FakeModel([object()]), lambda: None)
