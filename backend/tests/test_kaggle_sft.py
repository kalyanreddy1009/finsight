"""SFT kernel: dataset discovery, conversation grouping, loss masks, batching, LR schedule, metadata."""

import copy
import importlib.util
import json
import math
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

KERNEL_DIR = Path(__file__).resolve().parent.parent / "kaggle" / "sft"
KERNEL_FILE = KERNEL_DIR / "sft.py"


def load_kernel(name: str = "sft_kernel") -> Any:
    spec = importlib.util.spec_from_file_location(name, KERNEL_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sft = load_kernel()

GOOD_MANIFEST = {"variant": "sft", "synthetic": True, "holdout": False}


def write_dataset(folder: Path, manifest: dict[str, Any], marker: bool = False) -> None:
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "train_sft.jsonl").write_text("", encoding="utf-8")
    if marker:
        (folder / sft.HOLDOUT_MARKER).write_text("", encoding="utf-8")


def conversation(number: int, think: bool = False) -> dict[str, Any]:
    assistant: dict[str, Any] = {"role": "assistant", "content": f"a{number}"}
    if think:
        assistant["reasoning_content"] = f"think {number}"
    return {
        "messages": [
            {"role": "system", "content": "s"},
            {"role": "user", "content": f"q{number}"},
            assistant,
        ],
        "tools": [],
    }


def test_find_sft_root_returns_the_one_usable_folder(tmp_path: Path) -> None:
    write_dataset(tmp_path / "good", GOOD_MANIFEST)
    write_dataset(tmp_path / "base", {"variant": "base", "synthetic": True})

    assert sft.find_sft_root(tmp_path) == tmp_path / "good"


def test_find_sft_root_refuses_holdout(tmp_path: Path) -> None:
    write_dataset(tmp_path / "held", {**GOOD_MANIFEST, "holdout": True})

    with pytest.raises(sft.StepError, match="no usable sft dataset"):
        sft.find_sft_root(tmp_path)


def test_find_sft_root_refuses_marker_file(tmp_path: Path) -> None:
    write_dataset(tmp_path / "marked", GOOD_MANIFEST, marker=True)

    with pytest.raises(sft.StepError, match="no usable sft dataset"):
        sft.find_sft_root(tmp_path)


def test_find_sft_root_refuses_synthetic_not_true(tmp_path: Path) -> None:
    write_dataset(tmp_path / "real", {"variant": "sft", "synthetic": False})
    write_dataset(tmp_path / "unset", {"variant": "sft"})

    with pytest.raises(sft.StepError, match="no usable sft dataset"):
        sft.find_sft_root(tmp_path)


def test_find_sft_root_raises_when_none(tmp_path: Path) -> None:
    with pytest.raises(sft.StepError, match="no usable sft dataset"):
        sft.find_sft_root(tmp_path)


def test_find_sft_root_raises_when_two(tmp_path: Path) -> None:
    write_dataset(tmp_path / "one", GOOD_MANIFEST)
    write_dataset(tmp_path / "two", GOOD_MANIFEST)

    with pytest.raises(sft.StepError, match="more than one"):
        sft.find_sft_root(tmp_path)


def test_strip_reasoning_does_not_mutate_input() -> None:
    messages = conversation(1, think=True)["messages"]
    before = copy.deepcopy(messages)

    stripped = sft.strip_reasoning(messages)

    assert messages == before
    assert all("reasoning_content" not in message for message in stripped)
    assert stripped[2] == {"role": "assistant", "content": "a1"}


def test_group_key_matches_think_and_no_think_copies() -> None:
    think, no_think = conversation(1, think=True), conversation(1)

    assert sft.group_key(think) == sft.group_key(no_think)
    assert sft.group_key(conversation(1)) != sft.group_key(conversation(2))


def test_split_train_val_is_deterministic_and_keeps_pairs_together() -> None:
    rows = []
    for number in range(10):
        rows.append(conversation(number, think=True))
        rows.append(conversation(number))

    train, val = sft.split_train_val(rows, 0.3, 7)
    again_train, again_val = sft.split_train_val(rows, 0.3, 7)

    assert val == again_val and train == again_train
    val_keys = {sft.group_key(row) for row in val}
    train_keys = {sft.group_key(row) for row in train}
    assert not val_keys & train_keys
    assert len(val_keys) == math.ceil(0.3 * 10)
    assert len(val) == 2 * len(val_keys)
    assert len(train) + len(val) == len(rows)


def test_split_train_val_gives_at_least_one_val_group_for_tiny_input() -> None:
    rows = [conversation(1), conversation(2)]

    train, val = sft.split_train_val(rows, 0.03, 42)

    assert len(val) >= 1
    assert len(train) + len(val) == len(rows)


def test_turn_pairs_on_tool_conversation() -> None:
    messages = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": "", "tool_calls": []},
        {"role": "tool", "content": "t", "name": "x"},
        {"role": "assistant", "content": "done"},
    ]

    pairs = sft.turn_pairs(messages)

    assert [len(prefix) for prefix, _ in pairs] == [2, 4]
    assert [len(upto) for _, upto in pairs] == [3, 5]


def test_mask_labels_masks_shared_prefix_without_mismatch() -> None:
    ids, labels, mismatch = sft.mask_labels([1, 2, 3], [1, 2, 3, 7, 8])

    assert ids == [1, 2, 3, 7, 8]
    assert labels == [-100, -100, -100, 7, 8]
    assert mismatch is False


def test_mask_labels_flags_diverging_prompt() -> None:
    ids, labels, mismatch = sft.mask_labels([1, 2, 9], [1, 2, 3, 7, 8])

    assert ids == [1, 2, 3, 7, 8]
    assert labels == [-100, -100, 3, 7, 8]
    assert mismatch is True


def test_bucket_for_boundaries() -> None:
    assert sft.bucket_for(1024) == 1024
    assert sft.bucket_for(1025) == 2048
    assert sft.bucket_for(1) == 1024
    assert sft.bucket_for(8193) is None


def test_build_batches_exact_size_and_shared_bucket() -> None:
    lengths = [100] * 5 + [1500] * 3 + [5000] * 4
    batches = sft.build_batches(lengths, 2, 42, 0)

    assert all(len(indices) == 2 for _, indices in batches)
    for bucket, indices in batches:
        assert all(sft.bucket_for(lengths[index]) == bucket for index in indices)
    assert set(range(len(lengths))) <= {index for _, indices in batches for index in indices}


def test_build_batches_is_deterministic_and_varies_by_epoch() -> None:
    lengths = [100] * 5 + [1500] * 3 + [5000] * 4

    assert sft.build_batches(lengths, 2, 42, 0) == sft.build_batches(lengths, 2, 42, 0)
    assert sft.build_batches(lengths, 2, 42, 0) != sft.build_batches(lengths, 2, 42, 1)


def test_build_batches_wraps_small_bucket_and_drops_overlong() -> None:
    assert sft.build_batches([100], 4, 42, 0) == [(1024, [0, 0, 0, 0])]
    assert sft.build_batches([9000], 2, 42, 0) == []


def test_probe_batches_shortest_first_one_per_bucket() -> None:
    lengths = [100, 1500, 1600, 50]

    assert sft.probe_batches(lengths, 2) == [(1024, [0, 3]), (2048, [1, 2])]
    assert sft.probe_batches([100], 3) == [(1024, [0, 0, 0])]


def test_lr_at_follows_warmup_then_cosine_to_floor() -> None:
    total, peak = 100, 1e-3
    warmup = round(total * sft.WARMUP_FRACTION)
    rates = [sft.lr_at(step, total, peak) for step in range(total)]

    assert 0 < rates[0] <= peak / warmup
    assert rates[warmup - 1] == pytest.approx(peak)
    assert rates[-1] == pytest.approx(peak * sft.MIN_LR_RATIO)
    assert min(rates) >= peak * sft.MIN_LR_RATIO - 1e-12
    after = rates[warmup - 1 :]
    assert all(later <= earlier + 1e-15 for earlier, later in zip(after, after[1:], strict=False))


def test_optimizer_steps_counts_every_micro_batch_with_accum_one() -> None:
    assert sft.GRAD_ACCUM == 1
    assert sft.optimizer_steps(5) == 10
    assert sft.optimizer_steps(3, epochs=1, accum=1) == 3
    assert sft.optimizer_steps(3, epochs=1, accum=2) == 2


def test_next_probe_fits_estimates_compile_growth_quadratically() -> None:
    assert sft.next_probe_fits([], 8192, 0.0) is True
    done = [(1024, 10.0)]

    assert sft.next_probe_fits(done, 2048, 40.0) is True
    assert sft.next_probe_fits(done, 2048, 39.9) is False
    assert sft.next_probe_fits(done, 8192, 640.0) is True
    assert sft.next_probe_fits(done, 8192, 639.0) is False


def test_plan_steps_uses_the_full_plan_when_it_fits() -> None:
    assert sft.plan_steps([1024, 2048], {1024: 1.0, 2048: 2.0}, 100.0, 2) == (4, 1.5)


def test_plan_steps_trims_to_the_time_left_with_the_bucket_mix() -> None:
    steps, mean = sft.plan_steps([3072, 3072, 8192], {3072: 2.0, 8192: 5.0}, 12.0, 2)

    assert mean == pytest.approx(3.0)
    assert steps == 4


def test_plan_steps_with_zero_mean_or_no_time_left() -> None:
    assert sft.plan_steps([1024], {1024: 0.0}, 5.0, 2) == (2, 0.0)
    assert sft.plan_steps([1024], {1024: 2.0}, -5.0, 2) == (0, 2.0)
    assert sft.plan_steps([], {}, 5.0, 2) == (0, 0.0)


def test_within_buckets_keeps_only_probed_buckets() -> None:
    examples = [{"input_ids": [0] * 100}, {"input_ids": [0] * 1500}, {"input_ids": [0] * 5000}]

    kept, dropped = sft.within_buckets(examples, [1024])

    assert kept == [examples[0]]
    assert dropped == 2


def test_worker_timeout_and_train_deadline_follow_the_session_deadline() -> None:
    deadline = 30000.0

    assert sft.worker_timeout("full_fsdp", 1000.0, deadline) == pytest.approx(
        30000 - 1000 - sft.POST_WORKER_S
    )
    assert sft.worker_timeout("full_fsdp", 0.0, 10.0) == sft.MIN_WORKER_S
    assert sft.train_deadline("lora_fsdp", 0.0, deadline) == pytest.approx(deadline - sft.FINISH_RESERVE_S)


def test_dry_paths_keep_their_own_budget_and_timeout() -> None:
    assert sft.worker_timeout("cpu_tiny", 0.0, 0.0) == 3 * 3600
    assert sft.train_deadline("cpu_tiny", 100.0, 0.0) == 100.0 + 3600


def test_fallback_is_not_started_when_the_session_is_nearly_over(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def failing_worker(path_name: str, deadline: float) -> dict[str, Any]:
        calls.append(path_name)
        return {"stages": {"load_model": "failed: out of memory"}, "metrics": {}}

    class FakeClock:
        @staticmethod
        def time() -> float:
            return 1000.0

    monkeypatch.setattr(sft, "run_worker", failing_worker)
    monkeypatch.setattr(sft, "time", FakeClock)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    details: dict[str, Any] = {"attempts": {}}
    steps: dict[str, str] = {}

    sft.run_paths(steps, details, deadline=1000.0 + sft.MIN_PATH_S - 1)

    assert calls == [sft.PATHS[0]]
    assert "fallback_stopped" in details
    assert details["path_used"] is None
    assert steps["load_model"] == "failed: out of memory"


def test_fallback_runs_while_the_session_has_time(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def failing_worker(path_name: str, deadline: float) -> dict[str, Any]:
        calls.append(path_name)
        return {"stages": {"load_model": "failed: out of memory"}, "metrics": {}}

    monkeypatch.setattr(sft, "run_worker", failing_worker)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    details: dict[str, Any] = {"attempts": {}}

    sft.run_paths({}, details, deadline=time.time() + 10 * 3600)

    assert calls == list(sft.PATHS)
    assert "fallback_stopped" not in details


def test_worker_receives_the_session_deadline_in_its_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}

    class Finished:
        returncode = 0

    def fake_run(cmd: list[str], **kwargs: Any) -> Finished:
        seen.update(kwargs)
        return Finished()

    deadline = time.time() + 20000
    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft.subprocess, "run", fake_run)

    sft.run_worker("full_fsdp", deadline)

    assert seen["env"]["SFT_DEADLINE"] == str(deadline)
    assert seen["env"]["PJRT_DEVICE"] == "TPU"
    assert seen["timeout"] == pytest.approx(20000 - sft.POST_WORKER_S, abs=5)


def test_peak_hbm_is_unavailable_in_spmd_mode() -> None:
    class NoMemoryInfo:
        def get_memory_info(self, device: Any) -> dict[str, int]:
            raise AssertionError("memory info must not be read in SPMD mode")

    metrics: dict[str, Any] = {}

    sft.peak_hbm({"spmd": True, "xm": NoMemoryInfo(), "device": None}, metrics)

    assert metrics["hbm_device0"] == "unavailable in SPMD mode"


def test_throughput_skips_warmup_steps() -> None:
    median, tokens_per_s = sft.throughput([60.0, 5.0, 1.0, 1.0], [100, 100, 100, 100])

    assert median == 1.0
    assert tokens_per_s == 100.0


def fake_render(
    messages: list[dict[str, Any]], tools: list[dict[str, Any]], generation: bool, thinking: bool
) -> str:
    if any(message.get("content") == "BOOM" for message in messages):
        raise ValueError("bad template")
    silent = any(tool.get("silent") for tool in tools)
    kept = [message for message in messages if not (silent and message["role"] == "assistant")]
    text = "".join(f"{message['role']}:{message.get('content', '')}|" for message in kept)
    tag = "<gen>" if any(tool.get("gen_tag") for tool in tools) else "assistant:"
    return text + (tag if generation else "")


def fake_encode(text: str) -> list[int]:
    return [ord(char) for char in text]


def row_with(user: str, tools: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "messages": [
            {"role": "system", "content": "s"},
            {"role": "user", "content": user},
            {"role": "assistant", "content": "a"},
        ],
        "tools": tools or [],
    }


def test_examples_from_rows_keeps_and_masks_prompt() -> None:
    examples, counts = sft.examples_from_rows([row_with("u")], fake_render, fake_encode)

    assert counts == Counter({"kept": 1})
    example = examples[0]
    prompt_length = len("system:s|user:u|assistant:")
    assert example["input_ids"] == fake_encode("system:s|user:u|assistant:a|")
    assert example["labels"][:prompt_length] == [-100] * prompt_length
    assert example["labels"][prompt_length:] == [ord("a"), ord("|")]


def test_examples_from_rows_counts_template_error() -> None:
    examples, counts = sft.examples_from_rows([row_with("BOOM")], fake_render, fake_encode)

    assert examples == []
    assert counts == Counter({"template_error": 1})


def test_examples_from_rows_counts_too_long(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sft, "MAX_LEN", 20)

    examples, counts = sft.examples_from_rows([row_with("x" * 40)], fake_render, fake_encode)

    assert examples == []
    assert counts == Counter({"too_long": 1})


def test_examples_from_rows_counts_no_labels() -> None:
    row = row_with("u", tools=[{"silent": True}])

    examples, counts = sft.examples_from_rows([row], fake_render, fake_encode)

    assert examples == []
    assert counts == Counter({"no_labels": 1})


def test_examples_from_rows_keeps_and_counts_prefix_mismatch() -> None:
    row = row_with("u", tools=[{"gen_tag": True}])

    examples, counts = sft.examples_from_rows([row], fake_render, fake_encode)

    assert len(examples) == 1
    assert counts == Counter({"kept": 1, "prefix_mismatch": 1})


def test_verify_prompts_returns_expected_tools_and_respects_limit() -> None:
    def call_row(name: str) -> dict[str, Any]:
        return {
            "messages": [
                {"role": "system", "content": "s"},
                {"role": "user", "content": "u"},
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name}}]},
            ],
            "tools": [],
        }

    rows = [call_row("bills"), call_row("account_balances"), call_row("spending")]

    prompts = sft.verify_prompts(rows, fake_render, limit=2)

    assert [item["expected_tool"] for item in prompts] == ["bills", "account_balances"]
    assert prompts[0]["prompt"] == "system:s|user:u|assistant:"


def test_parse_tool_name_reads_both_qwen_formats() -> None:
    xml = "<tool_call>\n<function=monthly_summary>\n<parameter=month>x</parameter>\n</function>\n</tool_call>"
    as_json = '<tool_call>\n{"name": "bills", "arguments": {}}\n</tool_call>'

    assert sft.parse_tool_name(xml) == "monthly_summary"
    assert sft.parse_tool_name(as_json) == "bills"
    assert sft.parse_tool_name("plain answer") is None


def test_stage_records_failure_and_summary_keeps_going() -> None:
    steps: dict[str, str] = {}

    def boom() -> None:
        raise sft.StepError("pip exploded")

    assert sft.stage(steps, "install", boom) is None
    assert sft.stage(steps, "env_report", lambda: {"ok": True}) == {"ok": True}
    summary = sft.assemble_summary(steps, {"path_used": None})

    assert steps["install"] == "failed: pip exploded"
    assert summary["failed_stages"] == ["install"]
    assert summary["overall"] == "failed" and summary["path_used"] is None
    assert sft.assemble_summary({"a": "ok"}, {})["overall"] == "ok"


def test_env_overrides_move_output_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SFT_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("SFT_INPUT_ROOT", str(tmp_path / "input"))
    monkeypatch.setenv("SFT_DRY_RUN", "1")

    overridden = load_kernel("sft_kernel_overridden")

    assert overridden.OUT == tmp_path / "work" / "sft"
    assert overridden.CKPT == tmp_path / "work" / "sft" / "model"
    assert overridden.GGUF == tmp_path / "work" / "sft" / "finsight-sft-q8_0.gguf"
    assert overridden.INPUT_ROOT == tmp_path / "input"
    assert overridden.DRY_RUN is True
    assert overridden.PATHS == ("cpu_tiny",)
    assert overridden.uses_lora("cpu_tiny") is True


def test_kernel_metadata_is_private_tpu_only_and_names_the_dataset() -> None:
    text = (KERNEL_DIR / "kernel-metadata.json").read_text(encoding="utf-8")
    meta = json.loads(text)

    assert meta["id"] == "pavanmasani/finsight-sft"
    assert meta["is_private"] is True
    assert meta["enable_tpu"] is True and meta["enable_gpu"] is False
    assert meta["enable_internet"] is True
    assert meta["code_file"] == "sft.py" and meta["kernel_type"] == "script"
    assert meta["dataset_sources"] == ["pavanmasani/finsight-sft-v1"]
    assert meta["competition_sources"] == [] and meta["kernel_sources"] == []
    assert "sealed" not in text.lower()


def test_full_dry_run_selects_the_non_lora_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SFT_DRY_RUN", "full")

    overridden = load_kernel("sft_kernel_full_dry")

    assert overridden.PATHS == ("cpu_tiny_full",)
    assert overridden.uses_lora("cpu_tiny_full") is False


def test_master_weights_keep_updates_that_bf16_would_round_away() -> None:
    torch = pytest.importorskip("torch")
    param = torch.nn.Parameter(torch.full((8, 8), 0.02, dtype=torch.bfloat16))
    plain = torch.nn.Parameter(param.detach().clone())
    optimizer = sft.MasterAdamW([param], lr=1e-5)
    naive = torch.optim.AdamW([plain], lr=1e-5, weight_decay=0.0)
    start = param.detach().clone()

    for _ in range(50):
        param.grad = torch.ones_like(param)
        plain.grad = torch.ones_like(plain)
        optimizer.step(1e-5)
        naive.step()

    moved = float((start.float() - param.detach().float()).mean())
    assert torch.equal(plain.detach(), start)
    assert moved == pytest.approx(5e-4, rel=0.15)
    assert param.dtype == torch.bfloat16 and param.grad is None


def test_fp32_parameter_is_its_own_master_and_every_state_tensor_is_sharded_once() -> None:
    torch = pytest.importorskip("torch")
    adapter = torch.nn.Parameter(torch.ones(4, 4))
    weight = torch.nn.Parameter(torch.ones(4, 4, dtype=torch.bfloat16))
    unused = torch.nn.Parameter(torch.ones(4, 4, dtype=torch.bfloat16))
    marked: list[int] = []
    optimizer = sft.MasterAdamW([adapter, weight, unused], lr=0.1, shard=lambda t: marked.append(t.ndim))

    for _ in range(2):
        adapter.grad, weight.grad = torch.ones_like(adapter), torch.ones_like(weight)
        optimizer.step(0.0)

    assert optimizer.masters[0] is adapter
    assert marked.count(2) == 2 + 4
    assert torch.equal(weight.detach(), torch.ones(4, 4, dtype=torch.bfloat16))
    assert torch.equal(unused.detach(), torch.ones(4, 4, dtype=torch.bfloat16))


@pytest.mark.parametrize(
    ("total", "parsed", "dry_run", "failed"),
    [(0, 0, False, True), (0, 0, True, True), (5, 0, False, True), (5, 0, True, False), (5, 1, False, False)],
)
def test_verify_needs_a_tool_call_except_in_a_dry_run(
    total: int, parsed: int, dry_run: bool, failed: bool
) -> None:
    assert sft.verify_failed({"total": total, "parsed": parsed}, dry_run) is failed


def test_llama_clone_stays_out_of_the_kernel_output() -> None:
    assert sft.WORK not in sft.LLAMA.parents


def test_dry_run_crop_keeps_the_labelled_tail_and_covers_two_buckets() -> None:
    example = {"input_ids": list(range(3000)), "labels": [sft.IGNORE_INDEX] * 2990 + list(range(10))}

    cropped = sft.crop_for_dry_run([example, example])

    assert [len(item["input_ids"]) for item in cropped] == list(sft.DRY_RUN_CROPS)
    assert all(item["labels"][-10:] == list(range(10)) for item in cropped)
    assert {sft.bucket_for(len(item["labels"])) for item in cropped} == {1024, 2048}
    assert len(example["input_ids"]) == 3000


def test_kept_share_counts_examples_in_active_buckets() -> None:
    lengths = [100, 1500, 5000]

    assert sft.kept_share(lengths, [1024]) == pytest.approx(1 / 3)
    assert sft.kept_share(lengths, [1024, 2048]) == pytest.approx(2 / 3)
    assert sft.kept_share([], [1024]) == 0.0


def test_probe_coverage_gate_fails_below_the_kept_share() -> None:
    lengths = [100, 100, 100, 5000]
    metrics: dict[str, Any] = {"dropped_buckets": [8192]}

    sft.check_probe_coverage(lengths, [1024], metrics)
    assert metrics["kept_share"] == 0.75
    with pytest.raises(sft.StepError, match="keep"):
        sft.check_probe_coverage([100, 5000, 5000, 5000], [1024], {})
    with pytest.raises(sft.StepError, match="keep"):
        sft.check_probe_coverage(lengths, [], {})


def test_quality_problem_requires_lower_validation_loss() -> None:
    assert sft.quality_problem({"val_loss_before": 2.0, "val_loss_after": 1.5}) is None
    worse = sft.quality_problem({"val_loss_before": 1.5, "val_loss_after": 2.0})
    assert worse is not None and "1.5" in worse and "2.0" in worse
    missing = sft.quality_problem({"val_loss_before": 1.5})
    assert missing is not None and "missing" in missing


def test_quality_problem_in_a_dry_run_only_needs_both_values() -> None:
    assert sft.quality_problem({"val_loss_before": 1.0, "val_loss_after": 3.0}, dry_run=True) is None
    assert sft.quality_problem({"val_loss_before": 1.0}, dry_run=True) is not None


def test_write_json_atomic_replaces_the_file_and_leaves_no_temp(tmp_path: Path) -> None:
    target = tmp_path / "summary.json"
    target.write_text("old", encoding="utf-8")

    sft.write_json_atomic(target, {"overall": "ok"})

    assert json.loads(target.read_text(encoding="utf-8")) == {"overall": "ok"}
    assert not (tmp_path / "summary.json.tmp").exists()


def test_run_worker_survives_a_corrupt_result_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Finished:
        returncode = 0

    def fake_run(cmd: list[str], **kwargs: Any) -> Finished:
        (tmp_path / "worker_full_fsdp.json").write_text("{not json", encoding="utf-8")
        return Finished()

    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft.subprocess, "run", fake_run)

    result = sft.run_worker("full_fsdp", time.time() + 20000)

    assert result["stages"] == {}
    assert "unreadable" in result["worker_problem"]


def test_check_template_errors_gates_prefix_mismatches() -> None:
    with pytest.raises(sft.StepError, match="prefix"):
        sft.check_template_errors(Counter({"kept": 10, "prefix_mismatch": 1}))
    sft.check_template_errors(Counter({"kept": 200, "prefix_mismatch": 1}))


def fake_worker_stages(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, train_fails_after: int) -> list[str]:
    """Replaces every worker stage; train advances opt_step to train_fails_after, then raises."""
    saved: list[str] = []

    def fake_train(state: dict[str, Any], metrics: dict[str, Any]) -> None:
        state["progress"] = {"opt_step": train_fails_after}
        raise sft.StepError("non-finite losses")

    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "load_model", lambda path, state: None)
    monkeypatch.setattr(sft, "probe", lambda state, metrics, checkpoint: None)
    monkeypatch.setattr(sft, "evaluate", lambda state, metrics, key: metrics.update({key: 1.0}))
    monkeypatch.setattr(sft, "train", fake_train)
    monkeypatch.setattr(sft, "peak_hbm", lambda state, metrics: None)
    monkeypatch.setattr(sft, "save", lambda state, metrics: saved.append("saved"))
    return saved


def test_worker_saves_trained_weights_after_a_late_train_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    saved = fake_worker_stages(monkeypatch, tmp_path, train_fails_after=3)

    code = sft.worker_main("full_fsdp")

    result = json.loads((tmp_path / "worker_full_fsdp.json").read_text(encoding="utf-8"))
    assert code == 1
    assert saved == ["saved"]
    assert result["stages"]["train"].startswith("failed")
    assert result["stages"]["save"] == "ok"
    assert result["metrics"]["saved_after_train_failure"] is True


def test_worker_does_not_save_when_training_never_stepped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    saved = fake_worker_stages(monkeypatch, tmp_path, train_fails_after=0)

    code = sft.worker_main("full_fsdp")

    assert code == 1
    assert saved == []


def test_main_writes_summary_when_a_stage_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(steps: dict[str, str], details: dict[str, Any], deadline: float) -> None:
        raise RuntimeError("worker supervisor crashed")

    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "env_report", lambda details: {})
    monkeypatch.setattr(sft, "install", lambda details: {})
    monkeypatch.setattr(sft, "build_sft", lambda details: {})
    monkeypatch.setattr(sft, "run_paths", boom)

    code = sft.main()

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert code == 1
    assert summary["failed_stages"] == ["run_paths"]
    assert "worker supervisor crashed" in summary["steps"]["run_paths"]


def test_causal_lm_loss_matches_full_logits_and_gives_gradients(monkeypatch: pytest.MonkeyPatch) -> None:
    torch = pytest.importorskip("torch")
    from types import SimpleNamespace

    monkeypatch.setattr(sft, "LOSS_CHUNK", 16)
    torch.manual_seed(0)
    vocab, dim = 11, 8
    embed = torch.nn.Embedding(vocab, dim)
    head = torch.nn.Linear(dim, vocab, bias=False)

    class Backbone(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.embed = embed

        def forward(self, input_ids: Any, attention_mask: Any) -> Any:
            return SimpleNamespace(last_hidden_state=self.embed(input_ids))

    class Causal(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.model = Backbone()
            self.lm_head = head

        def get_output_embeddings(self) -> Any:
            return self.lm_head

    input_ids = torch.randint(0, vocab, (2, 50))
    labels = input_ids.clone()
    labels[:, :7] = -100
    labels[0, 30:40] = -100
    batch = {"input_ids": input_ids, "attention_mask": torch.ones_like(input_ids), "labels": labels}
    state = {"model": Causal(), "checkpoint_fn": lambda fn, *args: fn(*args)}

    loss = sft.causal_lm_loss(state, batch)

    logits = head(embed(input_ids))
    expected = torch.nn.functional.cross_entropy(
        logits[:, :-1].reshape(-1, vocab), labels[:, 1:].reshape(-1), ignore_index=-100
    )
    assert loss.item() == pytest.approx(expected.item(), abs=1e-5)
    loss.backward()
    assert embed.weight.grad is not None and head.weight.grad is not None


def test_drop_grads_leaves_weights_unchanged() -> None:
    torch = pytest.importorskip("torch")
    weight = torch.nn.Parameter(torch.ones(3, dtype=torch.bfloat16))
    optimizer = sft.MasterAdamW([weight], lr=0.1)
    (weight * 2).sum().backward()
    before = weight.detach().clone()

    optimizer.drop_grads()

    assert torch.equal(weight.detach(), before)
    assert weight.grad is None
    assert optimizer.masters[0].grad is None


def test_non_finite_train_step_skips_the_update(monkeypatch: pytest.MonkeyPatch) -> None:
    torch = pytest.importorskip("torch")
    weight = torch.nn.Parameter(torch.ones(3))
    optimizer = sft.MasterAdamW([weight], lr=0.1)
    monkeypatch.setattr(sft, "causal_lm_loss", lambda state, batch: (weight * float("nan")).sum())
    before = weight.detach().clone()

    value = sft.train_step({"xm": sft.CpuXla()}, optimizer, {}, 0.1, "step 1")

    assert not math.isfinite(value)
    assert torch.equal(weight.detach(), before)
    assert weight.grad is None


def test_non_finite_gradient_behind_a_finite_loss_skips_the_update(monkeypatch: pytest.MonkeyPatch) -> None:
    torch = pytest.importorskip("torch")
    weight = torch.nn.Parameter(torch.zeros(3))
    optimizer = sft.MasterAdamW([weight], lr=0.1)
    monkeypatch.setattr(sft, "causal_lm_loss", lambda state, batch: torch.sqrt(weight).sum())

    value = sft.train_step({"xm": sft.CpuXla()}, optimizer, {}, 0.1, "step 1")

    assert not math.isfinite(value)
    assert torch.equal(weight.detach(), torch.zeros(3))
    assert weight.grad is None


def test_rows_with_the_same_question_but_other_data_stay_on_one_side() -> None:
    def row(question: str, answer: str) -> dict:
        return {"messages": [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]}

    rows = [row(f"Question {number}?", str(copy)) for number in range(10) for copy in range(3)]

    train, val = sft.split_train_val(rows, 0.3, 7)

    def questions(side: list[dict]) -> set[str]:
        return {item["messages"][0]["content"] for item in side}

    assert not questions(train) & questions(val)
    assert len(val) == 9
    assert sft.group_key(row("  How  MUCH?", "a")) == sft.group_key(row("how much?", "b"))


def load_with_env(monkeypatch: pytest.MonkeyPatch, **env: str) -> Any:
    monkeypatch.delenv("SFT_DRY_RUN", raising=False)
    monkeypatch.delenv("SFT_ACCEL", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return load_kernel("sft_kernel_accel")


def test_detect_accel_reads_the_env_and_rejects_other_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SFT_ACCEL", "gpu")
    assert sft.detect_accel() == "gpu"
    monkeypatch.setenv("SFT_ACCEL", "tpu")
    assert sft.detect_accel() == "tpu"
    monkeypatch.setenv("SFT_ACCEL", "cuda")
    with pytest.raises(ValueError, match="cuda"):
        sft.detect_accel()


def test_detect_accel_without_env_looks_for_the_gpu_device(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_ACCEL", raising=False)
    monkeypatch.setattr(sft.Path, "exists", lambda self: self.as_posix() == "/dev/nvidia0")
    assert sft.detect_accel() == "gpu"
    monkeypatch.setattr(sft.Path, "exists", lambda self: False)
    assert sft.detect_accel() == "tpu"


def test_paths_follow_the_accelerator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_DRY_RUN", raising=False)
    gpu = load_with_env(monkeypatch, SFT_ACCEL="gpu")
    single = load_with_env(monkeypatch, SFT_ACCEL="gpu", SFT_GPUS="1")
    tpu = load_with_env(monkeypatch, SFT_ACCEL="tpu")

    assert gpu.PATHS == ("lora_cuda2",)  # SFT_GPUS defaults to 2 (contract change: was ("lora_cuda",))
    assert single.PATHS == ("lora_cuda",)
    assert tpu.PATHS == ("full_fsdp", "lora_fsdp", "lora_single_chip")


def test_every_per_path_table_knows_the_cuda_path() -> None:
    assert sft.LEARNING_RATE["lora_cuda"] == sft.LEARNING_RATE["lora_single_chip"]
    assert sft.uses_lora("lora_cuda")
    assert sft.is_cuda("lora_cuda") and not sft.is_cuda("lora_single_chip")


def test_worker_env_drops_pjrt_and_pins_one_gpu_only_on_the_cuda_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PJRT_DEVICE", "TPU")
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)

    cuda_env = sft.worker_env(123.0, "lora_cuda")
    tpu_env = sft.worker_env(123.0, "full_fsdp")

    assert "PJRT_DEVICE" not in cuda_env and cuda_env["CUDA_VISIBLE_DEVICES"] == "0"
    assert tpu_env["PJRT_DEVICE"] == "TPU" and "CUDA_VISIBLE_DEVICES" not in tpu_env
    assert cuda_env["SFT_DEADLINE"] == tpu_env["SFT_DEADLINE"] == "123.0"


class FakeScaler:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.updates: list[Any] = []

    def get_scale(self) -> float:
        return 4096.0

    def scale(self, loss: Any) -> Any:
        self.calls.append("scale")
        return loss

    def unscale_(self, optimizer: Any) -> None:
        self.calls.append("unscale_")

    def update(self, new_scale: Any = None) -> None:
        self.calls.append("update")
        self.updates.append(new_scale)

    def step(self, optimizer: Any) -> None:
        raise AssertionError("scaler.step must never be called")


class FakeLoss:
    def __init__(self, value: float, calls: list[str]) -> None:
        self.value, self.calls = value, calls

    def backward(self) -> None:
        self.calls.append("backward")

    def item(self) -> float:
        return self.value


class FakeNorm:
    def __init__(self, value: float) -> None:
        self.value = value

    def item(self) -> float:
        return self.value


class FakeOptimizer:
    def __init__(self, calls: list[str], norm: float) -> None:
        self.calls, self.norm = calls, norm
        self.optimizer = object()
        self.params: list[Any] = []
        self.masters: list[Any] = []

    def grad_norm(self) -> FakeNorm:
        self.calls.append("grad_norm")
        return FakeNorm(self.norm)

    def step(self, lr: float) -> None:
        self.calls.append("step")

    def drop_grads(self) -> None:
        self.calls.append("drop_grads")


class FakeXm:
    @staticmethod
    def mark_step() -> None:
        return None


def run_scaled_step(monkeypatch: pytest.MonkeyPatch, loss: float, norm: float) -> tuple[float, list[str]]:
    calls: list[str] = []
    monkeypatch.setattr(sft, "forward_loss", lambda state, batch: FakeLoss(loss, calls))
    state = {"xm": FakeXm(), "scaler": FakeScaler(calls)}
    value = sft.train_step(state, FakeOptimizer(calls, norm), {}, 0.1, "step 1")
    return value, calls


def test_scaler_path_unscales_before_the_norm_and_never_calls_step(monkeypatch: pytest.MonkeyPatch) -> None:
    value, calls = run_scaled_step(monkeypatch, loss=2.0, norm=0.5)

    assert value == 2.0
    assert calls == ["scale", "backward", "unscale_", "grad_norm", "step", "update"]


def test_scaler_path_skips_a_non_finite_gradient_and_shrinks_the_scale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value, calls = run_scaled_step(monkeypatch, loss=2.0, norm=math.inf)

    assert math.isnan(value)
    assert calls[-3:] == ["grad_norm", "drop_grads", "update"]
    assert "step" not in calls


def test_probe_round_retries_a_skipped_fp16_step_only_on_the_cuda_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = iter([math.nan, math.nan, 2.0])
    monkeypatch.setattr(sft, "train_step", lambda *args: next(outcomes))

    value, seconds, skipped = sft.probe_round({"path": "lora_cuda"}, None, {}, "probe")

    assert value == 2.0 and skipped == 2 and seconds >= 0.0


def test_probe_round_fails_at_once_on_the_tpu_path(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[float] = []

    def skipped(*args: Any) -> float:
        calls.append(math.nan)
        return math.nan

    monkeypatch.setattr(sft, "train_step", skipped)

    with pytest.raises(sft.StepError, match="not finite"):
        sft.probe_round({"path": "full_fsdp"}, None, {}, "probe")
    assert len(calls) == 1


def test_tpu_train_step_is_unchanged_without_a_scaler(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sft, "forward_loss", lambda state, batch: FakeLoss(2.0, calls))

    value = sft.train_step({"xm": FakeXm()}, FakeOptimizer(calls, 0.5), {}, 0.1, "step 1")

    assert value == 2.0
    assert calls == ["backward", "grad_norm", "step"]


def test_projected_epoch_hours_sums_steady_bucket_seconds() -> None:
    histogram = {1024: 100, 2048: 50, None: 7}
    steady = {1024: 2.0, 2048: 4.0}

    assert sft.projected_epoch_hours(histogram, steady, batch_size=2) == pytest.approx(
        (100 * 2.0 + 50 * 4.0) / 2 / 3600
    )


def test_cuda_kernel_metadata_matches_the_sft_kernel_but_targets_gpu() -> None:
    base = json.loads((KERNEL_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))
    t4 = json.loads((KERNEL_DIR.parent / "sft_t4" / "kernel-metadata.json").read_text(encoding="utf-8"))

    assert t4["id"] == "pavanmasani/finsight-sft-t4" and t4["title"] == "finsight-sft-t4"
    assert t4["enable_gpu"] is True and t4["enable_tpu"] is False
    assert t4["code_file"] == "sft.py"
    assert t4["dataset_sources"] == base["dataset_sources"]
    assert t4["is_private"] is True and "sealed" not in json.dumps(t4).lower()


def test_cuda_worker_env_sets_expandable_segments_only_on_the_cuda_path() -> None:
    assert sft.worker_env(1.0, "lora_cuda")["PYTORCH_CUDA_ALLOC_CONF"] == "expandable_segments:True"
    assert "PYTORCH_CUDA_ALLOC_CONF" not in sft.worker_env(1.0, "full_fsdp")


def test_non_finite_loss_keeps_the_loss_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    scaler = FakeScaler(calls)
    monkeypatch.setattr(sft, "forward_loss", lambda state, batch: FakeLoss(math.nan, calls))
    state = {"xm": FakeXm(), "scaler": scaler}

    sft.train_step(state, FakeOptimizer(calls, 0.5), {}, 0.1, "step 1")

    assert calls == ["scale", "backward", "unscale_", "grad_norm", "drop_grads", "update"]
    assert scaler.updates == [4096.0]
    assert state["scaler_scale"] == 4096.0


def test_finite_loss_with_bad_gradient_shrinks_the_scale_through_update(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    scaler = FakeScaler(calls)
    monkeypatch.setattr(sft, "forward_loss", lambda state, batch: FakeLoss(2.0, calls))

    sft.train_step({"xm": FakeXm(), "scaler": scaler}, FakeOptimizer(calls, math.inf), {}, 0.1, "step 1")

    assert scaler.updates == [None]


def test_training_metrics_report_the_loss_scale_on_the_cuda_path_only() -> None:
    record = {"curve": [], "times": [1.0, 1.0, 1.0], "tokens": [10, 10, 10], "stopped": False}
    base = {"progress": {"opt_step": 3}, "batch_size": 1, "path": "lora_cuda", "chips": 1}
    base["checkpointed_layers"] = 2

    cuda = sft.training_metrics({**base, "scaler": object(), "scaler_scale": 512.0}, record, 3, 3)
    tpu = sft.training_metrics({**base, "path": "full_fsdp"}, record, 3, 3)

    assert cuda["loss_scale"] == 512.0
    assert "loss_scale" not in tpu


class FakeProbeOptimizer:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def drop_grads(self) -> None:
        self.calls.append("drop_grads")


def probe_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, calls: list[str]
) -> dict[str, Any]:
    rows = tmp_path / "train.jsonl"
    rows.write_text(json.dumps({"input_ids": [1] * 100, "labels": [1] * 100}) + "\n", encoding="utf-8")
    monkeypatch.setattr(sft, "TRAIN_FILE", rows)
    monkeypatch.setattr(sft, "make_optimizer", lambda state, lr: FakeProbeOptimizer(calls))

    class Model:
        def train(self) -> None:
            return None

    return {"path": path, "deadline": time.time() + 20000, "batch_size": 1, "model": Model()}


def test_probe_error_drops_grads_and_fails_the_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    metrics: dict[str, Any] = {}

    def failing(*args: Any) -> None:
        raise RuntimeError("out of memory")

    monkeypatch.setattr(sft, "probe_bucket", failing)

    with pytest.raises(sft.StepError, match="keep"):
        sft.probe(probe_state(tmp_path, monkeypatch, "full_fsdp", calls), metrics, lambda: None)

    assert calls == ["drop_grads"]
    assert metrics["probe_error"]["bucket"] == 1024


def test_probe_error_on_the_cuda_path_also_empties_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    calls: list[str] = []
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: calls.append("empty_cache"))

    def failing(*args: Any) -> None:
        raise RuntimeError("out of memory")

    monkeypatch.setattr(sft, "probe_bucket", failing)

    with pytest.raises(sft.StepError):
        sft.probe(probe_state(tmp_path, monkeypatch, "lora_cuda", calls), {}, lambda: None)

    assert calls == ["drop_grads", "empty_cache"]


def test_probe_records_skipped_attempts_on_the_cuda_path_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: None)
    monkeypatch.setattr(sft, "probe_bucket", lambda *args: ([1.0, 0.5, 0.5], 3))

    cuda_metrics: dict[str, Any] = {}
    sft.probe(probe_state(tmp_path, monkeypatch, "lora_cuda", []), cuda_metrics, lambda: None)
    tpu_metrics: dict[str, Any] = {}
    sft.probe(probe_state(tmp_path, monkeypatch, "full_fsdp", []), tpu_metrics, lambda: None)

    assert cuda_metrics["probe"]["1024"]["skipped_attempts"] == 3
    assert "skipped_attempts" not in tpu_metrics["probe"]["1024"]


def pipeline_details_run(
    monkeypatch: pytest.MonkeyPatch,
    worker_stages: dict[str, str],
    worker_metrics: dict[str, Any],
    histogram: dict[Any, int],
) -> tuple[dict[str, str], dict[str, Any]]:
    monkeypatch.setattr(sft, "PROBE_ONLY", True)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft, "env_report", lambda details: {})
    monkeypatch.setattr(sft, "install", lambda details: {})

    def build(details: dict[str, Any]) -> dict[str, Any]:
        details["sft"] = {"bucket_histogram": histogram}
        return details["sft"]

    monkeypatch.setattr(sft, "build_sft", build)
    monkeypatch.setattr(
        sft,
        "run_worker",
        lambda path_name, deadline: {"stages": dict(worker_stages), "metrics": copy.deepcopy(worker_metrics)},
    )
    steps: dict[str, str] = {}
    details: dict[str, Any] = {"attempts": {}, "dry_run": False}
    sft.run_pipeline(steps, details, time.time() + 10 * 3600)
    return steps, details


def probe_timings(steady: dict[str, float]) -> dict[str, Any]:
    return {
        "batch_size": 2,
        "probe": {
            str(bucket): {"rounds_s": [2.0, s, s], "compile_s": 1.0, "steady_s": s}
            for bucket, s in steady.items()
        },
        "hbm_device0": {"peak_bytes_used": 5},
        "kept_share": 1.0,
    }


def test_probe_only_success_reports_the_projection_and_keeps_report(monkeypatch: pytest.MonkeyPatch) -> None:
    steps, details = pipeline_details_run(
        monkeypatch,
        {"load_model": "ok", "probe": "ok", "report": "ok"},
        probe_timings({1024: 1.0, 2048: 2.0}),
        {1024: 100, 2048: 50},
    )

    summary = sft.assemble_summary(steps, details)

    assert summary["overall"] == "ok" and summary["failed_stages"] == []
    assert steps["report"] == "ok" and steps["probe_summary"] == "ok"
    assert not {"eval_before", "train", "eval_after", "save"} & set(steps)
    assert details["probe_only"] is True
    assert details["projected_epoch_h"] == pytest.approx(0.028)
    assert "projected_epoch_h_covered_only" not in details
    assert details["covered_buckets"] == [1024, 2048]
    assert details["uncovered_buckets"] == [] and details["uncovered_examples"] == 0
    assert details["peak_gpu_memory"] == {"peak_bytes_used": 5}


def test_probe_only_gate_failure_keeps_the_timings_and_nulls_the_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timings = probe_timings({1024: 1.0})
    timings["kept_share"] = 0.25
    steps, details = pipeline_details_run(
        monkeypatch,
        {"load_model": "ok", "probe": "failed: probe gate", "report": "ok"},
        timings,
        {1024: 100, 2048: 300},
    )

    summary = sft.assemble_summary(steps, details)

    assert summary["overall"] == "failed" and summary["failed_stages"] == ["probe"]
    assert steps["probe_summary"] == "ok" and steps["report"] == "ok"
    assert details["path_used"] is None
    assert details["covered_buckets"] == [1024]
    assert details["uncovered_buckets"] == [2048] and details["uncovered_examples"] == 300
    assert details["kept_share"] == 0.25
    assert details["projected_epoch_h"] is None
    assert details["projected_epoch_h_covered_only"] == pytest.approx(0.014)


def test_probe_summary_refuses_when_there_is_no_timing() -> None:
    details: dict[str, Any] = {"attempts": {}, "path_used": None, "sft": {"bucket_histogram": {}}}
    with pytest.raises(sft.StepError):
        sft.probe_summary(details)

    details["attempts"] = {"full_fsdp": {"metrics": {"batch_size": 2}}}
    with pytest.raises(sft.StepError):
        sft.probe_summary(details)


def test_worker_records_the_batch_size_and_memory_when_the_probe_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "PROBE_ONLY", True)

    def load(path_name: str, state: dict[str, Any]) -> None:
        state["batch_size"] = 2

    def failing_probe(state: dict[str, Any], metrics: dict[str, Any], checkpoint: Any) -> None:
        raise sft.StepError("probe gate")

    monkeypatch.setattr(sft, "load_model", load)
    monkeypatch.setattr(sft, "probe", failing_probe)
    monkeypatch.setattr(sft, "peak_hbm", lambda state, metrics: metrics.update(hbm_device0={"peak": 1}))

    code = sft.worker_main("lora_cuda")

    result = json.loads((tmp_path / "worker_lora_cuda.json").read_text(encoding="utf-8"))
    assert code == 1
    assert result["metrics"]["batch_size"] == 2
    assert result["metrics"]["hbm_device0"] == {"peak": 1}
    assert result["stages"]["report"] == "ok" and "eval_before" not in result["stages"]


# ---- cuda2: data-parallel path, process supervision, resume (torch tests skip without torch) ----

FAKE_WORKER = """import json, os
rank = int(os.environ["SFT_RANK"])
if rank == 1 and os.environ.get("SFT_TEST_FAIL_RANK1"):
    raise SystemExit(2)
name = "worker_lora_cuda2" if rank == 0 else f"worker_lora_cuda2_rank{rank}"
out = {"path": "lora_cuda2", "stages": {"load_model": "ok"}, "metrics": {"rank": rank}}
out["metrics"]["visible"] = os.environ["CUDA_VISIBLE_DEVICES"]
with open(os.path.join(os.environ["SFT_TEST_OUT"], name + ".json"), "w", encoding="utf-8") as handle:
    json.dump(out, handle)
"""

GLOO_CHILD = """import importlib.util, json, os, sys
import torch

spec = importlib.util.spec_from_file_location("sft_gloo_child", sys.argv[1])
sft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sft)

rank = int(os.environ["SFT_RANK"])
state = {"path": "lora_cuda2", "rank": rank, "world": 2, "xm": sft.CpuXla()}
state["scaler"] = torch.amp.GradScaler("cpu")
sft.init_gloo(state)
torch.manual_seed(100 + rank)  # different initial weights on each rank
model = torch.nn.Linear(2, 1)
params = list(model.parameters())
before = [p.detach().tolist() for p in params]
sft.sync_params(state, params)
synced = [p.detach().tolist() for p in params]

sft.forward_loss = lambda s, batch: model(batch["x"]).sum()
x = torch.tensor([[rank + 1.0, 2.0]])
model(x).sum().backward()
raw = [p.grad.detach().tolist() for p in params]
sft.average_grads(state, params)
averaged = [p.grad.detach().tolist() for p in params]
for p in params:
    p.grad = None
mean = sft.mean_across(state, [float(rank)])
agreed = sft.agree(state, rank == 1)
none = sft.agree(state, False)
from0 = sft.from_rank0(state, [10.0 + rank])

optimizer = sft.MasterAdamW(params, lr=0.1)
bad = torch.tensor([[float("nan"), 2.0]]) if rank == 1 else x
nan_value = sft.train_step(state, optimizer, {"x": bad}, 0.1, "nan step")
after_nan = [p.detach().tolist() for p in params]
scale_nan = state["scaler"].get_scale()
sft.train_step(state, optimizer, {"x": x}, 0.1, "finite step")
final = [p.detach().tolist() for p in params]
out = {
    "before": before, "synced": synced, "raw": raw, "averaged": averaged, "mean": mean,
    "agreed": agreed, "none": none, "from0": from0, "nan_value": nan_value,
    "after_nan": after_nan, "scale_nan": scale_nan, "final": final,
    "scale_final": state["scaler"].get_scale(),
}
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(out, handle)
torch.distributed.destroy_process_group()
"""


def spawn_child(seconds: float, exit_code: int) -> Any:
    import subprocess
    import sys

    code = f"import sys, time; time.sleep({seconds}); sys.exit({exit_code})"
    return subprocess.Popen([sys.executable, "-c", code])


def flatten(value: Any) -> list[float]:
    if isinstance(value, list):
        return [item for element in value for item in flatten(element)]
    return [value]


def make_cuda2_state(torch: Any, seed: int, rank: int = 0) -> tuple[dict[str, Any], Any, Any]:
    torch.manual_seed(seed)
    model = torch.nn.Linear(2, 1)
    state: dict[str, Any] = {
        "path": sft.CUDA2_PATH,
        "rank": rank,
        "world": 1,
        "xm": sft.CpuXla(),
        "model": model,
        "scaler": torch.amp.GradScaler("cpu"),
        "signature": "sig",
        "total_steps": 6,
        "progress": {"opt_step": 0, "consumed": 0},
        "record": {"curve": []},
    }
    return state, model, sft.MasterAdamW(list(model.parameters()), lr=0.05)


@pytest.fixture
def fast_supervisor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sft, "POLL_S", 0.05)
    monkeypatch.setattr(sft, "PEER_GRACE_S", 0.5)
    monkeypatch.setattr(sft, "PEER_EXIT_S", 0.5)


def test_gpu_paths_and_session_hours_read_their_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SFT_GPUS", raising=False)
    assert sft.gpu_paths() == ("lora_cuda2",)
    monkeypatch.setenv("SFT_GPUS", "1")
    assert sft.gpu_paths() == ("lora_cuda",)
    monkeypatch.setenv("SFT_GPUS", "4")
    with pytest.raises(ValueError, match="SFT_GPUS"):
        sft.gpu_paths()
    monkeypatch.delenv("SFT_SESSION_H", raising=False)
    assert sft.session_budget_s() == 8 * 3600
    monkeypatch.setenv("SFT_SESSION_H", "2.5")
    assert sft.session_budget_s() == 2.5 * 3600
    for bad in ("0", "-1", "nan", "inf", "soon"):
        monkeypatch.setenv("SFT_SESSION_H", bad)
        with pytest.raises(ValueError):
            sft.session_budget_s()


def test_cuda2_is_a_cuda_lora_path_with_one_epoch_and_its_learning_rate() -> None:
    assert sft.is_cuda(sft.CUDA2_PATH) and sft.is_cuda2(sft.CUDA2_PATH)
    assert sft.is_cuda(sft.CUDA_PATH) and not sft.is_cuda2(sft.CUDA_PATH)
    assert sft.uses_lora(sft.CUDA2_PATH)
    assert sft.epochs_for(sft.CUDA2_PATH) == 1
    assert sft.epochs_for("full_fsdp") == sft.epochs_for(sft.CUDA_PATH) == sft.EPOCHS
    assert sft.LEARNING_RATE[sft.CUDA2_PATH] == 2e-4


def test_worker_stem_keeps_rank_zero_names_and_suffixes_rank_one() -> None:
    assert sft.worker_stem("lora_cuda2", 0) == "worker_lora_cuda2"
    assert sft.worker_stem("lora_cuda2", 1) == "worker_lora_cuda2_rank1"


def test_rank_env_pins_each_rank_to_its_gpu_and_shares_the_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PJRT_DEVICE", "TPU")
    for rank in (0, 1):
        env = sft.rank_env(123.0, "lora_cuda2", rank, 4321)
        assert env["SFT_RANK"] == str(rank) and env["SFT_WORLD"] == "2"
        assert env["CUDA_VISIBLE_DEVICES"] == str(rank)
        assert env["MASTER_ADDR"] == "127.0.0.1" and env["MASTER_PORT"] == "4321"
        assert env["SFT_DEADLINE"] == "123.0" and "PJRT_DEVICE" not in env


def test_next_batch_gives_each_rank_its_slice_and_one_process_keeps_all() -> None:
    torch = pytest.importorskip("torch")
    examples = [{"input_ids": [i + 1, i + 2], "labels": [i + 1, i + 2]} for i in range(4)]
    picked = {}
    for rank in (0, 1):
        state = {"device": torch.device("cpu"), "spmd": False, "rank": rank, "world": 2}
        batch, _ = sft.next_batch(state, examples, 2, [0, 1, 2, 3], 0)
        picked[rank] = batch["input_ids"][:, 0].tolist()
    assert picked == {0: [1, 3], 1: [2, 4]}
    solo, _ = sft.next_batch({"device": torch.device("cpu"), "spmd": False}, examples, 2, [0, 1, 2, 3], 0)
    assert tuple(solo["input_ids"].shape) == (4, 2)


def test_supervisor_reports_no_problem_when_both_ranks_exit_zero(fast_supervisor: None) -> None:
    procs = [spawn_child(0.1, 0), spawn_child(0.1, 0)]
    assert sft.supervise_pair(procs, timeout_s=30) == [None, None]


def test_supervisor_kills_rank_zero_after_rank_one_fails(fast_supervisor: None) -> None:
    procs = [spawn_child(60, 0), spawn_child(0.1, 3)]
    problems = sft.supervise_pair(procs, timeout_s=30)
    assert problems[0].startswith("killed: rank 1 failed")
    assert problems[1] == "worker exit 3"
    assert all(proc.poll() is not None for proc in procs)


def test_supervisor_gives_rank_one_time_to_follow_a_rank_zero_exit(fast_supervisor: None) -> None:
    procs = [spawn_child(0.1, 1), spawn_child(60, 0)]
    problems = sft.supervise_pair(procs, timeout_s=30)
    assert problems[0] == "worker exit 1"
    assert problems[1].startswith("killed: rank 0 exited")
    assert all(proc.poll() is not None for proc in procs)


def test_supervisor_waits_for_rank_zero_after_rank_one_exits_cleanly(fast_supervisor: None) -> None:
    procs = [spawn_child(0.8, 0), spawn_child(0.1, 0)]
    assert sft.supervise_pair(procs, timeout_s=30) == [None, None]


def test_supervisor_kills_both_ranks_at_the_timeout(fast_supervisor: None) -> None:
    procs = [spawn_child(60, 0), spawn_child(60, 0)]
    problems = sft.supervise_pair(procs, timeout_s=1)
    assert all(problem.startswith("killed: timed out") for problem in problems)
    assert all(proc.poll() is not None for proc in procs)


def test_cuda2_launch_returns_rank_zero_and_names_rank_one_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_supervisor: None
) -> None:
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER, encoding="utf-8")
    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft, "script_path", lambda: script)
    monkeypatch.setenv("SFT_TEST_OUT", str(tmp_path))
    monkeypatch.delenv("SFT_TEST_FAIL_RANK1", raising=False)

    result = sft.run_worker(sft.CUDA2_PATH, time.time() + 20000)

    assert result["stages"] == {"load_model": "ok"}
    assert result["metrics"] == {"rank": 0, "visible": "0"}
    assert "worker_problem" not in result
    rank_one = json.loads((tmp_path / "worker_lora_cuda2_rank1.json").read_text(encoding="utf-8"))
    assert rank_one["metrics"] == {"rank": 1, "visible": "1"}
    assert (tmp_path / "worker_lora_cuda2.log").is_file()
    assert (tmp_path / "worker_lora_cuda2_rank1.log").is_file()


def test_cuda2_launch_reports_a_failed_rank_in_worker_problem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_supervisor: None
) -> None:
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER, encoding="utf-8")
    monkeypatch.setattr(sft, "OUT", tmp_path)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft, "script_path", lambda: script)
    monkeypatch.setenv("SFT_TEST_OUT", str(tmp_path))
    monkeypatch.setenv("SFT_TEST_FAIL_RANK1", "1")

    result = sft.run_worker(sft.CUDA2_PATH, time.time() + 20000)

    assert "rank 1: worker exit 2" in result["worker_problem"]


def test_two_gloo_ranks_average_gradients_and_skip_together_on_nan(tmp_path: Path) -> None:
    import os
    import socket
    import subprocess
    import sys

    pytest.importorskip("torch")
    if sys.platform == "win32":  # gloo cannot create a device for this host name here; Kaggle runs Linux
        pytest.skip("gloo fails with 'unsupported gloo device' on Windows; this test runs on Linux")
    script = tmp_path / "gloo_child.py"
    script.write_text(GLOO_CHILD, encoding="utf-8")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    outs = [tmp_path / f"rank{rank}.json" for rank in (0, 1)]
    procs = []
    for rank in (0, 1):
        env = {**os.environ, "SFT_RANK": str(rank), "SFT_WORLD": "2"}
        env.update(MASTER_ADDR="127.0.0.1", MASTER_PORT=str(port))
        command = [sys.executable, str(script), str(KERNEL_FILE), str(outs[rank])]
        procs.append(subprocess.Popen(command, env=env))
    assert [proc.wait(timeout=120) for proc in procs] == [0, 0]
    rank0, rank1 = (json.loads(out.read_text(encoding="utf-8")) for out in outs)

    assert rank0["before"] != rank1["before"]  # different initial weights
    assert rank0["synced"] == rank1["synced"] == rank0["before"]  # every rank takes rank 0's
    expected = [(a + b) / 2 for a, b in zip(flatten(rank0["raw"]), flatten(rank1["raw"]), strict=True)]
    assert flatten(rank0["averaged"]) == pytest.approx(expected)
    assert flatten(rank1["averaged"]) == pytest.approx(expected)
    assert rank0["mean"] == rank1["mean"] == [0.5]
    assert rank0["agreed"] is True and rank1["agreed"] is True
    assert rank0["none"] is False and rank1["none"] is False
    assert rank0["from0"] == rank1["from0"] == [10.0]
    assert math.isnan(rank0["nan_value"]) and math.isnan(rank1["nan_value"])
    assert rank0["after_nan"] == rank1["after_nan"] == rank0["synced"]  # the skipped step changed nothing
    assert rank0["scale_nan"] == rank1["scale_nan"]
    assert flatten(rank0["final"]) == pytest.approx(flatten(rank1["final"]), abs=1e-7)
    assert rank0["scale_final"] == rank1["scale_final"]
    assert flatten(rank0["final"]) != flatten(rank0["after_nan"])  # the finite step did move the weights


def test_average_grads_refuses_a_parameter_without_gradient() -> None:
    torch = pytest.importorskip("torch")
    param = torch.nn.Parameter(torch.zeros(2))
    with pytest.raises(sft.StepError, match="no gradient"):
        sft.average_grads({"world": 2}, [param])


def test_resume_round_trip_matches_an_uninterrupted_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(sft, "RESUME_DIR", tmp_path / "resume")
    monkeypatch.setattr(sft, "RESUME_FILE", tmp_path / "resume" / "state.pt")
    monkeypatch.setattr(sft, "forward_loss", lambda state, batch: state["model"](batch["x"]).pow(2).mean())
    batches = [{"x": torch.tensor([[i + 1.0, -0.5 * i]])} for i in range(6)]

    def run(state: dict[str, Any], optimizer: Any, start: int, stop: int) -> None:
        for index in range(start, stop):
            value = sft.train_step(state, optimizer, batches[index], 0.05, f"step {index + 1}")
            assert math.isfinite(value)
            state["progress"]["opt_step"] += 1
            state["progress"]["consumed"] += 1

    straight, _, straight_opt = make_cuda2_state(torch, 0)
    run(straight, straight_opt, 0, 6)

    first, _, first_opt = make_cuda2_state(torch, 0)
    run(first, first_opt, 0, 3)
    sft.save_resume(first, first_opt, 3, {"val_loss_before": 1.5, "skipped_steps": 0})

    second, second_model, second_opt = make_cuda2_state(torch, 999)  # other weights: only the save can match
    second["resume_state"] = sft.load_resume(sft.RESUME_FILE)
    metrics: dict[str, Any] = {}
    assert sft.apply_resume(second, metrics) is False
    sft.restore_optimizer(second_opt, second.pop("resume_state"))
    run(second, second_opt, 3, 6)

    assert second["progress"] == {"opt_step": 6, "consumed": 6}
    assert metrics["resumed_from_step"] == 3 and metrics["val_loss_before"] == 1.5
    for left, right in zip(straight["model"].parameters(), second_model.parameters(), strict=True):
        assert torch.allclose(left, right, atol=1e-7)


def test_resume_refuses_another_signature_and_rank_one_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(sft, "RESUME_DIR", tmp_path / "resume")
    monkeypatch.setattr(sft, "RESUME_FILE", tmp_path / "resume" / "state.pt")
    state, _, optimizer = make_cuda2_state(torch, 0, rank=1)
    sft.save_resume(state, optimizer, 0, {})
    assert not sft.RESUME_FILE.exists()

    state["rank"] = 0
    sft.save_resume(state, optimizer, 0, {})
    saved = sft.load_resume(sft.RESUME_FILE)
    sft.check_resume(saved, "sig")
    with pytest.raises(sft.StepError, match="does not match this run's other"):
        sft.check_resume(saved, "other")


def test_find_resume_returns_none_one_or_raises_for_many(tmp_path: Path) -> None:
    assert sft.find_resume(tmp_path) is None
    one = tmp_path / "a" / "resume" / "state.pt"
    one.parent.mkdir(parents=True)
    one.write_bytes(b"x")
    stray = tmp_path / "b" / "other" / "state.pt"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"x")
    assert sft.find_resume(tmp_path) == one
    two = tmp_path / "c" / "resume" / "state.pt"
    two.parent.mkdir(parents=True)
    two.write_bytes(b"x")
    with pytest.raises(sft.StepError, match="more than one resume state"):
        sft.find_resume(tmp_path)


def test_training_signature_changes_with_data_schedule_and_buckets() -> None:
    base = sft.training_signature([10, 20], 2, [1024, 2048], 1, 2e-4, 5)
    assert base == sft.training_signature([10, 20], 2, [1024, 2048], 1, 2e-4, 5)
    assert base != sft.training_signature([10, 21], 2, [1024, 2048], 1, 2e-4, 5)
    assert base != sft.training_signature([10, 20], 2, [1024, 2048], 1, 2e-4, 6)
    assert base != sft.training_signature([10, 20], 2, [1024], 1, 2e-4, 5)


def test_session_gate_needs_a_tenth_of_the_epoch_or_all_that_is_left() -> None:
    sft.check_session_fits(fits=100, total=1000, opt_step=0)
    with pytest.raises(sft.StepError, match="at least 100"):
        sft.check_session_fits(fits=99, total=1000, opt_step=0)
    sft.check_session_fits(fits=5, total=1000, opt_step=995)
    sft.check_session_fits(fits=0, total=1000, opt_step=1000)


def test_a_paused_run_skips_quality_verify_and_gguf(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[str] = []
    resume_file = tmp_path / "state.pt"
    resume_file.write_bytes(b"x")
    monkeypatch.setattr(sft, "RESUME_FILE", resume_file)
    stages = {
        "load_model": "ok",
        "probe": "ok",
        "eval_before": "ok",
        "train": "ok",
        "eval_after": sft.PAUSED_STAGE,
        "report": sft.PAUSED_STAGE,
        "save": sft.PAUSED_STAGE,
    }
    monkeypatch.setattr(sft, "PROBE_ONLY", False)
    monkeypatch.setattr(sft, "DRY_RUN", False)
    monkeypatch.setattr(sft, "env_report", lambda details: {})
    monkeypatch.setattr(sft, "install", lambda details: {})
    monkeypatch.setattr(sft, "build_sft", lambda details: {})
    worker = {"stages": stages, "metrics": {"paused": True}}
    monkeypatch.setattr(sft, "run_worker", lambda path_name, deadline: worker)
    for name in ("quality_stage", "verify_stage", "gguf_stage"):
        monkeypatch.setattr(sft, name, lambda details, name=name: calls.append(name))
    steps: dict[str, str] = {}
    details: dict[str, Any] = {"attempts": {}, "dry_run": False}

    sft.run_pipeline(steps, details, time.time() + 10 * 3600)

    summary = sft.assemble_summary(steps, details)
    assert calls == []
    assert details["paused"] is True and details["resume_file"] == str(sft.RESUME_FILE)
    assert summary["overall"] == "paused" and summary["failed_stages"] == []
    assert sft.assemble_summary({"train": "failed: x", "save": sft.PAUSED_STAGE}, {})["overall"] == "failed"


def test_install_fla_builds_the_pip_and_import_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util as module_util

    commands: list[list[str]] = []

    def fake_run(cmd: list[str], env: Any = None, timeout: Any = None, cwd: Any = None) -> str:
        commands.append(cmd)
        return "torch 2.8.0 triton 3.4.0 fla 0.6.0"

    monkeypatch.setattr(sft, "run", fake_run)
    monkeypatch.setattr(module_util, "find_spec", lambda name: None if name == "einops" else object())

    assert sft.install_fla() == "torch 2.8.0 triton 3.4.0 fla 0.6.0"
    assert "--no-deps" in commands[0] and commands[0][-2:] == list(sft.FLA_SPECS)
    assert commands[1][-1] == "einops"
    assert "chunk_gated_delta_rule" in commands[2][-1]
    assert len(commands) == 3


@pytest.mark.parametrize(
    ("accel", "dry", "called"), [("gpu", False, True), ("tpu", False, False), ("gpu", True, False)]
)
def test_install_adds_fla_only_on_a_real_gpu_run(
    monkeypatch: pytest.MonkeyPatch, accel: str, dry: bool, called: bool
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sft, "ACCEL", accel)
    monkeypatch.setattr(sft, "DRY_RUN", dry)
    monkeypatch.setattr(sft, "package_versions", lambda: {"torch": "2.8.0"})
    monkeypatch.setattr(sft, "config_check", lambda: "5.0.0 qwen3_5")
    monkeypatch.setattr(sft, "ensure_extras", lambda: "present")
    monkeypatch.setattr(sft, "install_fla", lambda: calls.append("fla") or "fla ok")

    info = sft.install({})

    assert (calls == ["fla"]) is called
    assert ("fla" in info) is called


# ---- review round 1: probe gate, train failure, pause only after a saved state, gate order, deadline ----


class ProbeModel:
    def train(self) -> None:
        return None


def probe_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rows = [{"input_ids": [0] * 10}, {"input_ids": [0] * 1500}]
    train_file = tmp_path / "train.jsonl"
    train_file.write_text(sft.jsonl(rows), encoding="utf-8")
    monkeypatch.setattr(sft, "TRAIN_FILE", train_file)
    monkeypatch.setattr(sft, "make_optimizer", lambda state, lr: None)
    monkeypatch.setattr(
        sft, "probe_bucket", lambda state, optimizer, examples, bucket, indices: ([1.0] * 3, 0)
    )
    monkeypatch.setattr(sft, "next_probe_fits", lambda done, bucket, seconds_left: False)


def test_cuda2_probe_keeps_every_bucket_even_when_the_time_gate_says_stop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("torch")
    probe_file(monkeypatch, tmp_path)
    state: dict[str, Any] = {"path": sft.CUDA2_PATH, "deadline": time.time() + 36000, "batch_size": 2}
    state.update(model=ProbeModel(), rank=0, world=1)
    metrics: dict[str, Any] = {}

    sft.probe(state, metrics, lambda: None)

    assert state["active_buckets"] == [1024, 2048]
    assert sorted(metrics["probe"]) == ["1024", "2048"]


def test_non_cuda2_probe_still_stops_at_the_time_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    probe_file(monkeypatch, tmp_path)
    state: dict[str, Any] = {"path": "full_fsdp", "deadline": time.time() + 36000, "batch_size": 2}
    state.update(model=ProbeModel(), rank=0, world=1)

    with pytest.raises(sft.StepError, match="keep"):
        sft.probe(state, {}, lambda: None)


def test_cuda2_probe_error_is_recorded_and_reraised(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    pytest.importorskip("torch")
    probe_file(monkeypatch, tmp_path)
    monkeypatch.setattr(sft, "next_probe_fits", lambda done, bucket, seconds_left: True)

    def failing(
        state: Any, optimizer: Any, examples: Any, bucket: int, indices: Any
    ) -> tuple[list[float], int]:
        raise RuntimeError("out of memory")

    monkeypatch.setattr(sft, "probe_bucket", failing)
    state: dict[str, Any] = {"path": sft.CUDA2_PATH, "deadline": time.time() + 36000, "batch_size": 2}
    state.update(model=ProbeModel(), rank=0, world=1)
    metrics: dict[str, Any] = {}

    with pytest.raises(RuntimeError, match="out of memory"):
        sft.probe(state, metrics, lambda: None)
    assert metrics["probe_error"] == {"bucket": 1024, "error": "out of memory"}


def test_cuda2_train_failure_saves_nothing_and_returns_one_on_every_rank(tmp_path: Path) -> None:
    calls: list[str] = []
    saved: list[int] = []
    for rank in (0, 1):
        result: dict[str, Any] = {"stages": {"train": "failed: x"}, "metrics": {}}
        state = {"path": sft.CUDA2_PATH, "rank": rank, "progress": {"opt_step": 5}}
        code = sft.train_failed(
            sft.CUDA2_PATH,
            state,
            result,
            lambda name, action: calls.append(name),
            lambda rank=rank: saved.append(rank),
        )
        assert code == 1
        assert result["stages"]["eval_after"] == "failed: not reached"
        assert result["stages"]["save"] == "failed: not reached"
    assert calls == [] and saved == [0, 1]


def test_pausing_save_failure_on_rank_zero_fails_and_never_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(sft, "save_resume", broken)
    state: dict[str, Any] = {"rank": 0, "world": 1, "progress": {"opt_step": 2, "consumed": 2}}
    metrics: dict[str, Any] = {}
    with pytest.raises(RuntimeError, match="disk full"):
        sft.close_cuda2_session(state, None, metrics, 4, 4)
    assert "paused" not in metrics


def test_rank_one_fails_with_rank_zero_when_rank_zero_could_not_save(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sft, "save_resume", lambda *args, **kwargs: None)
    monkeypatch.setattr(sft, "from_rank0", lambda state, values: [0.0])
    state: dict[str, Any] = {"rank": 1, "world": 2, "progress": {"opt_step": 2, "consumed": 2}}
    metrics: dict[str, Any] = {}
    with pytest.raises(sft.StepError, match="could not save"):
        sft.close_cuda2_session(state, None, metrics, 4, 4)
    assert "paused" not in metrics


def test_a_saved_pause_sets_paused_and_a_finished_run_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sft, "save_resume", lambda *args, **kwargs: None)
    paused: dict[str, Any] = {}
    sft.close_cuda2_session(
        {"rank": 0, "world": 1, "progress": {"opt_step": 2, "consumed": 2}}, None, paused, 4, 4
    )
    finished: dict[str, Any] = {}
    sft.close_cuda2_session(
        {"rank": 0, "world": 1, "progress": {"opt_step": 4, "consumed": 4}}, None, finished, 4, 4
    )
    assert paused["paused"] is True and finished["paused"] is False


def test_failed_train_with_a_paused_mark_is_not_paused_and_reports_the_resume_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resume_file = tmp_path / "state.pt"
    resume_file.write_bytes(b"x")
    worker = {
        "stages": {"load_model": "ok", "probe": "ok", "train": "failed: x"},
        "metrics": {"paused": True},
    }
    monkeypatch.setattr(sft, "RESUME_FILE", resume_file)
    monkeypatch.setattr(sft, "run_worker", lambda path_name, deadline: worker)
    details: dict[str, Any] = {"attempts": {}}

    sft.run_paths({}, details, deadline=time.time() + 10 * 3600)

    assert "paused" not in details
    assert details["resume_file"] == str(resume_file)


def test_cuda2_train_is_gated_before_the_saved_state_is_applied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("torch")
    rows = [{"input_ids": [0] * 10} for _ in range(40)]
    train_file = tmp_path / "train.jsonl"
    train_file.write_text(sft.jsonl(rows), encoding="utf-8")
    monkeypatch.setattr(sft, "TRAIN_FILE", train_file)
    monkeypatch.setattr(sft, "plan_steps", lambda batch_buckets, steady, seconds_left, epochs: (1, 1.0))

    def must_not_run(state: Any, metrics: Any) -> bool:
        raise AssertionError("apply_resume ran before the session gate")

    monkeypatch.setattr(sft, "apply_resume", must_not_run)
    state: dict[str, Any] = {"path": sft.CUDA2_PATH, "deadline": time.time() + 36000, "batch_size": 2}
    state.update(active_buckets=[1024], rank=0, world=1, model=None)
    metrics: dict[str, Any] = {"probe": {"1024": {"steady_s": 1.0}}}

    with pytest.raises(sft.StepError, match="at least"):
        sft.train(state, metrics)


def test_release_probe_bucket_resets_the_scaler_unscale_state() -> None:
    calls: list[Any] = []

    class FakeScaler:
        def get_scale(self) -> float:
            return 4.0

        def update(self, new_scale: float | None = None) -> None:
            calls.append(new_scale)

    class FakeOptimizer:
        def drop_grads(self) -> None:
            calls.append("drop")

    sft.release_probe_bucket({"path": "full_fsdp", "scaler": FakeScaler()}, FakeOptimizer())
    assert calls == ["drop", 4.0]


def test_dist_timeouts_allow_slow_model_downloads() -> None:
    assert sft.DIST_TIMEOUT_S == 900
    assert sft.PEER_GRACE_S == 1200


def run_stubs(
    monkeypatch: pytest.MonkeyPatch, stop_after: int | None, nan_at: int | None = None
) -> dict[str, Any]:
    """Replaces the batch builder, the step, the clock and the saves; records what training did."""
    seen: dict[str, Any] = {"built": [], "steps": [], "saves": [], "partials": [], "clock": 0.0}

    class Clock:
        @staticmethod
        def time() -> float:
            return seen["clock"]

        @staticmethod
        def perf_counter() -> float:
            return 0.0

    def fake_next(state: Any, examples: Any, bucket: int, indices: Any, pad_id: int) -> tuple[Any, int]:
        seen["built"].append(tuple(indices))
        return {"indices": tuple(indices)}, 1

    def fake_step(state: Any, optimizer: Any, batch: Any, lr: float, where: str) -> float:
        seen["steps"].append((batch["indices"], lr))
        if stop_after is not None and len(seen["steps"]) == stop_after:
            seen["clock"] = 100.0  # past train_end: the deadline fires after this step
        return math.nan if nan_at == len(seen["steps"]) else 1.0

    def fake_save(state: Any, optimizer: Any, consumed: int, metrics: Any, finished: bool = False) -> None:
        seen["saves"].append((consumed, finished))

    monkeypatch.setattr(sft, "time", Clock)
    monkeypatch.setattr(sft, "next_batch", fake_next)
    monkeypatch.setattr(sft, "train_step", fake_step)
    monkeypatch.setattr(sft, "make_optimizer", lambda state, lr: None)
    monkeypatch.setattr(sft, "read_meta", lambda: {"pad_id": 0})
    monkeypatch.setattr(sft, "save_resume", fake_save)
    monkeypatch.setattr(sft, "save_partial", lambda state, metrics, step: seen["partials"].append(step))
    monkeypatch.setattr(sft, "PARTIAL_EVERY_S", 0)
    monkeypatch.setattr(sft, "RESUME_EVERY_S", 10**9)
    return seen


def run_state(consumed: int, opt_step: int) -> dict[str, Any]:
    return {
        "path": sft.CUDA2_PATH,
        "rank": 0,
        "world": 1,
        "batch_size": 2,
        "progress": {"opt_step": opt_step, "consumed": consumed},
    }


def fresh_record() -> dict[str, Any]:
    return {"curve": [], "times": [], "tokens": [], "stopped": False}


def test_pause_then_resume_trains_exactly_the_remaining_batches_with_their_lrs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    examples = [{"input_ids": [0] * 10, "labels": [0] * 10} for _ in range(8)]
    lengths = [10] * 8
    expected = [tuple(indices) for _, _, indices in sft.epoch_batches(lengths, 2, 1)]
    peak, total = sft.LEARNING_RATE[sft.CUDA2_PATH], len(expected)
    seen = run_stubs(monkeypatch, stop_after=2)

    first_metrics: dict[str, Any] = {}
    sft.run_training(run_state(0, 0), examples, total, 50.0, first_metrics, fresh_record())

    assert [batch for batch, _ in seen["steps"]] == expected[:2]
    assert [lr for _, lr in seen["steps"]] == [sft.lr_at(0, total, peak), sft.lr_at(1, total, peak)]
    assert first_metrics["paused"] is True and seen["saves"] == [(2, False)]

    seen_resumed = run_stubs(monkeypatch, stop_after=None)
    second_metrics: dict[str, Any] = {}
    sft.run_training(run_state(2, 2), examples, total, 50.0, second_metrics, fresh_record())

    assert seen_resumed["built"] == expected[2:]  # the first two batches were skipped without tensors
    assert [batch for batch, _ in seen_resumed["steps"]] == expected[2:]
    assert [lr for _, lr in seen_resumed["steps"]] == [sft.lr_at(2, total, peak), sft.lr_at(3, total, peak)]
    assert second_metrics["paused"] is False and seen_resumed["saves"] == [(4, True)]
    assert seen_resumed["partials"] == []  # cuda2 writes no hourly partial: the resume state replaces it


def test_a_skipped_non_finite_step_still_checks_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    examples = [{"input_ids": [0] * 10, "labels": [0] * 10} for _ in range(8)]
    seen = run_stubs(monkeypatch, stop_after=1, nan_at=1)
    record = fresh_record()
    metrics: dict[str, Any] = {}

    sft.run_training(run_state(0, 0), examples, 4, 50.0, metrics, record)

    assert record["stopped"] is True
    assert metrics["skipped_steps"] == 1
    assert seen["saves"] == [(1, False)]


@pytest.mark.parametrize(("accel", "expected"), [("gpu", ("cuda", "float16")), ("tpu", ("cpu", "bfloat16"))])
def test_verify_runs_on_the_gpu_only_on_gpu_kernels(
    monkeypatch: pytest.MonkeyPatch, accel: str, expected: tuple[str, str]
) -> None:
    monkeypatch.setattr(sft, "ACCEL", accel)
    monkeypatch.setattr(sft, "DRY_RUN", False)

    assert sft.verify_target() == expected


def test_verify_dry_run_stays_on_the_cpu_on_a_gpu_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sft, "ACCEL", "gpu")
    monkeypatch.setattr(sft, "DRY_RUN", True)

    assert sft.verify_target() == ("cpu", "bfloat16")
