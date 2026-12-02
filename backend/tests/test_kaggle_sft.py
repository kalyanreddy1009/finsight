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
