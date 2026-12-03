"""Kaggle TPU SFT kernel: fine-tunes Qwen/Qwen3.5-2B on the FinSight tool-use dataset (finsight-sft-v1).

Runs as a Kaggle script kernel (TPU and internet on, no GPU). Every stage records "ok" or "failed: <tail>"
in OUT/summary.json. Stage order: env_report, install, build_sft, then the training paths, then (if the
checkpoint saved) verify and gguf.

Paths, tried in order. Each runs in its own worker process so a hang or crash cannot take down the run.
The next path is tried only when the worker's load_model or probe stage failed. Once the probe passed,
a later failure stops the run and is recorded without a fallback.
  full_fsdp         torch_xla SPMD, full-parameter fine-tune, weights sharded over all chips
  lora_fsdp         torch_xla SPMD, LoRA r=32, base weights sharded over all chips
  lora_single_chip  torch_xla, LoRA r=32 on one chip

Outputs: OUT/summary.json, CKPT (merged full weights), GGUF (q8_0).
Worker mode:  sft.py --worker <path>     Reload check:  sft.py --verify
Local dry run (SFT_DRY_RUN=1 tests LoRA, SFT_DRY_RUN=full tests full fine-tuning):
    SFT_DRY_RUN=1 SFT_WORK=<dir> SFT_INPUT_ROOT=<dir> python sft.py
"""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import json
import math
import os
import random
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

WORK = Path(os.environ.get("SFT_WORK", "/kaggle/working"))
OUT = WORK / "sft"
CKPT = OUT / "model"
GGUF = OUT / "finsight-sft-q8_0.gguf"
VERIFY_FILE = OUT / "verify.json"
LLAMA = Path(tempfile.gettempdir()) / "llama.cpp"  # outside WORK: its files would join the output
LLAMA_REPO = "https://github.com/ggml-org/llama.cpp"
DATA_DIR = Path(tempfile.gettempdir()) / "sft_data"
TRAIN_FILE = DATA_DIR / "train.jsonl"
VAL_FILE = DATA_DIR / "val.jsonl"
META_FILE = DATA_DIR / "meta.json"
INPUT_ROOT = Path(os.environ.get("SFT_INPUT_ROOT", "/kaggle/input"))
SRC_ROOT = Path("/kaggle/src")
HF_REPO = "Qwen/Qwen3.5-2B"
DRY_RUN_MODES = {"1": "cpu_tiny", "full": "cpu_tiny_full"}
DRY_RUN_PATH = DRY_RUN_MODES.get(os.environ.get("SFT_DRY_RUN", ""))
DRY_RUN = DRY_RUN_PATH is not None


def detect_accel() -> str:
    """'gpu' or 'tpu': SFT_ACCEL when set, else a GPU device node means a Kaggle T4 kernel."""
    value = os.environ.get("SFT_ACCEL", "")
    if value in ("tpu", "gpu"):
        return value
    if value:
        raise ValueError(f"SFT_ACCEL must be 'tpu' or 'gpu', not {value!r}")
    return "gpu" if Path("/dev/nvidia0").exists() else "tpu"


def gpu_paths() -> tuple[str, ...]:
    """SFT_GPUS=2 (default) trains data-parallel on two T4s; SFT_GPUS=1 on one."""
    value = os.environ.get("SFT_GPUS", "2")
    if value == "2":
        return (CUDA2_PATH,)
    if value == "1":
        return (CUDA_PATH,)
    raise ValueError(f"SFT_GPUS must be '1' or '2', not {value!r}")


def session_budget_s() -> float:
    """SFT_SESSION_H: the Kaggle session length in hours, from main() start (default 8)."""
    hours = float(os.environ.get("SFT_SESSION_H", "8"))
    if not (math.isfinite(hours) and hours > 0):
        raise ValueError(f"SFT_SESSION_H must be a positive number of hours, not {hours!r}")
    return hours * 3600.0


ACCEL = detect_accel()
DRY_RUN_ROWS = 6
DRY_RUN_CROPS = (1000, 1500)  # tokens kept per example: two buckets, short enough for bf16 on a CPU
SOURCE_FILE = "train_sft.jsonl"
DATASET_VARIANT = "sft"
HOLDOUT_MARKER = "HOLDOUT_DO_NOT_TRAIN"
TAIL_LINES = 20
SEED = 42
VAL_FRACTION = 0.03
MAX_LEN = 8192
BUCKETS = (1024, 2048, 3072, 4096, 6144, 8192)
EPOCHS = 2
GRAD_ACCUM = 1  # one compiled backward variant per bucket; accumulation would double the graph count
SINGLE_CHIP_BATCH = 2
DRY_RUN_BATCH = 2
CUDA_PATH = "lora_cuda"
CUDA_BATCH = 1
CUDA_MAX_BAD_STEPS = 20  # fp16 scale search: consecutive skipped steps before a run is abandoned
CUDA2_PATH = "lora_cuda2"  # two T4s, one process each, data parallel over gloo on the CPU
CUDA2_WORLD = 2
DIST_TIMEOUT_S = 900  # gloo rendezvous and collective timeout
RESUME_EVERY_S = 1800  # cuda2: resume state is saved this often, and at every pause
PEER_GRACE_S = 1200  # rank 0 gets this long to stop after rank 1 failed
PEER_EXIT_S = 60  # rank 1 gets this long to finish after rank 0 exited
POLL_S = 0.5  # supervisor poll interval
RESUME_DIR = OUT / "resume"
RESUME_FILE = RESUME_DIR / "state.pt"
RESUME_VERSION = 1
RESUME_METRICS = ("val_loss_before", "skipped_steps")
MIN_SESSION_FRACTION = 0.1  # cuda2: a session must fit at least this share of the epoch
PAUSED_STAGE = "skipped: paused"
FLA_SPECS = ("flash-linear-attention==0.6.0", "fla-core==0.6.0")
SPMD_PATHS = ("full_fsdp", "lora_fsdp")
LORA_PATHS = ("lora_fsdp", "lora_single_chip", "cpu_tiny", CUDA_PATH, CUDA2_PATH)
LEARNING_RATE = {
    "full_fsdp": 1e-5,
    "lora_fsdp": 2e-4,
    "lora_single_chip": 2e-4,
    CUDA_PATH: 2e-4,
    CUDA2_PATH: 2e-4,
    "cpu_tiny": 1e-4,
    "cpu_tiny_full": 1e-5,
}
PROBE_ONLY = os.environ.get("SFT_PROBE_ONLY") == "1"
MIN_LR_RATIO = 0.1
WARMUP_FRACTION = 0.03
MAX_GRAD_NORM = 1.0
LORA_RANK = 32
LORA_ALPHA = 64
SESSION_BUDGET_S = session_budget_s()  # whole Kaggle session, from main() start
FINISH_RESERVE_S = 5400  # kept free for eval_after, save, verify and gguf
POST_WORKER_S = 3000  # kept free after the worker for verify and gguf
MAX_BAD_STEPS = 5  # consecutive non-finite training losses before the run is abandoned
MIN_KEPT_SHARE = 0.75  # share of training examples that must stay in probed buckets
MIN_WORKER_S = 60
MIN_PATH_S = 2 * 3600  # a fallback path needs at least this much session time left
PROBE_ROUNDS = 3  # train steps per bucket in the probe; the first round carries the compile
PROBE_LR = 1e-12  # not 0.0: XLA treats the scalars 0 and 1 as constants and compiles another graph
PROBE_BUDGET_S = 2.5 * 3600
PARTIAL_EVERY_S = 3600
MIN_EPOCH_FRACTION = 0.5  # fewer planned steps than this share of one epoch fails the train stage
DRY_TRAIN_BUDGET_S = 3600
DRY_RUN_TIMEOUT_S = 3 * 3600
DEADLINE_ENV = "SFT_DEADLINE"
PARTIAL = OUT / "partial"
PARTIAL_TMP = OUT / "partial_tmp"
VERIFY_TIMEOUT_S = 2400
VERIFY_PROMPTS = 2
GENERATE_TOKENS = 96
MAX_CKPT_GB = 6.0
LOSS_LOG_EVERY = 10
WARMUP_STEPS = 2
TEMPLATE_ERROR_LIMIT = 0.01
PAIR_OUTCOMES = ("kept", "template_error", "too_long", "no_labels")
DRY_RUN_LAYERS = 4
DRY_RUN_DIMS = {
    "hidden_size": 64,
    "intermediate_size": 128,
    "num_attention_heads": 2,
    "num_key_value_heads": 1,
    "head_dim": 32,
    "linear_num_key_heads": 2,
    "linear_num_value_heads": 2,
    "linear_key_head_dim": 16,
    "linear_value_head_dim": 16,
}
IGNORE_INDEX = -100
LOSS_CHUNK = 1024  # positions per logits chunk in causal_lm_loss
PACKAGES = (
    "python",
    "torch",
    "torch_xla",
    "jax",
    "jaxlib",
    "transformers",
    "peft",
    "accelerate",
    "tokenizers",
)
TRANSFORMERS_SPECS = ("transformers", "git+https://github.com/huggingface/transformers.git")
TOKENIZER_FILES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "chat_template.jinja",
)
WORKER_STAGES = ("load_model", "probe", "eval_before", "train", "eval_after", "report", "save")

if DRY_RUN_PATH is not None:
    PATHS = (DRY_RUN_PATH,)
elif ACCEL == "gpu":
    PATHS = gpu_paths()
else:
    PATHS = ("full_fsdp", "lora_fsdp", "lora_single_chip")

RenderFn = Callable[[list[dict[str, Any]], list[dict[str, Any]], bool, bool], str]
EncodeFn = Callable[[str], list[int]]


class StepError(Exception):
    """A stage failed. The message is the exact failing output tail."""


def log(message: str) -> None:
    print(message, flush=True)


def tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def run(
    cmd: list[str],
    env: dict[str, str] | None = None,
    timeout: int | None = None,
    cwd: Path | None = None,
) -> str:
    log("$ " + " ".join(cmd))
    try:
        result = subprocess.run(
            cmd, env=env, cwd=cwd, capture_output=True, text=True, check=False, timeout=timeout
        )  # fmt: skip
    except subprocess.TimeoutExpired as error:
        raise StepError(f"timed out after {timeout}s: {cmd[:3]}") from error
    output = (result.stdout or "") + (result.stderr or "")
    log(tail(output))
    if result.returncode != 0:
        raise StepError(f"exit {result.returncode}: {tail(output)}")
    return result.stdout.strip()


def stage(steps: dict[str, str], name: str, action: Callable[[], Any]) -> Any:
    """Runs one stage. A failure is printed and recorded in steps; the result is None then."""
    log(f"== stage {name}")
    try:
        value = action()
    except Exception as error:  # recorded in the summary and printed here; not swallowed
        traceback.print_exc()
        steps[name] = f"failed: {tail(str(error))}"
        return None
    steps[name] = "ok"
    return value


# ---- pure helpers (unit tested without TPU, torch or transformers) ----


def is_usable_sft(manifest: Path) -> bool:
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    folder = manifest.parent
    return (
        isinstance(data, dict)
        and data.get("variant") == DATASET_VARIANT
        and data.get("synthetic") is True
        and data.get("holdout") is not True
        and not (folder / HOLDOUT_MARKER).exists()
        and (folder / SOURCE_FILE).is_file()
    )


def find_sft_root(root: Path | None = None) -> Path:
    """The one mounted folder holding a usable (synthetic, non-holdout, unmarked) SFT dataset."""
    search_root = INPUT_ROOT if root is None else root
    folders = sorted(
        {manifest.parent for manifest in search_root.rglob("manifest.json") if is_usable_sft(manifest)}
    )
    if not folders:
        raise StepError(f"no usable sft dataset under {search_root}")
    if len(folders) > 1:
        raise StepError(f"more than one usable sft dataset: {[str(folder) for folder in folders]}")
    return folders[0]


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def strip_reasoning(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: value for key, value in message.items() if key != "reasoning_content"} for message in messages
    ]


def group_key(row: dict[str, Any]) -> str:
    """Rows asking the same question share this key, so no validation question also appears in training."""
    questions = [message["content"] for message in row["messages"] if message["role"] == "user"]
    text = (
        " ".join(questions[-1].lower().split()) if questions else json.dumps(strip_reasoning(row["messages"]))
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_train_val(
    rows: list[dict[str, Any]], fraction: float, seed: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    keys = [group_key(row) for row in rows]
    groups = sorted(set(keys))
    random.Random(seed).shuffle(groups)
    val_count = max(1, math.ceil(fraction * len(groups))) if groups else 0
    val_keys = set(groups[:val_count])
    train = [row for row, key in zip(rows, keys, strict=True) if key not in val_keys]
    val = [row for row, key in zip(rows, keys, strict=True) if key in val_keys]
    return train, val


def uses_thinking(row: dict[str, Any]) -> bool:
    return any(
        message["role"] == "assistant" and bool(message.get("reasoning_content"))
        for message in row["messages"]
    )


def turn_pairs(messages: list[dict[str, Any]]) -> list[tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
    """(prompt messages, prompt plus this assistant turn) for every assistant message."""
    return [
        (messages[:index], messages[: index + 1])
        for index, message in enumerate(messages)
        if message["role"] == "assistant"
    ]


def mask_labels(prompt_ids: list[int], full_ids: list[int]) -> tuple[list[int], list[int], bool]:
    """ids, labels (loss only after the shared prompt prefix), and whether the prompt diverged."""
    shared = 0
    for left, right in zip(prompt_ids, full_ids, strict=False):
        if left != right:
            break
        shared += 1
    labels = [IGNORE_INDEX] * shared + list(full_ids[shared:])
    return list(full_ids), labels, shared < len(prompt_ids)


def bucket_for(length: int, buckets: tuple[int, ...] = BUCKETS) -> int | None:
    return next((bucket for bucket in sorted(buckets) if bucket >= length), None)


def group_by_bucket(lengths: list[int], buckets: tuple[int, ...]) -> dict[int, list[int]]:
    groups: dict[int, list[int]] = {}
    for index, length in enumerate(lengths):
        bucket = bucket_for(length, buckets)
        if bucket is not None:
            groups.setdefault(bucket, []).append(index)
    return groups


def build_batches(
    lengths: list[int], batch_size: int, seed: int, epoch: int, buckets: tuple[int, ...] = BUCKETS
) -> list[tuple[int, list[int]]]:
    """Shuffled same-bucket batches of exactly batch_size indices; a short chunk wraps to the bucket start."""
    rng = random.Random(seed * 1000 + epoch)
    batches: list[tuple[int, list[int]]] = []
    for bucket, indices in sorted(group_by_bucket(lengths, buckets).items()):
        order = list(indices)
        rng.shuffle(order)
        for start in range(0, len(order), batch_size):
            chunk = order[start : start + batch_size]
            chunk += [order[offset % len(order)] for offset in range(batch_size - len(chunk))]
            batches.append((bucket, chunk))
    rng.shuffle(batches)
    return batches


def probe_batches(
    lengths: list[int], batch_size: int, buckets: tuple[int, ...] = BUCKETS
) -> list[tuple[int, list[int]]]:
    """One batch per present bucket, shortest first: cheap compiles come first, so a stop loses least."""
    groups = group_by_bucket(lengths, buckets)
    return [
        (bucket, [groups[bucket][offset % len(groups[bucket])] for offset in range(batch_size)])
        for bucket in sorted(groups)
    ]


def next_probe_fits(done: list[tuple[int, float]], next_bucket: int, seconds_left: float) -> bool:
    """Estimates the next bucket's compiling round from the last one; compile grows faster than linear."""
    if not done:
        return True
    last_bucket, last_first = done[-1]
    estimate = last_first * (next_bucket / last_bucket) ** 2
    return estimate <= seconds_left


def plan_steps(
    batch_buckets: list[int], steady: dict[int, float], seconds_left: float, epochs: int
) -> tuple[int, float]:
    """(optimizer steps that fit in the time left, mean step seconds over one epoch's batches)."""
    full = len(batch_buckets) * epochs
    if not batch_buckets:
        return 0, 0.0
    mean = sum(steady[bucket] for bucket in batch_buckets) / len(batch_buckets)
    if mean <= 0:
        return full, mean
    affordable = max(0, int(seconds_left / mean))
    return min(full, affordable), mean


def within_buckets(examples: list[dict[str, Any]], active: list[int]) -> tuple[list[dict[str, Any]], int]:
    """Examples whose length bucket was probed (kept), and how many were dropped."""
    kept = [example for example in examples if bucket_for(len(example["input_ids"])) in active]
    return kept, len(examples) - len(kept)


def train_deadline(path_name: str, now: float, deadline: float) -> float:
    """Wall-clock time after which training stops; dry runs keep their own short budget."""
    if path_name in DRY_RUN_MODES.values():
        return now + DRY_TRAIN_BUDGET_S
    return deadline - FINISH_RESERVE_S


def worker_timeout(path_name: str, now: float, deadline: float) -> float:
    """Subprocess timeout for one worker: whatever session time remains, less the post-worker reserve."""
    if path_name in DRY_RUN_MODES.values():
        return DRY_RUN_TIMEOUT_S
    return max(MIN_WORKER_S, deadline - now - POST_WORKER_S)


def fallback_block(index: int, seconds_left: float, dry: bool) -> str | None:
    """Why the path at this index must not start, or None when it may."""
    if index == 0 or dry or seconds_left >= MIN_PATH_S:
        return None
    return f"{seconds_left:.0f}s of session left, under the {MIN_PATH_S}s a fallback path needs"


def lr_at(step: int, total: int, peak: float) -> float:
    """Linear warmup, then cosine from peak down to peak * MIN_LR_RATIO at the last step."""
    warmup = max(1, round(total * WARMUP_FRACTION))
    floor = peak * MIN_LR_RATIO
    if step < warmup:
        return peak * (step + 1) / warmup
    decay_steps = max(1, total - 1 - warmup)
    progress = min(1.0, max(0.0, (step - warmup) / decay_steps))
    return floor + (peak - floor) * 0.5 * (1 + math.cos(math.pi * progress))


def optimizer_steps(n_batches_per_epoch: int, epochs: int = EPOCHS, accum: int = GRAD_ACCUM) -> int:
    return math.ceil(n_batches_per_epoch * epochs / accum)


def first_tool_call_index(messages: list[dict[str, Any]]) -> int | None:
    return next(
        (
            index
            for index, message in enumerate(messages)
            if message["role"] == "assistant" and message.get("tool_calls")
        ),
        None,
    )


def encode_pair(
    prefix: list[dict[str, Any]],
    upto: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    thinking: bool,
    render_fn: RenderFn,
    encode_fn: EncodeFn,
) -> tuple[str, dict[str, Any] | None, bool]:
    """(outcome, example or None, prefix_mismatch). Outcome is kept, template_error, too_long or no_labels."""
    try:
        prompt_text = render_fn(prefix, tools, True, thinking)
        full_text = render_fn(upto, tools, False, thinking)
    except Exception as error:  # counted as template_error in the stage summary; the detail is logged
        log(f"template error, turn skipped: {type(error).__name__}: {tail(str(error))}")
        return "template_error", None, False
    ids, labels, mismatch = mask_labels(encode_fn(prompt_text), encode_fn(full_text))
    if len(ids) > MAX_LEN:
        return "too_long", None, False
    if all(label == IGNORE_INDEX for label in labels):
        return "no_labels", None, False
    return "kept", {"input_ids": ids, "labels": labels}, mismatch


def examples_from_rows(
    rows: list[dict[str, Any]], render_fn: RenderFn, encode_fn: EncodeFn
) -> tuple[list[dict[str, Any]], Counter[str]]:
    examples: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for row in rows:
        thinking = uses_thinking(row)
        for prefix, upto in turn_pairs(row["messages"]):
            outcome, example, mismatch = encode_pair(
                prefix, upto, row["tools"], thinking, render_fn, encode_fn
            )
            counts[outcome] += 1
            if mismatch:
                counts["prefix_mismatch"] += 1
            if example is not None:
                examples.append(example)
    return examples, counts


def verify_prompts(
    val_rows: list[dict[str, Any]], render_fn: RenderFn, limit: int = VERIFY_PROMPTS
) -> list[dict[str, str]]:
    prompts: list[dict[str, str]] = []
    for row in val_rows:
        if len(prompts) >= limit:
            break
        messages = row["messages"]
        index = first_tool_call_index(messages)
        if index is None:
            continue
        try:
            prompt = render_fn(messages[:index], row["tools"], True, False)
        except Exception as error:  # the row is skipped; the detail is logged
            log(f"verify prompt skipped: {type(error).__name__}: {tail(str(error))}")
            continue
        expected = messages[index]["tool_calls"][0]["function"]["name"]
        prompts.append({"prompt": prompt, "expected_tool": expected})
    return prompts


def throughput(times: list[float], tokens: list[int]) -> tuple[float | None, float | None]:
    """(median optimizer-step seconds, tokens per second), compile-warmup steps excluded."""
    steady_times, steady_tokens = times[WARMUP_STEPS:], tokens[WARMUP_STEPS:]
    if not steady_times:
        steady_times, steady_tokens = times, tokens
    seconds = sum(steady_times)
    if not steady_times or seconds <= 0:
        return None, None
    return round(statistics.median(steady_times), 3), round(sum(steady_tokens) / seconds, 1)


def parse_tool_name(text: str) -> str | None:
    """Tool name of the first tool call in generated text, in either Qwen format; None if there is none."""
    block = re.search(r"<tool_call>(.*?)(?:</tool_call>|$)", text, re.DOTALL)
    if block is None:
        return None
    xml = re.search(r"<function=([\w.\-]+)>", block.group(1))
    if xml:
        return xml.group(1)
    named = re.search(r'"name"\s*:\s*"([\w.\-]+)"', block.group(1))
    return named.group(1) if named else None


def assemble_summary(steps: dict[str, str], details: dict[str, Any]) -> dict[str, Any]:
    """A paused run (cuda2 session ended early, resume state saved) is neither ok nor failed."""
    failed = sorted(name for name, state in steps.items() if state not in ("ok", PAUSED_STAGE))
    if failed:
        overall = "failed"
    elif PAUSED_STAGE in steps.values():
        overall = "paused"
    else:
        overall = "ok"
    return {"steps": steps, "failed_stages": failed, "overall": overall, **details}


def epochs_for(path_name: str) -> int:
    """cuda2 trains one epoch (the schedule spans it); every other path trains EPOCHS."""
    return 1 if path_name == CUDA2_PATH else EPOCHS


def training_signature(
    lengths: list[int], batch_size: int, active: list[int], epochs: int, peak: float, total: int
) -> str:
    """Identifies the run a resume state belongs to; a change in data, batching or schedule changes it."""
    lengths_digest = hashlib.sha256(json.dumps(lengths).encode("utf-8")).hexdigest()
    fields = [
        SEED,
        len(lengths),
        lengths_digest,
        batch_size,
        active,
        epochs,
        LORA_RANK,
        LORA_ALPHA,
        HF_REPO,
        peak,
        total,
    ]
    return hashlib.sha256(json.dumps(fields).encode("utf-8")).hexdigest()


def find_resume(root: Path | None = None) -> Path | None:
    """The one resume state (a state.pt inside a folder named resume) under the input root, or None."""
    search_root = INPUT_ROOT if root is None else root
    found = sorted(path for path in search_root.rglob("state.pt") if path.parent.name == "resume")
    if len(found) > 1:
        raise StepError(f"more than one resume state: {[str(path) for path in found]}")
    return found[0] if found else None


def dir_size_gb(path: Path) -> float:
    return round(sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) / 1e9, 3)


def write_json_atomic(path: Path, data: Any) -> None:
    """Writes JSON through a temporary file and os.replace, so a kill never leaves a half-written file."""
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def kept_share(lengths: list[int], active: list[int]) -> float:
    """Share of training examples whose length bucket is one of the active buckets."""
    if not lengths:
        return 0.0
    return sum(bucket_for(length) in active for length in lengths) / len(lengths)


def quality_problem(metrics: dict[str, Any], dry_run: bool = False) -> str | None:
    """None when fine-tuning lowered validation loss; otherwise why not. A dry run only needs both values."""
    before, after = metrics.get("val_loss_before"), metrics.get("val_loss_after")
    if before is None or after is None:
        return f"validation loss missing: before={before}, after={after}"
    if dry_run or after < before:
        return None
    return f"validation loss did not improve: before {before}, after {after}"


def jsonl(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(row) + "\n" for row in rows)


# ---- main process stages ----


def package_versions() -> dict[str, str]:
    code = (
        "import json, sys, importlib.metadata as m\n"
        f"out = {{'python': sys.version.split()[0]}}\n"
        f"for name in {PACKAGES[1:]!r}:\n"
        "    try:\n"
        "        out[name] = m.version(name.replace('_', '-'))\n"
        "    except m.PackageNotFoundError:\n"
        "        out[name] = 'not installed'\n"
        "print(json.dumps(out))\n"
    )
    return json.loads(run([sys.executable, "-c", code]).splitlines()[-1])


def device_count(library: str) -> int | str:
    snippets = {
        "torch_xla": "import torch_xla.runtime as xr; print(xr.global_runtime_device_count())",
        "jax": "import jax; print(jax.device_count())",
    }
    env = {**os.environ, "PJRT_DEVICE": "TPU"}
    try:
        return int(run([sys.executable, "-c", snippets[library]], env=env, timeout=300).splitlines()[-1])
    except (StepError, ValueError) as error:
        return f"unavailable: {tail(str(error))}"


def cuda_device() -> dict[str, Any]:
    """CUDA availability and device name, read in a child process; raises when no GPU is usable."""
    code = (
        "import json, torch\n"
        "ok = torch.cuda.is_available()\n"
        "print(json.dumps({'available': ok, 'name': torch.cuda.get_device_name(0) if ok else None}))\n"
    )
    device = json.loads(run([sys.executable, "-c", code], timeout=300).splitlines()[-1])
    if not device["available"]:
        raise StepError("torch.cuda.is_available() is False; the GPU accelerator has no usable device")
    return device


def env_report(details: dict[str, Any]) -> dict[str, Any]:
    report: dict[str, Any] = {"versions": package_versions()}
    if ACCEL == "gpu" and not DRY_RUN:
        report["cuda"] = cuda_device()
        details["env"] = report
        return report
    report["tpu_devices"] = {library: device_count(library) for library in ("torch_xla", "jax")}
    details["env"] = report
    if not DRY_RUN and not any(isinstance(count, int) for count in report["tpu_devices"].values()):
        raise StepError(f"no TPU device count from torch_xla or jax: {report['tpu_devices']}")
    return report


def projected_epoch_hours(histogram: dict[Any, int], steady: dict[int, float], batch_size: int) -> float:
    """Hours for one epoch over the kept examples, from each bucket's steady step seconds."""
    kept = [(int(bucket), count) for bucket, count in histogram.items() if bucket is not None]
    seconds = sum(count * steady[bucket] for bucket, count in kept if bucket in steady)
    return seconds / batch_size / 3600


def config_check() -> str:
    """Model type reported by the installed transformers for the target repo; raises when it is unknown."""
    code = (
        "from transformers import AutoConfig; import transformers\n"
        f"c = AutoConfig.from_pretrained({HF_REPO!r})\n"
        "print(transformers.__version__, c.model_type)\n"
    )
    return run([sys.executable, "-c", code], timeout=300).splitlines()[-1]


def ensure_extras() -> str:
    """The LoRA path needs peft and accelerate even when the preinstalled transformers works."""
    missing = [name for name in ("peft", "accelerate") if importlib.util.find_spec(name) is None]
    if missing:
        run([sys.executable, "-m", "pip", "install", "-q", *missing], timeout=900)
    if importlib.util.find_spec("torchao") is not None:  # peft refuses to load beside the image's old torchao
        run([sys.executable, "-m", "pip", "uninstall", "-q", "-y", "torchao"], timeout=300)
    return f"installed {missing}" if missing else "present"


def install_fla() -> str:
    """flash-linear-attention kernels for Qwen3.5's linear-attention layers. Without them transformers runs
    a slow path silently, so an import failure here stops the run."""
    run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", *FLA_SPECS], timeout=900)
    missing = [name for name in ("einops", "triton") if importlib.util.find_spec(name) is None]
    if missing:
        run([sys.executable, "-m", "pip", "install", "-q", *missing], timeout=900)
    code = (
        "import importlib.metadata as m, torch, triton\n"
        "from fla.ops.gated_delta_rule import chunk_gated_delta_rule\n"
        "print('torch', torch.__version__, 'triton', triton.__version__, "
        "'fla', m.version('flash-linear-attention'))\n"
    )
    return run([sys.executable, "-c", code], timeout=300).splitlines()[-1]


def install(details: dict[str, Any]) -> dict[str, Any]:
    info: dict[str, Any] = {"attempts": [], "torch_before": package_versions()["torch"]}
    details["install"] = info
    for spec in (None, *TRANSFORMERS_SPECS):
        label = spec or "preinstalled"
        try:
            if spec is not None:
                run(
                    [sys.executable, "-m", "pip", "install", "-q", "-U", spec, "peft", "accelerate"],
                    timeout=900,
                )
            found = config_check()
        except StepError as error:
            info["attempts"].append({"spec": label, "result": f"failed: {tail(str(error))}"})
            continue
        info["attempts"].append({"spec": label, "result": found})
        info["extras"] = ensure_extras()
        if ACCEL == "gpu" and not DRY_RUN:
            info["fla"] = install_fla()
        info["transformers_used"] = found.split()[0]
        info["torch_after"] = package_versions()["torch"]
        return info
    info["torch_after"] = package_versions()["torch"]
    raise StepError(f"no transformers version loads {HF_REPO}: {info['attempts']}")


def render_chat(
    tokenizer: Any,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    generation: bool,
    thinking: bool,
) -> str:
    return tokenizer.apply_chat_template(
        messages,
        tools=tools,
        tokenize=False,
        add_generation_prompt=generation,
        enable_thinking=thinking,
    )


def encode_text(tokenizer: Any, text: str) -> list[int]:
    return tokenizer(text, add_special_tokens=False)["input_ids"]


def check_template_errors(counts: Counter[str]) -> None:
    pairs = sum(counts[outcome] for outcome in PAIR_OUTCOMES)
    errors = counts["template_error"]
    if pairs == 0 or errors > TEMPLATE_ERROR_LIMIT * pairs:
        raise StepError(f"chat template failed on {errors} of {pairs} turn pairs")
    kept, mismatches = counts["kept"], counts["prefix_mismatch"]
    if mismatches > TEMPLATE_ERROR_LIMIT * kept:
        raise StepError(
            f"rendered prompt is not a prefix of the full turn in {mismatches} of {kept} kept pairs"
        )


def write_data(
    train: list[dict[str, Any]], val: list[dict[str, Any]], pad_id: int, verify: list[dict[str, str]]
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TRAIN_FILE.write_text(jsonl(train), encoding="utf-8")
    VAL_FILE.write_text(jsonl(val), encoding="utf-8")
    META_FILE.write_text(json.dumps({"pad_id": pad_id, "verify": verify}), encoding="utf-8")


def crop_for_dry_run(examples: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last tokens of each example (the labelled ones), cycling through DRY_RUN_CROPS."""
    sizes = (DRY_RUN_CROPS[index % len(DRY_RUN_CROPS)] for index in range(len(examples)))
    return [
        {key: values[-size:] for key, values in example.items()}
        for example, size in zip(examples, sizes, strict=True)
    ]


def build_sft(details: dict[str, Any]) -> dict[str, Any]:
    from transformers import AutoTokenizer  # imported after install so the new version is used

    root = find_sft_root()
    rows = load_rows(root / SOURCE_FILE)
    if DRY_RUN:
        rows = rows[:DRY_RUN_ROWS]
    tokenizer = AutoTokenizer.from_pretrained(HF_REPO)
    render_fn: RenderFn = partial(render_chat, tokenizer)
    encode_fn: EncodeFn = partial(encode_text, tokenizer)
    train_rows, val_rows = split_train_val(rows, VAL_FRACTION, SEED)
    train_examples, train_counts = examples_from_rows(train_rows, render_fn, encode_fn)
    val_examples, val_counts = examples_from_rows(val_rows, render_fn, encode_fn)
    check_template_errors(train_counts + val_counts)
    if DRY_RUN:
        train_examples, val_examples = crop_for_dry_run(train_examples), crop_for_dry_run(val_examples)
    if not train_examples:
        raise StepError("no train example has assistant tokens inside the length limit")
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    write_data(
        train_examples, val_examples, pad_id, verify_prompts(train_rows if DRY_RUN else val_rows, render_fn)
    )
    histogram = Counter(bucket_for(len(example["input_ids"])) for example in train_examples)
    details["sft"] = {
        "rows": len(rows),
        "train_rows": len(train_rows),
        "val_rows": len(val_rows),
        "train_counts": dict(train_counts),
        "val_counts": dict(val_counts),
        "train_examples": len(train_examples),
        "val_examples": len(val_examples),
        "bucket_histogram": dict(histogram),
    }
    return details["sft"]


def script_path() -> Path:
    candidate = Path(globals().get("__file__", ""))
    if candidate.is_file():
        return candidate
    matches = sorted(SRC_ROOT.rglob("sft.py"))
    if matches:
        return matches[0]
    raise StepError("cannot locate sft.py to start worker processes")


def worker_env(deadline: float, path_name: str = "") -> dict[str, str]:
    """Environment for a worker: its device and the session deadline it must stop training by."""
    env = {**os.environ, DEADLINE_ENV: str(deadline)}
    if is_cuda(path_name):
        env.pop("PJRT_DEVICE", None)
        env["CUDA_VISIBLE_DEVICES"] = "0"
        env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"  # less fragmentation on a 16 GB T4
    else:
        env["PJRT_DEVICE"] = "CPU" if DRY_RUN else "TPU"
    return env


def read_worker_result(result_file: Path) -> dict[str, Any]:
    """The worker's result file, or an empty result that says why it could not be read. Never raises."""
    if not result_file.is_file():
        return {"stages": {}, "worker_problem": "worker wrote no result file"}
    try:
        return json.loads(result_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {"stages": {}, "worker_problem": f"unreadable worker result: {tail(str(error))}"}


def worker_stem(path_name: str, rank: int) -> str:
    """File stem of one worker's result and log; rank 0 keeps the single-process names."""
    return f"worker_{path_name}" if rank == 0 else f"worker_{path_name}_rank{rank}"


def free_port() -> int:
    """A TCP port nobody listens on right now, for the gloo rendezvous (a small race is accepted)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def rank_env(deadline: float, path_name: str, rank: int, port: int) -> dict[str, str]:
    """Environment of one cuda2 rank: its own GPU, its rank, and the shared rendezvous address."""
    env = worker_env(deadline, path_name)
    env.update(
        SFT_RANK=str(rank),
        SFT_WORLD=str(CUDA2_WORLD),
        MASTER_ADDR="127.0.0.1",
        MASTER_PORT=str(port),
        CUDA_VISIBLE_DEVICES=str(rank),
    )
    return env


def reap_all(procs: list[subprocess.Popen[bytes]]) -> None:
    """Kills every process still running and waits for all of them, so none outlives its supervisor."""
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
    for proc in procs:
        proc.wait()


def supervise_pair(procs: list[subprocess.Popen[bytes]], timeout_s: float) -> list[str | None]:
    """Waits for both ranks and returns each rank's problem (None when it exited 0 untouched).

    Rank 0 decides the run. When it exits, rank 1 gets PEER_EXIT_S to follow; when rank 1 fails first,
    rank 0 gets PEER_GRACE_S. Whatever is still running at timeout_s is killed.
    """
    killed: dict[int, str] = {}
    due: dict[int, tuple[float, str]] = {}
    started = time.monotonic()
    try:
        while any(proc.poll() is None for proc in procs):
            now = time.monotonic()
            if now - started > timeout_s:
                for rank, proc in enumerate(procs):
                    if proc.poll() is None:
                        killed[rank] = f"timed out after {timeout_s:.0f}s"
                break
            codes = [proc.poll() for proc in procs]
            if codes[0] is not None and codes[1] is None:
                due.setdefault(1, (now + PEER_EXIT_S, "rank 0 exited and rank 1 did not follow"))
            if codes[1] not in (None, 0) and codes[0] is None:
                due.setdefault(0, (now + PEER_GRACE_S, "rank 1 failed and rank 0 did not stop"))
            for rank, (when, reason) in list(due.items()):
                if now >= when and procs[rank].poll() is None:
                    killed[rank] = reason
                    procs[rank].kill()
            time.sleep(POLL_S)
    finally:
        reap_all(procs)
    problems: list[str | None] = []
    for rank, proc in enumerate(procs):
        if rank in killed:
            problems.append(f"killed: {killed[rank]}")
        elif proc.returncode != 0:
            problems.append(f"worker exit {proc.returncode}")
        else:
            problems.append(None)
    return problems


def run_cuda2_workers(path_name: str, deadline: float) -> dict[str, Any]:
    """Two data-parallel rank processes on one host; rank 0's result is the path's result."""
    timeout = worker_timeout(path_name, time.time(), deadline)
    port = free_port()
    stems = [worker_stem(path_name, rank) for rank in range(CUDA2_WORLD)]
    for stem in stems:
        (OUT / f"{stem}.json").unlink(missing_ok=True)
    handles = [(OUT / f"{stem}.log").open("w", encoding="utf-8") for stem in stems]
    procs: list[subprocess.Popen[bytes]] = []
    try:
        for rank in range(CUDA2_WORLD):
            command = [sys.executable, str(script_path()), "--worker", path_name]
            env = rank_env(deadline, path_name, rank, port)
            procs.append(subprocess.Popen(command, env=env, stdout=handles[rank], stderr=subprocess.STDOUT))
        problems = supervise_pair(procs, timeout)
    finally:
        reap_all(procs)
        for handle in handles:
            handle.close()
    for stem in stems:
        log(tail((OUT / f"{stem}.log").read_text(encoding="utf-8", errors="replace")))
    result = read_worker_result(OUT / f"{stems[0]}.json")
    messages = [f"rank {rank}: {problem}" for rank, problem in enumerate(problems) if problem]
    if messages:
        result["worker_problem"] = "; ".join(messages)
    return result


def run_worker(path_name: str, deadline: float) -> dict[str, Any]:
    """Runs one training path in a child process; returns what it recorded, even after a timeout."""
    if is_cuda2(path_name):
        return run_cuda2_workers(path_name, deadline)
    result_file = OUT / f"worker_{path_name}.json"
    result_file.unlink(missing_ok=True)
    log_file = OUT / f"worker_{path_name}.log"
    timeout = worker_timeout(path_name, time.time(), deadline)
    problem = None
    with log_file.open("w", encoding="utf-8") as handle:
        try:
            code = subprocess.run(
                [sys.executable, str(script_path()), "--worker", path_name],
                env=worker_env(deadline, path_name),
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
            if code.returncode != 0:
                problem = f"worker exit {code.returncode}"
        except subprocess.TimeoutExpired:
            problem = f"worker timed out after {timeout:.0f}s"
    log(tail(log_file.read_text(encoding="utf-8", errors="replace")))
    result = read_worker_result(result_file)
    if problem:
        result["worker_problem"] = problem
    return result


def needs_fallback(result: dict[str, Any]) -> bool:
    """Only a failed load_model or probe moves on to the next path."""
    stages = result.get("stages", {})
    return stages.get("load_model") != "ok" or stages.get("probe") != "ok"


def run_paths(steps: dict[str, str], details: dict[str, Any], deadline: float) -> str | None:
    """Tries each path until one passes its probe. Copies that path's stage results into steps."""
    last: dict[str, Any] = {}
    details["path_used"] = None
    for index, path_name in enumerate(PATHS):
        reason = fallback_block(index, deadline - time.time(), DRY_RUN)
        if reason:
            log(f"not starting {path_name}: {reason}")
            details["fallback_stopped"] = reason
            break
        log(f"== path {path_name}")
        last = run_worker(path_name, deadline)
        details["attempts"][path_name] = {
            "stages": last.get("stages", {}),
            "metrics": last.get("metrics", {}),
            "worker_problem": last.get("worker_problem"),
        }
        if not needs_fallback(last):
            details["path_used"] = path_name
            break
    for name in WORKER_STAGES:
        steps[name] = last.get("stages", {}).get(name, "failed: not reached")
    if RESUME_FILE.exists():
        details["resume_file"] = str(RESUME_FILE)
    if last.get("metrics", {}).get("paused") and last.get("stages", {}).get("train") == "ok":
        details["paused"] = True  # cuda2 session ended early; only a successful train can pause
    return details["path_used"]


def verify_failed(result: dict[str, Any], dry_run: bool) -> bool:
    """No prompt ran, or none gave a tool call. A dry run's random model only has to run."""
    return result["total"] == 0 or (not dry_run and result["parsed"] == 0)


def verify_stage(details: dict[str, Any]) -> dict[str, Any]:
    env = {**os.environ, "PJRT_DEVICE": "CPU", "JAX_PLATFORMS": "cpu"}
    VERIFY_FILE.unlink(missing_ok=True)
    run([sys.executable, str(script_path()), "--verify"], env=env, timeout=VERIFY_TIMEOUT_S)
    result = json.loads(VERIFY_FILE.read_text(encoding="utf-8"))
    details["verify"] = result
    if verify_failed(result, DRY_RUN):
        raise StepError(f"no verify prompt produced a parsable tool call: {result}")
    return result


def clone_llama() -> bool:
    run(["git", "clone", "--depth", "1", LLAMA_REPO, str(LLAMA)])
    run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "-r",
            "requirements/requirements-convert_hf_to_gguf.txt",
        ],
        cwd=LLAMA,
    )
    return True


def convert_gguf() -> bool:
    run(
        [
            sys.executable,
            str(LLAMA / "convert_hf_to_gguf.py"),
            str(CKPT),
            "--outtype",
            "q8_0",
            "--outfile",
            str(GGUF),
        ],
    )
    return True


def gguf_stage(details: dict[str, Any]) -> float:
    clone_llama()
    convert_gguf()
    details["gguf_gb"] = round(GGUF.stat().st_size / 1e9, 3)
    return details["gguf_gb"]


def quality_stage(details: dict[str, Any]) -> dict[str, Any]:
    metrics = details["attempts"][details["path_used"]]["metrics"]
    problem = quality_problem(metrics, DRY_RUN)
    details["quality"] = {
        "val_loss_before": metrics.get("val_loss_before"),
        "val_loss_after": metrics.get("val_loss_after"),
    }
    if problem:
        raise StepError(problem)
    return details["quality"]


def probe_attempt_metrics(details: dict[str, Any]) -> dict[str, Any]:
    """Metrics of the path used, or of the last path attempted when none passed its probe."""
    attempted = list(details["attempts"])
    path = details.get("path_used") or (attempted[-1] if attempted else None)
    if path is None:
        raise StepError("no worker attempt to summarize")
    metrics = details["attempts"][path]["metrics"]
    if not metrics.get("probe") or "batch_size" not in metrics:
        raise StepError(f"{path} recorded no probe timings")
    return metrics


def probe_summary(details: dict[str, Any]) -> dict[str, Any]:
    """Timing result of a probe-only run: bucket seconds, coverage, peak memory, projected epoch hours."""
    metrics = probe_attempt_metrics(details)
    steady = {int(bucket): entry["steady_s"] for bucket, entry in metrics["probe"].items()}
    counts = details["sft"]["bucket_histogram"].items()
    histogram = {bucket: count for bucket, count in counts if bucket is not None and count > 0}
    uncovered = sorted(bucket for bucket in histogram if bucket not in steady)
    hours = projected_epoch_hours(histogram, steady, metrics["batch_size"])
    details.update(
        probe_only=True,
        probe_s=metrics["probe"],
        peak_gpu_memory=metrics.get("hbm_device0"),
        covered_buckets=sorted(steady),
        uncovered_buckets=uncovered,
        uncovered_examples=sum(histogram[bucket] for bucket in uncovered),
        kept_share=metrics.get("kept_share"),
    )
    if uncovered:
        details.update(projected_epoch_h=None, projected_epoch_h_covered_only=round(hours, 3))
    else:
        details["projected_epoch_h"] = round(hours, 3)
    return {"projected_epoch_h": details["projected_epoch_h"]}


def run_pipeline(steps: dict[str, str], details: dict[str, Any], deadline: float) -> None:
    stage(steps, "env_report", lambda: env_report(details))
    if stage(steps, "install", lambda: install(details)) is None:
        return
    if stage(steps, "build_sft", lambda: build_sft(details)) is None:
        return
    stage(steps, "run_paths", lambda: run_paths(steps, details, deadline))
    if details.get("paused"):  # no quality, verify or gguf until the run is finished
        return
    if PROBE_ONLY:
        for name in ("eval_before", "train", "eval_after", "save"):  # a timing run never reaches these
            steps.pop(name, None)
        stage(steps, "probe_summary", lambda: probe_summary(details))
        return
    if steps.get("save") == "ok":
        stage(steps, "quality", lambda: quality_stage(details))
        stage(steps, "verify", lambda: verify_stage(details))
        stage(steps, "gguf", lambda: gguf_stage(details))
    elif PARTIAL.exists():
        details["partial_checkpoint"] = str(PARTIAL)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    details: dict[str, Any] = {"model": HF_REPO, "attempts": {}, "dry_run": DRY_RUN, "accel": ACCEL}
    deadline = time.time() + SESSION_BUDGET_S
    try:
        run_pipeline(steps, details, deadline)
    finally:
        summary = assemble_summary(steps, details)
        write_json_atomic(OUT / "summary.json", summary)
        log(json.dumps(summary, indent=2))
    return 0 if summary["overall"] in ("ok", "paused") else 1


# ---- worker process (needs torch and transformers; never imported by the tests) ----


class CpuXla:
    """Stands in for torch_xla.core.xla_model in the local dry run."""

    @staticmethod
    def mark_step() -> None:
        return None

    @staticmethod
    def get_memory_info(device: Any) -> dict[str, int]:
        return {"bytes_used": 0, "bytes_limit": 0, "peak_bytes_used": 0}


class CudaXla(CpuXla):
    """Stands in for torch_xla.core.xla_model on the CUDA path: no lazy graph, memory from torch.cuda."""

    @staticmethod
    def get_memory_info(device: Any) -> dict[str, int]:
        import torch

        free, total = torch.cuda.mem_get_info(device)
        return {
            "bytes_used": total - free,
            "bytes_limit": total,
            "peak_bytes_used": torch.cuda.max_memory_allocated(device),
        }


def read_meta() -> dict[str, Any]:
    return json.loads(META_FILE.read_text(encoding="utf-8"))


def is_spmd(path_name: str) -> bool:
    return path_name in SPMD_PATHS


def is_dry(path_name: str) -> bool:
    return path_name in DRY_RUN_MODES.values()


def is_cuda(path_name: str) -> bool:
    return path_name in (CUDA_PATH, CUDA2_PATH)


def is_cuda2(path_name: str) -> bool:
    return path_name == CUDA2_PATH


def uses_lora(path_name: str) -> bool:
    return path_name in LORA_PATHS


# ---- data parallel helpers: each is a no-op on one process, so every other path is unchanged ----


def world_size(state: dict[str, Any]) -> int:
    return int(state.get("world", 1))


def init_gloo(state: dict[str, Any]) -> None:
    """Joins the two-process gloo group over env:// (collectives run on CPU tensors; LoRA is small)."""
    import torch.distributed as dist

    rank, world = int(os.environ["SFT_RANK"]), int(os.environ["SFT_WORLD"])
    dist.init_process_group(
        "gloo",
        init_method="env://",
        rank=rank,
        world_size=world,
        timeout=timedelta(seconds=DIST_TIMEOUT_S),
    )
    state.update(rank=rank, world=world, dist_ready=True)


def destroy_process_group(
    state: dict[str, Any], result: dict[str, Any], save_result: Callable[[], None]
) -> None:
    """Tears the group down. A teardown error is recorded and never replaces the worker's exit code."""
    if not state.get("dist_ready"):
        return
    import torch.distributed as dist

    try:
        dist.destroy_process_group()
    except Exception as error:  # recorded in the worker result; it must not mask the exit code
        traceback.print_exc()
        result["metrics"]["dist_destroy_error"] = tail(str(error))
        save_result()


def sync_params(state: dict[str, Any], params: list[Any]) -> None:
    """Every rank takes rank 0's values (LoRA A starts random, so the processes would otherwise differ)."""
    if world_size(state) == 1:
        return
    import torch
    import torch.distributed as dist

    with torch.no_grad():
        for param in params:
            host = param.detach().cpu().clone()
            dist.broadcast(host, src=0)
            param.copy_(host)


def average_grads(state: dict[str, Any], params: list[Any]) -> None:
    """Replaces every gradient with the mean over ranks, through one flat fp32 CPU tensor (one collective)."""
    world = world_size(state)
    if world == 1:
        return
    if any(param.grad is None for param in params):
        raise StepError("a trainable parameter has no gradient on a data-parallel step")
    import torch
    import torch.distributed as dist

    with torch.no_grad():
        flat = torch.cat([param.grad.detach().float().reshape(-1).cpu() for param in params])
        dist.all_reduce(flat, op=dist.ReduceOp.SUM)
        flat /= world
        offset = 0
        for param in params:
            count = param.grad.numel()
            piece = flat[offset : offset + count].view_as(param.grad)
            param.grad.copy_(piece.to(param.grad.device, param.grad.dtype))
            offset += count


def mean_across(state: dict[str, Any], values: list[float]) -> list[float]:
    """Mean of each value over the ranks; a NaN on any rank comes out NaN on all of them."""
    world = world_size(state)
    if world == 1:
        return list(values)
    import torch
    import torch.distributed as dist

    tensor = torch.tensor(values, dtype=torch.float64)
    dist.all_reduce(tensor, op=dist.ReduceOp.SUM)
    return [float(value) for value in (tensor / world).tolist()]


def agree(state: dict[str, Any], flag: bool) -> bool:
    """True on every rank when any rank says True, so all ranks take the same branch."""
    if world_size(state) == 1:
        return flag
    return mean_across(state, [1.0 if flag else 0.0])[0] > 0.0


def from_rank0(state: dict[str, Any], values: list[float]) -> list[float]:
    """Rank 0's values on every rank. Every rank passes a list of the same length."""
    if world_size(state) == 1:
        return list(values)
    import torch
    import torch.distributed as dist

    tensor = torch.tensor(values, dtype=torch.float64)
    dist.broadcast(tensor, src=0)
    return [float(value) for value in tensor.tolist()]


def trainable_params(model: Any) -> list[Any]:
    return [param for param in model.parameters() if param.requires_grad]


def check_finite(value: float, where: str) -> None:
    if not math.isfinite(value):
        raise StepError(f"loss is not finite at {where}")


def shard_tensor(tensor: Any, mesh: Any, shards: int, xs: Any) -> bool:
    """FSDP-style: shard a 2D+ tensor along its first dimension divisible by the chip count."""
    if tensor.ndim < 2:
        return False
    axis = next((index for index, size in enumerate(tensor.shape) if size % shards == 0), None)
    if axis is None:
        return False
    xs.mark_sharding(tensor, mesh, tuple("fsdp" if index == axis else None for index in range(tensor.ndim)))
    return True


def shard_params(model: Any, mesh: Any, shards: int, xs: Any) -> int:
    return sum(shard_tensor(param, mesh, shards, xs) for param in model.parameters())


class MasterAdamW:
    """AdamW on fp32 master copies of the trainable parameters.

    bf16 keeps 8 significant bits, so a 1e-5 update to a 0.02 weight rounds away to nothing. The model stays
    bf16 for forward and backward; updates accumulate in fp32 and the result is copied back after each step.
    A parameter that is already fp32 (a LoRA adapter) is its own master and costs no extra memory.
    """

    def __init__(self, params: list[Any], lr: float, shard: Callable[[Any], Any] | None = None) -> None:
        import torch

        self.params, self.shard, self.started = params, shard, False
        self.masters = [p if p.dtype == torch.float32 else p.detach().float() for p in params]
        for param, master in zip(params, self.masters, strict=True):
            if master is not param:
                master.requires_grad_(True)
                self._shard(master)
        self.optimizer = torch.optim.AdamW(self.masters, lr=lr, weight_decay=0.0)

    def _shard(self, tensor: Any) -> None:
        if self.shard is not None:
            self.shard(tensor)

    def step(self, lr: float) -> None:
        import torch

        for param, master in zip(self.params, self.masters, strict=True):
            if master is not param and param.grad is not None:
                master.grad = param.grad.detach().float()
        for group in self.optimizer.param_groups:
            group["lr"] = lr
        torch.nn.utils.clip_grad_norm_(self.masters, MAX_GRAD_NORM)
        self.optimizer.step()
        if not self.started:  # the first step creates the moments; unsharded they would fill every chip
            for moments in self.optimizer.state.values():
                for tensor in moments.values():
                    self._shard(tensor)
            self.started = True
        with torch.no_grad():
            for param, master in zip(self.params, self.masters, strict=True):
                if master is not param:
                    param.copy_(master)
                    param.grad = None
        self.optimizer.zero_grad(set_to_none=True)

    def grad_norm(self) -> Any:
        """Total fp32 gradient norm, lazy on XLA: the caller reads it with the loss in one execution."""
        import torch

        norms = [param.grad.detach().float().norm() for param in self.params if param.grad is not None]
        return torch.stack(norms).norm()

    def drop_grads(self) -> None:
        """Discards this step's gradients without updating any weight (a non-finite loss or gradient)."""
        for param, master in zip(self.params, self.masters, strict=True):
            param.grad = None
            if master is not param:
                master.grad = None
        self.optimizer.zero_grad(set_to_none=True)


def make_optimizer(state: dict[str, Any], lr: float) -> MasterAdamW:
    shard = None
    if state["spmd"]:
        shard = partial(shard_tensor, mesh=state["mesh"], shards=state["chips"], xs=state["xs"])
    return MasterAdamW(trainable_params(state["model"]), lr, shard)


def use_xla_checkpointing(model: Any, checkpoint_fn: Any) -> int:
    """Point every checkpointed layer at torch_xla's checkpoint.

    torch.utils.checkpoint looks up a `torch.xla` device module that torch_xla 2.8 does not register,
    so the first backward pass fails with "module 'torch' has no attribute 'xla'".
    """
    count = 0
    for module in model.modules():
        if hasattr(module, "_gradient_checkpointing_func"):
            module._gradient_checkpointing_func = checkpoint_fn
            count += 1
    if count == 0:
        raise StepError("no gradient-checkpointed layers found; transformers changed how it checkpoints")
    return count


def load_causal_lm(source: Any, dtype: Any = None) -> Any:
    import torch
    from transformers import AutoModelForCausalLM

    dtype = torch.bfloat16 if dtype is None else dtype
    try:
        return AutoModelForCausalLM.from_pretrained(source, dtype=dtype)
    except TypeError:  # older transformers name the argument torch_dtype
        return AutoModelForCausalLM.from_pretrained(source, torch_dtype=dtype)


def tiny_model() -> Any:
    """Dry run only: the target architecture, narrowed and shortened, random weights, bf16, on CPU.

    Four layers keep one full-attention layer next to the linear-attention ones (full_attention_interval 4).
    """
    import torch
    from transformers import AutoConfig, AutoModelForCausalLM

    config = AutoConfig.from_pretrained(HF_REPO)
    targets = [config] + [getattr(config, name) for name in ("text_config",) if hasattr(config, name)]
    for target in targets:
        if hasattr(target, "num_hidden_layers"):
            target.num_hidden_layers = DRY_RUN_LAYERS
        if isinstance(getattr(target, "layer_types", None), list):
            target.layer_types = target.layer_types[:DRY_RUN_LAYERS]
        for name, value in DRY_RUN_DIMS.items():
            if hasattr(target, name):
                setattr(target, name, value)
    torch.manual_seed(SEED)
    return AutoModelForCausalLM.from_config(config, dtype=torch.bfloat16)


def setup_spmd(state: dict[str, Any]) -> None:
    import numpy as np
    import torch_xla.distributed.spmd as xs
    import torch_xla.runtime as xr

    xr.use_spmd()
    chips = xr.global_runtime_device_count()
    state.update(mesh=xs.Mesh(np.arange(chips), (chips,), ("fsdp",)), chips=chips, xs=xs, batch_size=chips)


def enable_checkpointing(model: Any, path_name: str) -> int:
    model.config.use_cache = False
    # Recompute activations in backward: otherwise every layer keeps its attention scores and HBM runs out.
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": True})
    # Reentrant checkpointing only gives gradients if the layer inputs need them; LoRA freezes the embeddings.
    model.enable_input_require_grads()
    if is_dry(path_name) or is_cuda(path_name):
        return count_checkpointed_layers(model)
    from torch_xla.utils.checkpoint import checkpoint as xla_checkpoint

    return use_xla_checkpointing(model, partial(xla_checkpoint, use_reentrant=True))


def count_checkpointed_layers(model: Any) -> int:
    count = sum(1 for module in model.modules() if hasattr(module, "_gradient_checkpointing_func"))
    if count == 0:
        raise StepError("no gradient-checkpointed layers found; transformers changed how it checkpoints")
    return count


def apply_lora(model: Any) -> Any:
    from peft import LoraConfig, get_peft_model

    config = LoraConfig(
        r=LORA_RANK, lora_alpha=LORA_ALPHA, target_modules="all-linear", task_type="CAUSAL_LM"
    )
    return get_peft_model(model, config)


def init_xla_cache(state: dict[str, Any]) -> None:
    """Persistent compile cache, so a killed session does not repeat its compiles. Failure is not fatal."""
    try:
        import torch_xla.runtime as xr

        xr.initialize_cache(str(OUT / "xla_cache"), readonly=False)
    except Exception as error:  # recorded in the worker result; the run goes on without the cache
        traceback.print_exc()
        state["cache_error"] = tail(str(error))


def load_model(path_name: str, state: dict[str, Any]) -> None:
    state["spmd"] = is_spmd(path_name)
    if is_dry(path_name):
        import torch

        state.update(chips=1, batch_size=DRY_RUN_BATCH, device=torch.device("cpu"), xm=CpuXla())
        model = tiny_model()
    elif is_cuda(path_name):
        import torch

        if not torch.cuda.is_available():
            raise StepError("torch.cuda.is_available() is False in the worker")
        if is_cuda2(path_name):
            init_gloo(state)
        state.setdefault("rank", 0)
        world = CUDA2_WORLD if is_cuda2(path_name) else 1
        state.update(
            world=world,
            chips=world,
            batch_size=CUDA_BATCH * world,
            device=torch.device("cuda:0"),
            xm=CudaXla(),
        )
        model = load_causal_lm(HF_REPO, torch.float16)
    else:
        import torch_xla.core.xla_model as xm

        init_xla_cache(state)
        if state["spmd"]:
            setup_spmd(state)
        else:
            state.update(chips=1, batch_size=SINGLE_CHIP_BATCH)
        model = load_causal_lm(HF_REPO)
        state.update(device=xm.xla_device(), xm=xm)
    state["checkpointed_layers"] = enable_checkpointing(model, path_name)
    state["checkpoint_fn"] = loss_checkpoint_fn(path_name)
    if uses_lora(path_name):
        model = apply_lora(model)
    model.to(state["device"])
    sync_params(state, trainable_params(model))
    if state["spmd"]:
        state["sharded_params"] = shard_params(model, state["mesh"], state["chips"], state["xs"])
    if is_cuda(path_name):
        check_trainable_fp32(model)
        import torch

        state["scaler"] = torch.amp.GradScaler("cuda")
    state["model"] = model


def check_trainable_fp32(model: Any) -> None:
    """fp16 training keeps adapter weights in fp32; a half-precision trainable weight is a silent bug."""
    import torch

    for name, param in model.named_parameters():
        if param.requires_grad and param.dtype != torch.float32:
            raise StepError(f"trainable parameter {name} is {param.dtype}, not float32")


def loss_checkpoint_fn(path_name: str) -> Any:
    """Recompute function for the chunked loss: torch_xla's on TPU (see use_xla_checkpointing)."""
    if is_dry(path_name) or is_cuda(path_name):
        from torch.utils.checkpoint import checkpoint

        return partial(checkpoint, use_reentrant=False)
    from torch_xla.utils.checkpoint import checkpoint as xla_checkpoint

    return partial(xla_checkpoint, use_reentrant=True)


def output_parts(model: Any) -> tuple[Any, Any]:
    """(backbone, lm_head) of a causal LM, looking through a peft wrapper."""
    inner = model.get_base_model() if hasattr(model, "get_base_model") else model
    return inner.model, inner.get_output_embeddings()


def causal_lm_loss(state: dict[str, Any], batch: dict[str, Any]) -> Any:
    """Mean next-token loss over labelled tokens, with logits built LOSS_CHUNK positions at a time.

    Full logits for 8192 tokens x a 248k vocabulary are about 16 GB in fp32 per two sequences, more than a
    TPU v5e chip holds. Each chunk is recomputed in backward, so only one chunk of logits is alive at once.
    """
    import torch
    import torch.nn.functional as functional

    backbone, head = output_parts(state["model"])
    hidden = backbone(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"]).last_hidden_state
    hidden, labels = hidden[:, :-1], batch["labels"][:, 1:]

    def chunk_loss(chunk_hidden: Any, chunk_labels: Any) -> Any:
        logits = head(chunk_hidden).float()
        return functional.cross_entropy(
            logits.reshape(-1, logits.size(-1)),
            chunk_labels.reshape(-1),
            ignore_index=IGNORE_INDEX,
            reduction="sum",
        )

    recompute = state["checkpoint_fn"] if torch.is_grad_enabled() else (lambda fn, *args: fn(*args))
    total = hidden.new_zeros((), dtype=torch.float32)
    for start in range(0, hidden.size(1), LOSS_CHUNK):
        end = start + LOSS_CHUNK
        total = total + recompute(chunk_loss, hidden[:, start:end], labels[:, start:end])
    return total / (labels != IGNORE_INDEX).sum().clamp(min=1)


def next_batch(
    state: dict[str, Any], examples: list[dict[str, Any]], bucket: int, indices: list[int], pad_id: int
) -> tuple[dict[str, Any], int]:
    import torch

    own = indices[state.get("rank", 0) :: world_size(state)]  # this rank's share of the global batch
    picked = [examples[index] for index in own]
    columns: dict[str, list[list[int]]] = {"input_ids": [], "labels": [], "attention_mask": []}
    for example in picked:
        gap = bucket - len(example["input_ids"])
        columns["input_ids"].append(example["input_ids"] + [pad_id] * gap)
        columns["labels"].append(example["labels"] + [IGNORE_INDEX] * gap)
        columns["attention_mask"].append([1] * len(example["input_ids"]) + [0] * gap)
    batch = {key: torch.tensor(value, dtype=torch.long).to(state["device"]) for key, value in columns.items()}
    if state["spmd"]:
        for tensor in batch.values():
            state["xs"].mark_sharding(tensor, state["mesh"], ("fsdp", None))
    return batch, sum(len(example["input_ids"]) for example in picked)


def train_step(state: dict[str, Any], optimizer: Any, batch: dict[str, Any], lr: float, where: str) -> float:
    """One forward, backward and optimizer step, shared by probe and training so both compile one graph.

    A non-finite loss or gradient skips the update, drops the gradients and returns a non-finite value;
    the caller decides whether that is fatal.
    """
    xm, scaler = state["xm"], state.get("scaler")
    loss = forward_loss(state, batch)
    if scaler is None:
        loss.backward()
    else:
        require_shared_masters(optimizer)
        scaler.scale(loss).backward()
    # before unscale: an inf or nan on one rank then reaches every rank, so all of them skip together
    average_grads(state, optimizer.params)
    if scaler is not None:
        scaler.unscale_(optimizer.optimizer)  # the norm and the update must see unscaled gradients
    norm = optimizer.grad_norm()
    xm.mark_step()
    value = mean_across(state, [float(loss.item())])[0]
    grad_norm = float(norm.item())
    if not (math.isfinite(value) and math.isfinite(grad_norm)):
        log(f"non-finite loss {value} or gradient norm {grad_norm} at {where}: update skipped")
        optimizer.drop_grads()
        if scaler is not None:
            if math.isfinite(value):
                scaler.update()  # a finite loss with a bad gradient: the scale shrinks
            else:
                scaler.update(scaler.get_scale())  # a non-finite loss says nothing about the scale: keep it
            state["scaler_scale"] = scaler.get_scale()
        xm.mark_step()
        return value if math.isfinite(grad_norm) else math.nan
    optimizer.step(lr)  # never scaler.step: MasterAdamW clips and updates the unscaled gradients
    if scaler is not None:
        scaler.update()
        state["scaler_scale"] = scaler.get_scale()
    xm.mark_step()
    return value


def require_shared_masters(optimizer: Any) -> None:
    """The fp16 scaler unscales the optimizer's own tensors; a separate fp32 master would miss that."""
    if any(master is not param for param, master in zip(optimizer.params, optimizer.masters, strict=True)):
        raise StepError("fp16 training needs fp32 trainable parameters that are their own masters")


def forward_loss(state: dict[str, Any], batch: dict[str, Any]) -> Any:
    """The causal loss; on the fp16 CUDA path it runs under autocast, everywhere else it is plain."""
    if state.get("scaler") is None:
        return causal_lm_loss(state, batch)
    import torch

    with torch.autocast("cuda", dtype=torch.float16):
        return causal_lm_loss(state, batch)


def probe_bucket(
    state: dict[str, Any], optimizer: Any, examples: list[dict[str, Any]], bucket: int, indices: list[int]
) -> tuple[list[float], int]:
    """(seconds of each probe round, skipped attempts). Each round times only its successful attempt."""
    batch, _ = next_batch(state, examples, bucket, indices, read_meta()["pad_id"])
    rounds: list[float] = []
    skipped = 0
    for _ in range(PROBE_ROUNDS):
        _, seconds, round_skips = probe_round(state, optimizer, batch, f"probe bucket {bucket}")
        rounds.append(seconds)
        skipped += round_skips
    log(f"probe bucket {bucket}: rounds {rounds}, skipped {skipped}")
    return rounds, skipped


def probe_round(
    state: dict[str, Any], optimizer: Any, batch: dict[str, Any], where: str
) -> tuple[float, float, int]:
    """(loss, seconds of the successful attempt, skipped attempts). On the fp16 CUDA path a skipped step
    (the loss scale is still searching) is retried."""
    attempts = CUDA_MAX_BAD_STEPS if is_cuda(state.get("path", "")) else 1
    value, seconds, skipped = math.nan, 0.0, 0
    for _ in range(attempts):
        begun = time.perf_counter()
        value = train_step(state, optimizer, batch, PROBE_LR, where)
        seconds = round(time.perf_counter() - begun, 2)
        if math.isfinite(value):
            break
        skipped += 1
    check_finite(value, where)
    return value, seconds, skipped


def release_probe_bucket(state: dict[str, Any], optimizer: Any) -> None:
    """Drops a failed bucket's gradients; on the CUDA path also returns its cached blocks to the device."""
    optimizer.drop_grads()
    if state.get("scaler") is not None:  # a half-finished unscale_ must not leak into the next optimizer
        state["scaler"].update(state["scaler"].get_scale())
    if is_cuda(state.get("path", "")):
        import torch

        torch.cuda.empty_cache()


def probe(state: dict[str, Any], metrics: dict[str, Any], checkpoint_result: Callable[[], None]) -> None:
    """Compiles bucket shapes shortest first at a near-zero learning rate, so OOM surfaces early.

    Stops early when the next bucket's estimated compile would not fit the probe or training time.
    """
    started = time.time()
    probe_end = min(started + PROBE_BUDGET_S, train_deadline(state["path"], started, state["deadline"]))
    examples = load_rows(TRAIN_FILE)
    lengths = [len(example["input_ids"]) for example in examples]
    optimizer = make_optimizer(state, PROBE_LR)
    state["model"].train()
    batches = probe_batches(lengths, state["batch_size"])
    done: list[tuple[int, float]] = []
    metrics.update(probe={}, dropped_buckets=[])
    for position, (bucket, indices) in enumerate(batches):
        # cuda2 probes every bucket: a time-dependent bucket set would change the resume signature
        if not is_cuda2(state["path"]) and not next_probe_fits(done, bucket, probe_end - time.time()):
            metrics["dropped_buckets"] = [dropped for dropped, _ in batches[position:]]
            log(f"probe stopped before bucket {bucket}: its compile would not fit the time left")
            break
        failed = False
        try:
            rounds, skipped = probe_bucket(state, optimizer, examples, bucket, indices)
            rounds = from_rank0(
                state, rounds
            )  # one set of timings for both ranks: the steady step time is shared
        except Exception as error:  # this bucket and longer ones are dropped; the coverage gate decides
            if is_cuda2(state["path"]):
                metrics["probe_error"] = {"bucket": bucket, "error": tail(str(error))}
                raise  # one rank dropping a bucket alone would leave the other waiting in a collective
            traceback.print_exc()
            metrics["probe_error"] = {"bucket": bucket, "error": tail(str(error))}
            metrics["dropped_buckets"] = [dropped for dropped, _ in batches[position:]]
            failed = True
        if failed:  # after the except block, so the failed step's tensors are no longer referenced
            release_probe_bucket(state, optimizer)
            break
        done.append((bucket, rounds[0]))
        entry: dict[str, Any] = {
            "rounds_s": rounds,
            "compile_s": round(max(0.0, rounds[0] - rounds[-1]), 2),
            "steady_s": rounds[-1],
        }
        if is_cuda(state["path"]):
            entry["skipped_attempts"] = skipped
        metrics["probe"][str(bucket)] = entry
        checkpoint_result()
        if is_cuda(state["path"]):
            import torch

            torch.cuda.empty_cache()  # T4 has 16 GB: release the previous bucket's allocator blocks
    state["active_buckets"] = [bucket for bucket, _ in done]
    del optimizer
    gc.collect()
    check_probe_coverage(lengths, state["active_buckets"], metrics)


def check_probe_coverage(lengths: list[int], active: list[int], metrics: dict[str, Any]) -> None:
    """Fails the probe stage, so the next path is tried, when too few examples keep a probed bucket."""
    share = kept_share(lengths, active)
    metrics["kept_share"] = round(share, 4)
    if not active or share < MIN_KEPT_SHARE:
        raise StepError(
            f"probed buckets {active} keep {share:.1%} of training examples; "
            f"{MIN_KEPT_SHARE:.0%} needed. dropped: {metrics.get('dropped_buckets')}, "
            f"probe error: {metrics.get('probe_error')}"
        )


def mean_val_loss(state: dict[str, Any]) -> float:
    import torch

    examples, _ = within_buckets(load_rows(VAL_FILE), state["active_buckets"])
    lengths = [len(example["input_ids"]) for example in examples]
    pad_id = read_meta()["pad_id"]
    model, xm = state["model"], state["xm"]
    batches = build_batches(lengths, state["batch_size"], SEED, 0)
    if not batches:
        raise StepError("no validation example falls in a probed bucket")
    losses: list[float] = []
    model.eval()
    try:
        with torch.no_grad():
            for bucket, indices in batches:
                batch, _ = next_batch(state, examples, bucket, indices, pad_id)
                value = mean_across(state, [float(forward_loss(state, batch).item())])[0]
                xm.mark_step()
                check_finite(value, "validation")
                losses.append(value)
    finally:
        model.train()
    return sum(losses) / len(losses)


def evaluate(state: dict[str, Any], metrics: dict[str, Any], key: str) -> None:
    metrics[key] = round(mean_val_loss(state), 4)


def epoch_batches(
    lengths: list[int], batch_size: int, epochs: int = EPOCHS
) -> Iterator[tuple[int, int, list[int]]]:
    for epoch in range(epochs):
        for bucket, indices in build_batches(lengths, batch_size, SEED, epoch):
            yield epoch, bucket, indices


def write_partial(model: Any) -> None:
    """Writes weights so far to PARTIAL_TMP, then swaps it in as PARTIAL, so a kill leaves no half write."""
    state_dict = {name: tensor.detach().cpu() for name, tensor in model.state_dict().items()}
    shutil.rmtree(PARTIAL_TMP, ignore_errors=True)
    if hasattr(model, "merge_and_unload"):
        model.save_pretrained(PARTIAL_TMP, state_dict=state_dict)
    else:
        model.save_pretrained(PARTIAL_TMP, state_dict=state_dict, safe_serialization=True)
    shutil.rmtree(PARTIAL, ignore_errors=True)
    PARTIAL_TMP.rename(PARTIAL)


def save_partial(state: dict[str, Any], metrics: dict[str, Any], step: int) -> None:
    if state.get("rank", 0) != 0:  # only rank 0 writes files
        return
    try:
        write_partial(state["model"])
    except Exception as error:  # recorded in metrics; a failed partial save never stops training
        traceback.print_exc()
        metrics.setdefault("partial_errors", []).append(f"step {step}: {tail(str(error))}")
        return
    metrics["partial_saved_at_step"] = step
    metrics["partial_kind"] = "adapter" if hasattr(state["model"], "merge_and_unload") else "full_weights"


def loss_point(step: int, window: list[float], lr: float) -> dict[str, float]:
    return {"step": step, "loss": round(sum(window) / len(window), 4), "lr": lr}


# ---- cuda2 resume: a session that runs out of time saves what it needs to continue in the next one ----


def save_resume(
    state: dict[str, Any], optimizer: Any, consumed: int, metrics: dict[str, Any], finished: bool = False
) -> None:
    """Writes what a later session needs to continue this run (rank 0 only), via a temp file."""
    import torch

    if state.get("rank", 0) != 0:
        return
    RESUME_DIR.mkdir(parents=True, exist_ok=True)
    trainable = [(name, param) for name, param in state["model"].named_parameters() if param.requires_grad]
    payload = {
        "version": RESUME_VERSION,
        "signature": state["signature"],
        "opt_step": state["progress"]["opt_step"],
        "consumed": consumed,
        "total": state["total_steps"],
        "params": {name: param.detach().float().cpu() for name, param in trainable},
        "optimizer": optimizer.optimizer.state_dict(),
        "started": optimizer.started,
        "scaler": state["scaler"].state_dict(),
        "metrics": {key: metrics[key] for key in RESUME_METRICS if key in metrics},
        "loss_curve": state["record"]["curve"],
        "finished": finished,
    }
    temp = RESUME_DIR / "state.pt.tmp"
    torch.save(payload, temp)
    os.replace(temp, RESUME_FILE)


def periodic_resume(state: dict[str, Any], optimizer: Any, consumed: int, metrics: dict[str, Any]) -> None:
    """A failed periodic save is recorded and training goes on; the next save comes one interval later."""
    try:
        save_resume(state, optimizer, consumed, metrics)
    except Exception as error:  # recorded in metrics; a failed periodic save never stops training
        traceback.print_exc()
        metrics.setdefault("resume_errors", []).append(
            f"step {state['progress']['opt_step']}: {tail(str(error))}"
        )


def close_cuda2_session(
    state: dict[str, Any], optimizer: Any, metrics: dict[str, Any], stream_len: int, total: int
) -> None:
    """Saves the resume state when the session ends. A session that stopped short is paused, not failed."""
    progress = state["progress"]
    finished = progress["consumed"] >= stream_len or progress["opt_step"] >= total
    error: Exception | None = None
    try:
        save_resume(state, optimizer, progress["consumed"], metrics, finished=finished)
    except Exception as failure:  # re-raised below, after rank 0's outcome reached every rank
        error = failure
    saved = from_rank0(state, [0.0 if error is not None else 1.0])[0] > 0.5
    if error is not None:
        raise error
    if not saved:
        raise StepError("rank 0 could not save the resume state")
    metrics["paused"] = not finished


def load_resume(path: Path) -> dict[str, Any]:
    """Reads a resume state with weights_only, so only plain data and tensors can be unpickled."""
    import torch

    return torch.load(path, map_location="cpu", weights_only=True)


def check_resume(saved: dict[str, Any], signature: str) -> None:
    if saved.get("version") != RESUME_VERSION:
        raise StepError(f"resume state version {saved.get('version')!r} is not version {RESUME_VERSION}")
    if saved.get("signature") != signature:
        raise StepError(
            f"resume state signature {saved.get('signature')} does not match this run's {signature}"
        )


def restore_params(model: Any, saved: dict[str, Any]) -> None:
    import torch

    current = {name: param for name, param in model.named_parameters() if param.requires_grad}
    missing, extra = sorted(set(current) - set(saved)), sorted(set(saved) - set(current))
    if missing or extra:
        raise StepError(f"resume state parameters differ: missing {missing}, extra {extra}")
    with torch.no_grad():
        for name, param in current.items():
            param.copy_(saved[name])


def restore_optimizer(optimizer: Any, saved: dict[str, Any]) -> None:
    """load_state_dict casts every state tensor to its parameter's device."""
    optimizer.optimizer.load_state_dict(saved["optimizer"])
    optimizer.started = saved["started"]


def check_ranks_agree(state: dict[str, Any]) -> None:
    """Both ranks must resume at the same optimizer step and batch, or they would train different data."""
    progress = state["progress"]
    mine = [float(progress["opt_step"]), float(progress["consumed"])]
    if agree(state, from_rank0(state, mine) != mine):
        raise StepError(f"ranks resume at different positions; this rank is at {mine}")


def apply_resume(state: dict[str, Any], metrics: dict[str, Any]) -> bool:
    """Restores an earlier session's state on this rank. True when that session had finished the epoch."""
    saved = state.get("resume_state")
    if saved is None:
        return False
    check_resume(saved, state["signature"])
    restore_params(state["model"], saved["params"])
    state["progress"].update(opt_step=saved["opt_step"], consumed=saved["consumed"])
    state["record"]["curve"] = list(saved["loss_curve"])
    state["scaler"].load_state_dict(saved["scaler"])
    state["scaler_scale"] = state["scaler"].get_scale()
    metrics.update({key: saved["metrics"][key] for key in RESUME_METRICS})
    metrics["resumed_from_step"] = saved["opt_step"]
    sync_params(state, trainable_params(state["model"]))
    check_ranks_agree(state)
    return bool(saved["finished"])


def check_session_fits(fits: int, total: int, opt_step: int) -> None:
    """A cuda2 session must fit a useful share of what is left; a shorter one is not worth its load time."""
    needed = min(total - opt_step, MIN_SESSION_FRACTION * total)
    if fits < needed:
        raise StepError(f"only {fits} steps fit in the time left; at least {needed:.0f} are required")


def run_training(
    state: dict[str, Any],
    examples: list[dict[str, Any]],
    total: int,
    train_end: float,
    metrics: dict[str, Any],
    record: dict[str, Any],
) -> None:
    """Runs optimizer steps until total, the deadline, or MAX_BAD_STEPS non-finite losses in a row.

    Progress is written to state["progress"] and record as it goes, so a failure keeps what was trained.
    """
    path_name, progress = state["path"], state["progress"]
    lengths = [len(example["input_ids"]) for example in examples]
    pad_id = read_meta()["pad_id"]
    peak = LEARNING_RATE[path_name]
    optimizer = make_optimizer(state, peak)
    if state.get("resume_state") is not None:
        restore_optimizer(optimizer, state.pop("resume_state"))
    cuda2 = is_cuda2(path_name)
    batches = list(epoch_batches(lengths, state["batch_size"], epochs_for(path_name)))
    last_partial, last_resume = time.time(), time.time()
    step_tokens, window, bad_streak = 0, [], 0
    step_started = time.perf_counter()
    for index, (_epoch, bucket, indices) in enumerate(batches):
        if progress["opt_step"] >= total:
            break
        if index < progress["consumed"]:  # trained in an earlier session: skipped without building tensors
            continue
        progress["consumed"] = index + 1
        batch, real = next_batch(state, examples, bucket, indices, pad_id)
        opt_step = progress["opt_step"]
        value = train_step(state, optimizer, batch, lr_at(opt_step, total, peak), f"step {opt_step + 1}")
        if not math.isfinite(value):
            bad_streak += 1
            metrics["skipped_steps"] = metrics.get("skipped_steps", 0) + 1
            if bad_streak >= (CUDA_MAX_BAD_STEPS if is_cuda(path_name) else MAX_BAD_STEPS):
                raise StepError(f"{bad_streak} non-finite losses in a row, last at step {opt_step + 1}")
        else:
            bad_streak = 0
            window.append(value)
            progress["opt_step"] = opt_step = opt_step + 1
            step_tokens += real
            now = time.perf_counter()
            record["times"].append(now - step_started)
            record["tokens"].append(step_tokens)
            step_started, step_tokens = now, 0
            if opt_step % LOSS_LOG_EVERY == 0:
                record["curve"].append(loss_point(opt_step, window, lr_at(opt_step, total, peak)))
                log(f"step {opt_step}/{total} loss {record['curve'][-1]['loss']:.4f}")
                window = []
        if agree(state, time.time() > train_end):  # every rank stops at the same step, skipped ones too
            record["stopped"] = True
            log("train deadline reached; stopping early")
            break
        if not cuda2 and time.time() - last_partial >= PARTIAL_EVERY_S:  # cuda2 resume state replaces it
            save_partial(state, metrics, progress["opt_step"])
            last_partial = time.time()
        if cuda2 and agree(state, time.time() - last_resume >= RESUME_EVERY_S):
            periodic_resume(state, optimizer, progress["consumed"], metrics)
            last_resume = time.time()
    if cuda2:
        close_cuda2_session(state, optimizer, metrics, len(batches), total)


def training_metrics(
    state: dict[str, Any], record: dict[str, Any], total: int, epoch_len: int
) -> dict[str, Any]:
    median, tokens_per_s = throughput(record["times"], record["tokens"])
    opt_step = state["progress"]["opt_step"]
    metrics = {
        "optimizer_steps_done": opt_step,
        "total_optimizer_steps": total,
        "epochs_completed": round(opt_step / epoch_len, 3),
        "stopped_by_budget": record["stopped"],
        "loss_curve": record["curve"],
        "median_step_s": median,
        "tokens_per_s": tokens_per_s,
        "batch_size": state["batch_size"],
        "grad_accum": GRAD_ACCUM,
        "learning_rate": LEARNING_RATE[state["path"]],
        "chips": state["chips"],
        "checkpointed_layers": state["checkpointed_layers"],
        "sharded_params": state.get("sharded_params"),
    }
    if state.get("scaler") is not None:  # fp16 path only: where the loss scale ended
        metrics["loss_scale"] = state.get("scaler_scale")
    return metrics


def train(state: dict[str, Any], metrics: dict[str, Any]) -> None:
    path_name = state["path"]
    cuda2 = is_cuda2(path_name)
    all_examples = load_rows(TRAIN_FILE)
    examples, dropped = within_buckets(all_examples, state["active_buckets"])
    metrics.update(examples_used=len(examples), examples_dropped=dropped, skipped_steps=0)
    lengths = [len(example["input_ids"]) for example in examples]
    epoch_buckets = [bucket for bucket, _ in build_batches(lengths, state["batch_size"], SEED, 0)]
    if not epoch_buckets:
        raise StepError("no training example falls in a probed bucket")
    steady = {int(bucket): entry["steady_s"] for bucket, entry in metrics["probe"].items()}
    epochs = epochs_for(path_name)
    full = len(epoch_buckets) * epochs
    train_end = from_rank0(state, [train_deadline(path_name, time.time(), state["deadline"])])[0]
    fits, mean_step = plan_steps(epoch_buckets, steady, train_end - time.time(), epochs)
    fits = int(from_rank0(state, [float(fits)])[0])
    mean_step = from_rank0(state, [mean_step])[0]
    total = full if cuda2 else fits  # cuda2: the schedule spans the whole epoch, however much fits now
    metrics.update(planned_steps=total, full_steps=full, mean_step_s_estimate=round(mean_step, 3))
    record: dict[str, Any] = {"curve": [], "times": [], "tokens": [], "stopped": False}
    state.update(progress={"opt_step": 0, "consumed": 0}, record=record, total_steps=total)
    if cuda2:
        lengths_all = [len(example["input_ids"]) for example in all_examples]
        peak = LEARNING_RATE[path_name]
        state["signature"] = training_signature(
            lengths_all, state["batch_size"], state["active_buckets"], epochs, peak, total
        )
        saved = state.get("resume_state")
        if saved is not None:
            check_resume(saved, state["signature"])
        if saved is None or not saved["finished"]:
            check_session_fits(fits, total, saved["opt_step"] if saved is not None else 0)
        finished = apply_resume(state, metrics)
    else:
        finished = False
        if not is_dry(path_name) and total < MIN_EPOCH_FRACTION * len(epoch_buckets):
            raise StepError(
                f"only {total} of {full} steps fit in the time left; "
                f"at least {MIN_EPOCH_FRACTION} of one epoch ({len(epoch_buckets)} batches) is required"
            )
    try:
        if not finished:
            run_training(state, examples, total, train_end, metrics, record)
    finally:  # what was trained so far is recorded even when a later step failed
        metrics.update(training_metrics(state, record, total, len(epoch_buckets)))


def peak_hbm(state: dict[str, Any], metrics: dict[str, Any]) -> None:
    if state["spmd"]:
        metrics["hbm_device0"] = "unavailable in SPMD mode"
        return
    info = state["xm"].get_memory_info(state["device"])
    metrics["hbm_device0"] = {
        key: info[key] for key in ("bytes_used", "bytes_limit", "peak_bytes_used") if key in info
    }
    if not metrics["hbm_device0"]:
        raise StepError(f"memory info had no usable keys: {sorted(info)}")


def save(state: dict[str, Any], metrics: dict[str, Any]) -> None:
    import torch
    from huggingface_hub import snapshot_download

    model = state["model"].to("cpu")  # CPU first, so the merge arithmetic runs on the host
    if hasattr(model, "merge_and_unload"):
        # fp32 merge, then one rounding to bf16: the LoRA deltas are not rounded twice
        model = model.float().merge_and_unload().to(torch.bfloat16)
    CKPT.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(CKPT, safe_serialization=True)
    # The original files: re-saving renames the tokenizer class to one llama.cpp's transformers cannot load.
    snapshot_download(HF_REPO, allow_patterns=list(TOKENIZER_FILES), local_dir=CKPT)
    metrics["ckpt_gb"] = dir_size_gb(CKPT)
    metrics["ckpt_kind"] = "merged_full_weights"
    if metrics["ckpt_gb"] > MAX_CKPT_GB:
        raise StepError(f"checkpoint is {metrics['ckpt_gb']} GB, over the {MAX_CKPT_GB} GB limit")
    shutil.rmtree(PARTIAL, ignore_errors=True)  # the final checkpoint supersedes the partial one


def eval_before(state: dict[str, Any], metrics: dict[str, Any]) -> None:
    """Validation loss before training. A cuda2 run with a resume state reuses the value recorded then."""
    found = find_resume() if is_cuda2(state["path"]) else None
    if found is None:
        evaluate(state, metrics, "val_loss_before")
        return
    state["resume_state"] = load_resume(found)  # checked against this run's signature in train()
    metrics["val_loss_before"] = state["resume_state"]["metrics"]["val_loss_before"]


def train_failed(
    path_name: str,
    state: dict[str, Any],
    result: dict[str, Any],
    step: Callable[[str, Callable[[], Any]], Any],
    save_result: Callable[[], None],
) -> int:
    """A failed train stage. Trained weights survive a later failure, so they are saved when any step ran."""
    if is_cuda2(path_name):  # no merge or save on cuda2: the last periodic resume state stands
        for name in ("eval_after", "save"):
            result["stages"][name] = "failed: not reached"
        save_result()
        return 1
    if state.get("progress", {}).get("opt_step", 0) == 0:
        return 1
    step("eval_after", lambda: evaluate(state, result["metrics"], "val_loss_after"))
    step("save", lambda: save(state, result["metrics"]))
    result["metrics"]["saved_after_train_failure"] = result["stages"]["save"] == "ok"
    save_result()
    return 1


def worker_stages(
    path_name: str,
    state: dict[str, Any],
    result: dict[str, Any],
    step: Callable[[str, Callable[[], Any]], Any],
    save_result: Callable[[], None],
) -> int:
    """Runs the worker's stages in order and returns the exit code."""
    step("load_model", lambda: load_model(path_name, state))
    if "cache_error" in state:
        result["metrics"]["cache_error"] = state["cache_error"]
    if result["stages"]["load_model"] != "ok":
        return 1
    result["metrics"]["batch_size"] = state.get("batch_size")
    step("probe", lambda: probe(state, result["metrics"], save_result))
    if PROBE_ONLY:  # timing run: the probe's numbers and the memory peak are the result, pass or fail
        step("report", lambda: peak_hbm(state, result["metrics"]))
        return 0 if result["stages"]["probe"] == "ok" else 1
    if result["stages"]["probe"] != "ok":
        return 1
    step("eval_before", lambda: eval_before(state, result["metrics"]))
    if is_cuda2(path_name) and result["stages"]["eval_before"] != "ok":
        return 1  # a failed resume check must not let training start over the saved run
    step("train", lambda: train(state, result["metrics"]))
    if result["stages"]["train"] != "ok":
        return train_failed(path_name, state, result, step, save_result)
    if result["metrics"].get("paused"):  # cuda2: the resume state is saved; the next session continues
        for name in ("eval_after", "report", "save"):
            result["stages"][name] = PAUSED_STAGE
        save_result()
        return 0
    step("eval_after", lambda: evaluate(state, result["metrics"], "val_loss_after"))
    step("report", lambda: peak_hbm(state, result["metrics"]))
    if state.get("rank", 0) != 0:  # only rank 0 writes the checkpoint
        return 0
    step("save", lambda: save(state, result["metrics"]))
    return 0


def worker_main(path_name: str) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rank = int(os.environ.get("SFT_RANK", "0"))
    result: dict[str, Any] = {"path": path_name, "stages": {}, "metrics": {}}
    result_file = OUT / f"{worker_stem(path_name, rank)}.json"
    deadline = float(os.environ.get(DEADLINE_ENV, time.time() + SESSION_BUDGET_S))
    state: dict[str, Any] = {"path": path_name, "deadline": deadline}

    def save_result() -> None:
        write_json_atomic(result_file, result)

    def step(name: str, action: Callable[[], Any]) -> Any:
        value = stage(result["stages"], name, action)
        save_result()
        return value

    try:
        return worker_stages(path_name, state, result, step, save_result)
    finally:  # the group is torn down whatever the outcome; its error never replaces the exit code
        destroy_process_group(state, result, save_result)


def verify_target() -> tuple[str, str]:
    """(device, dtype name) for verify. fla rejects CPU tensors, so a GPU kernel verifies on its GPU."""
    return ("cuda", "float16") if ACCEL == "gpu" and not DRY_RUN else ("cpu", "bfloat16")


def verify_main() -> int:
    """Reload the saved checkpoint and generate for each verify prompt. Writes OUT/verify.json."""
    import torch
    from transformers import AutoTokenizer

    prompts = read_meta()["verify"]
    tokenizer = AutoTokenizer.from_pretrained(CKPT)
    device, dtype_name = verify_target()
    model = load_causal_lm(str(CKPT), getattr(torch, dtype_name)).to(device)
    model.eval()
    results = []
    for item in prompts:
        inputs = tokenizer(item["prompt"], return_tensors="pt", add_special_tokens=False).to(device)
        with torch.no_grad():
            output = model.generate(**inputs, max_new_tokens=GENERATE_TOKENS, do_sample=False)
        text = tokenizer.decode(output[0][inputs["input_ids"].shape[1] :], skip_special_tokens=False)
        results.append({"expected_tool": item["expected_tool"], "tool_name": parse_tool_name(text)})
    verdict = {
        "results": results,
        "parsed": sum(result["tool_name"] is not None for result in results),
        "matched": sum(result["tool_name"] == result["expected_tool"] for result in results),
        "total": len(results),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    write_json_atomic(VERIFY_FILE, verdict)
    log(json.dumps(verdict))
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker" and sys.argv[2] in PATHS:
        raise SystemExit(worker_main(sys.argv[2]))
    if sys.argv[1:] == ["--verify"]:
        raise SystemExit(verify_main())
    raise SystemExit(main())
