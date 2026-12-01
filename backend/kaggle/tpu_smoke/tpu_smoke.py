"""Kaggle TPU v5e-8 smoke test: can Qwen/Qwen3.5-2B be fine-tuned on TPU with our synthetic tool-use data?

Runs as a Kaggle script kernel (TPU and internet on, no GPU). Input is the dataset
`finsight-synth-base`. Everything is written to /kaggle/working/tpu_smoke and summary.json holds the
result. Each stage records ok or "failed: <tail>"; a failed stage never aborts the summary.

Paths, tried in order (each runs in its own worker process so a hang or crash cannot take down the run):
  full_fsdp         torch_xla SPMD, full-parameter fine-tune, weights sharded over all chips (preferred)
  lora_single_chip  torch_xla, LoRA r=16 on one chip (fallback when the preferred path does not train)
Worker mode:  tpu_smoke.py --worker <path>     Reload check:  tpu_smoke.py --verify
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

WORK = Path("/kaggle/working")
OUT = WORK / "tpu_smoke"
CKPT = OUT / "ckpt"
DATA_DIR = Path(tempfile.gettempdir()) / "tpu_smoke_data"
SFT_FILE = DATA_DIR / "sft.jsonl"
META_FILE = DATA_DIR / "meta.json"
INPUT_ROOT = Path("/kaggle/input")
SRC_ROOT = Path("/kaggle/src")
HF_REPO = "Qwen/Qwen3.5-2B"
VARIANT = "base"
TAIL_LINES = 20
MAX_EXAMPLES = 512
MAX_LEN = 1024
PAD_MULTIPLE = 128
SEED = 42
TRAIN_STEPS = 50
WARMUP_STEPS = 2
LORA_RANK = 16
LORA_ALPHA = 32
LEARNING_RATE = {"full_fsdp": 1e-5, "lora_single_chip": 2e-4}
BATCH_SIZE = {"full_fsdp": 8, "lora_single_chip": 2}
TRAIN_BUDGET_S = {"full_fsdp": 360, "lora_single_chip": 240}
WORKER_TIMEOUT_S = {"full_fsdp": 780, "lora_single_chip": 600}
VERIFY_TIMEOUT_S = 600
MAX_CKPT_GB = 5.0
GENERATE_TOKENS = 64
IGNORE_INDEX = -100
PATHS = ("full_fsdp", "lora_single_chip")
TRANSFORMERS_SPECS = ("transformers", "git+https://github.com/huggingface/transformers.git")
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
SYSTEM_TEMPLATE = (
    "You are Finsight, a personal finance assistant. Today is {as_of}. "
    "Answer by calling one of the available tools: {names}."
)


class StepError(Exception):
    """A stage failed. The message is the exact failing output tail."""


def log(message: str) -> None:
    print(message, flush=True)


def tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def run(cmd: list[str], env: dict[str, str] | None = None, timeout: int | None = None) -> str:
    log("$ " + " ".join(cmd))
    try:
        result = subprocess.run(
            cmd, env=env, capture_output=True, text=True, check=False, timeout=timeout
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


def find_dataset_root(variant: str = VARIANT, root: Path = INPUT_ROOT) -> Path:
    """The mounted dataset folder whose manifest.json names this variant and that holds train.jsonl."""
    for manifest in sorted(root.rglob("manifest.json")):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(data, dict)
            and data.get("variant") == variant
            and (manifest.parent / "train.jsonl").is_file()
        ):
            return manifest.parent
    raise StepError(f"no dataset under {root} has a manifest.json with variant {variant!r} and a train.jsonl")


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def json_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"


def is_trainable(record: dict[str, Any]) -> bool:
    return (
        record.get("expected_behavior") == "answer"
        and isinstance(record.get("expected_tool"), str)
        and bool(record["expected_tool"])
        and isinstance(record.get("expected_args"), dict)
        and isinstance(record.get("question"), str)
    )


def tool_schemas(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Function schemas inferred from the expected calls: one per tool name, with the argument names seen."""
    seen: dict[str, dict[str, str]] = {}
    for record in records:
        if not is_trainable(record):
            continue
        properties = seen.setdefault(record["expected_tool"], {})
        for key, value in record["expected_args"].items():
            properties.setdefault(key, json_type(value))
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": f"Finsight ledger tool {name}.",
                "parameters": {
                    "type": "object",
                    "properties": {key: {"type": kind} for key, kind in sorted(properties.items())},
                    "required": [],
                },
            },
        }
        for name, properties in sorted(seen.items())
    ]


def build_messages(record: dict[str, Any], tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """system, user, then one assistant message that carries only the expected tool call."""
    names = ", ".join(tool["function"]["name"] for tool in tools)
    return [
        {
            "role": "system",
            "content": SYSTEM_TEMPLATE.format(as_of=record.get("as_of", "unknown"), names=names),
        },
        {"role": "user", "content": record["question"]},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "type": "function",
                    "function": {"name": record["expected_tool"], "arguments": dict(record["expected_args"])},
                }
            ],
        },
    ]


def select_records(
    rows: list[dict[str, Any]], limit: int, seed: int
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Seeded shuffle of the trainable records: (up to limit training records, one held-out record)."""
    usable = [row for row in rows if is_trainable(row)]
    if len(usable) < 2:
        raise StepError(f"need at least 2 trainable records, found {len(usable)}")
    random.Random(seed).shuffle(usable)
    return usable[:limit], usable[limit] if len(usable) > limit else usable[-1]


def render_fallback(messages: list[dict[str, Any]], tools: list[dict[str, Any]], generation: bool) -> str:
    """Hand-written ChatML with a <tool_call> JSON block; used only when the model's own template fails."""
    system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
    system += "\n\nTools (JSON schemas):\n" + "\n".join(json.dumps(tool) for tool in tools)
    parts = [f"<|im_start|>system\n{system}<|im_end|>\n"]
    for message in messages:
        if message["role"] == "system":
            continue
        body = message.get("content", "")
        for call in message.get("tool_calls", []):
            body += "<tool_call>\n" + json.dumps(call["function"], ensure_ascii=False) + "\n</tool_call>"
        parts.append(f"<|im_start|>{message['role']}\n{body}<|im_end|>\n")
    if generation:
        parts.append("<|im_start|>assistant\n")
    return "".join(parts)


def render(
    tokenizer: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]], generation: bool
) -> tuple[str, bool]:
    """(text, used_model_template), thinking off. Falls back to render_fallback if the template raises."""
    try:
        text = tokenizer.apply_chat_template(
            messages, tools=tools, tokenize=False, add_generation_prompt=generation, enable_thinking=False
        )  # fmt: skip
    except Exception as error:  # the fallback is reported through the used_model_template flag
        log(f"chat template failed ({type(error).__name__}); using ChatML fallback")
        return render_fallback(messages, tools, generation), False
    return text, True


def mask_labels(prompt_ids: list[int], full_ids: list[int], max_len: int) -> tuple[list[int], list[int]]:
    """Truncated ids and labels with loss only on tokens after the shared prompt prefix (assistant tokens)."""
    shared = 0
    for left, right in zip(prompt_ids, full_ids, strict=False):
        if left != right:
            break
        shared += 1
    ids = full_ids[:max_len]
    labels = [IGNORE_INDEX] * min(shared, len(ids)) + ids[shared:]
    return ids, labels


def padded_length(lengths: list[int], max_len: int = MAX_LEN, multiple: int = PAD_MULTIPLE) -> int:
    """One static sequence length for every batch, so XLA compiles the graph once."""
    longest = min(max(lengths, default=1), max_len)
    return min(-(-longest // multiple) * multiple, max_len)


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


def summarize_training(losses: list[float], times: list[float], tokens: list[int]) -> dict[str, Any]:
    """Step time, tokens per second (compile-warmup steps excluded) and first/last loss."""
    steady_times, steady_tokens = times[WARMUP_STEPS:], tokens[WARMUP_STEPS:]
    if not steady_times:
        steady_times, steady_tokens = times, tokens
    seconds = sum(steady_times)
    return {
        "steps_done": len(losses),
        "loss_step_1": round(losses[0], 4),
        "loss_last_step": round(losses[-1], 4),
        "first_step_s": round(times[0], 2),
        "median_step_s": round(statistics.median(steady_times), 3),
        "tokens_per_s": round(sum(steady_tokens) / seconds, 1) if seconds > 0 else None,
    }


def assemble_summary(steps: dict[str, str], details: dict[str, Any]) -> dict[str, Any]:
    failed = sorted(name for name, state in steps.items() if state != "ok")
    return {"steps": steps, "failed_stages": failed, "overall": "ok" if not failed else "failed", **details}


def dir_size_gb(path: Path) -> float:
    return round(sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) / 1e9, 3)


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


def env_report(details: dict[str, Any]) -> dict[str, Any]:
    report: dict[str, Any] = {"versions": package_versions()}
    report["tpu_devices"] = {library: device_count(library) for library in ("torch_xla", "jax")}
    details["env"] = report
    if not any(isinstance(count, int) for count in report["tpu_devices"].values()):
        raise StepError(f"no TPU device count from torch_xla or jax: {report['tpu_devices']}")
    return report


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
    return f"installed {missing}" if missing else "present"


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
        info["transformers_used"] = found.split()[0]
        info["torch_after"] = package_versions()["torch"]
        return info
    info["torch_after"] = package_versions()["torch"]
    raise StepError(f"no transformers version loads {HF_REPO}: {info['attempts']}")


def build_sft(details: dict[str, Any]) -> dict[str, Any]:
    from transformers import AutoTokenizer  # imported after install so the new version is used

    root = find_dataset_root()
    rows = load_rows(root / "train.jsonl")
    chosen, held_out = select_records(rows, MAX_EXAMPLES, SEED)
    tools = tool_schemas(rows)
    tokenizer = AutoTokenizer.from_pretrained(HF_REPO)
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    examples, fallback_count, dropped = [], 0, 0
    for record in chosen:
        messages = build_messages(record, tools)
        full_text, used_full = render(tokenizer, messages, tools, generation=False)
        prompt_text, used_prompt = render(tokenizer, messages[:-1], tools, generation=True)
        fallback_count += not (used_full and used_prompt)
        full_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"]
        prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
        ids, labels = mask_labels(prompt_ids, full_ids, MAX_LEN)
        if all(label == IGNORE_INDEX for label in labels):
            dropped += 1
            continue
        examples.append({"input_ids": ids, "labels": labels})
    if not examples:
        raise StepError("no SFT example has assistant tokens inside the length limit")
    held_messages = build_messages(held_out, tools)[:-1]
    held_prompt, _ = render(tokenizer, held_messages, tools, generation=True)
    pad_to = padded_length([len(example["input_ids"]) for example in examples])
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SFT_FILE.write_text("".join(json.dumps(example) + "\n" for example in examples), encoding="utf-8")
    META_FILE.write_text(
        json.dumps(
            {
                "pad_to": pad_to,
                "pad_id": pad_id,
                "held_out_prompt": held_prompt,
                "held_out_tool": held_out["expected_tool"],
            }
        ),
        encoding="utf-8",
    )
    stats = {
        "examples": len(examples),
        "dropped_no_assistant_tokens": dropped,
        "fallback_template_examples": fallback_count,
        "pad_to": pad_to,
        "tools": len(tools),
        "dataset_root": str(root),
    }
    details["sft"] = stats
    return stats


def script_path() -> Path:
    candidate = Path(globals().get("__file__", ""))
    if candidate.is_file():
        return candidate
    for path in sorted(SRC_ROOT.rglob("tpu_smoke.py")):
        return path
    raise StepError("cannot locate tpu_smoke.py to start worker processes")


def run_worker(path_name: str) -> dict[str, Any]:
    """Runs one training path in a child process; returns what it recorded, even after a timeout."""
    result_file = OUT / f"worker_{path_name}.json"
    result_file.unlink(missing_ok=True)
    log_file = OUT / f"worker_{path_name}.log"
    env = {**os.environ, "PJRT_DEVICE": "TPU"}
    problem = None
    with log_file.open("w", encoding="utf-8") as handle:
        try:
            code = subprocess.run(
                [sys.executable, str(script_path()), "--worker", path_name],
                env=env,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=WORKER_TIMEOUT_S[path_name],
                check=False,
            )
            if code.returncode != 0:
                problem = f"worker exit {code.returncode}"
        except subprocess.TimeoutExpired:
            problem = f"worker timed out after {WORKER_TIMEOUT_S[path_name]}s"
    log(tail(log_file.read_text(encoding="utf-8", errors="replace")))
    result = json.loads(result_file.read_text(encoding="utf-8")) if result_file.is_file() else {"stages": {}}
    if problem:
        result["worker_problem"] = problem
    return result


def train_stage_ok(result: dict[str, Any]) -> bool:
    stages = result.get("stages", {})
    return stages.get("load_model") == "ok" and stages.get("train") == "ok"


def verify_stage(details: dict[str, Any]) -> dict[str, Any]:
    env = {**os.environ, "PJRT_DEVICE": "CPU", "JAX_PLATFORMS": "cpu"}
    run([sys.executable, str(script_path()), "--verify"], env=env, timeout=VERIFY_TIMEOUT_S)
    result = json.loads((OUT / "verify.json").read_text(encoding="utf-8"))
    details["reload_check"] = result
    if not result.get("parses_as_tool_call"):
        raise StepError(f"reloaded model output did not parse as a tool call: {result}")
    return result


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    details: dict[str, Any] = {"model": HF_REPO, "attempts": {}}
    stage(steps, "env_report", lambda: env_report(details))
    if stage(steps, "install", lambda: install(details)) is not None:
        if stage(steps, "build_sft", lambda: build_sft(details)) is not None:
            run_paths(steps, details)
            if steps.get("save") == "ok":
                stage(steps, "reload_check", lambda: verify_stage(details))
    summary = assemble_summary(steps, details)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(summary, indent=2))
    return 0 if summary["overall"] == "ok" else 1


def run_paths(steps: dict[str, str], details: dict[str, Any]) -> str | None:
    """Tries each path until one trains. Copies that path's stage results into steps; returns its name."""
    last: dict[str, Any] = {}
    for path_name in PATHS:
        log(f"== path {path_name}")
        last = run_worker(path_name)
        details["attempts"][path_name] = {
            "stages": last.get("stages", {}),
            "metrics": last.get("metrics", {}),
            "worker_problem": last.get("worker_problem"),
        }
        if train_stage_ok(last):
            details["path_used"] = path_name
            break
    else:
        details["path_used"] = None
    for name in ("load_model", "train", "report", "save"):
        steps[name] = last.get("stages", {}).get(name, "failed: not reached")
    return details["path_used"]


# ---- worker process (needs torch_xla, transformers; never imported by the tests) ----


def load_batches(pad_to: int, pad_id: int) -> list[dict[str, Any]]:
    rows = load_rows(SFT_FILE)
    batches = []
    for row in rows:
        gap = pad_to - len(row["input_ids"])
        batches.append(
            {
                "input_ids": row["input_ids"] + [pad_id] * gap,
                "labels": row["labels"] + [IGNORE_INDEX] * gap,
                "attention_mask": [1] * len(row["input_ids"]) + [0] * gap,
            }
        )
    return batches


def make_batch(
    examples: list[dict[str, Any]], step: int, size: int, device: Any
) -> tuple[dict[str, Any], int]:
    import torch

    picked = [examples[(step * size + offset) % len(examples)] for offset in range(size)]
    batch = {
        key: torch.tensor([item[key] for item in picked], dtype=torch.long).to(device) for key in picked[0]
    }
    return batch, sum(sum(item["attention_mask"]) for item in picked)


def shard_params(model: Any, mesh: Any, shards: int, xs: Any) -> int:
    """FSDP-style: shard every 2D+ parameter along its first dimension divisible by the chip count."""
    sharded = 0
    for param in model.parameters():
        if param.ndim < 2:
            continue
        axis = next((index for index, size in enumerate(param.shape) if size % shards == 0), None)
        if axis is None:
            continue
        spec = tuple("fsdp" if index == axis else None for index in range(param.ndim))
        xs.mark_sharding(param, mesh, spec)
        sharded += 1
    return sharded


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


def load_model(path_name: str, state: dict[str, Any]) -> None:
    import torch
    import torch_xla.core.xla_model as xm
    from transformers import AutoModelForCausalLM

    if path_name == "full_fsdp":
        import numpy as np
        import torch_xla.distributed.spmd as xs
        import torch_xla.runtime as xr

        xr.use_spmd()
        chips = xr.global_runtime_device_count()
        state["mesh"] = xs.Mesh(np.arange(chips), (chips,), ("fsdp",))
        state["chips"], state["xs"] = chips, xs
    try:
        model = AutoModelForCausalLM.from_pretrained(HF_REPO, dtype=torch.bfloat16)
    except TypeError:  # older transformers name the argument torch_dtype
        model = AutoModelForCausalLM.from_pretrained(HF_REPO, torch_dtype=torch.bfloat16)
    model.config.use_cache = False
    # Recompute activations in backward: otherwise every layer keeps its attention scores and HBM runs out.
    from torch_xla.utils.checkpoint import checkpoint as xla_checkpoint

    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": True})
    # Reentrant checkpointing only gives gradients if the layer inputs need them; LoRA freezes the embeddings.
    model.enable_input_require_grads()
    state["checkpointed_layers"] = use_xla_checkpointing(
        model, functools.partial(xla_checkpoint, use_reentrant=True)
    )
    if path_name == "lora_single_chip":
        from peft import LoraConfig, get_peft_model

        config = LoraConfig(
            r=LORA_RANK, lora_alpha=LORA_ALPHA, target_modules="all-linear", task_type="CAUSAL_LM"
        )
        model = get_peft_model(model, config)
    state["device"] = xm.xla_device()
    model.to(state["device"])
    if path_name == "full_fsdp":
        state["sharded_params"] = shard_params(model, state["mesh"], state["chips"], state["xs"])
    state["model"], state["xm"] = model, xm


def train(path_name: str, state: dict[str, Any], metrics: dict[str, Any]) -> None:
    import torch

    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    examples = load_batches(meta["pad_to"], meta["pad_id"])
    model, xm, device = state["model"], state["xm"], state["device"]
    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad], lr=LEARNING_RATE[path_name]
    )
    model.train()
    losses, times, tokens = [], [], []
    started = time.perf_counter()
    for step in range(TRAIN_STEPS):
        begun = time.perf_counter()
        batch, real_tokens = make_batch(examples, step, BATCH_SIZE[path_name], device)
        if path_name == "full_fsdp":
            for tensor in batch.values():
                state["xs"].mark_sharding(tensor, state["mesh"], ("fsdp", None))
        loss = model(**batch).loss
        loss.backward()
        optimizer.step()
        optimizer.zero_grad(set_to_none=True)
        xm.mark_step()
        value = float(loss.item())
        if value != value or value in (float("inf"), float("-inf")):
            raise StepError(f"loss is not finite at step {step + 1}")
        losses.append(value)
        times.append(time.perf_counter() - begun)
        tokens.append(real_tokens)
        log(f"step {step + 1}/{TRAIN_STEPS} loss {value:.4f} {times[-1]:.2f}s")
        if time.perf_counter() - started > TRAIN_BUDGET_S[path_name]:
            log("train budget reached; stopping early")
            break
    metrics.update(summarize_training(losses, times, tokens))
    metrics["batch_size"], metrics["pad_to"] = BATCH_SIZE[path_name], meta["pad_to"]
    metrics["learning_rate"] = LEARNING_RATE[path_name]
    metrics["sharded_params"] = state.get("sharded_params")
    metrics["chips"] = state.get("chips", 1)
    metrics["checkpointed_layers"] = state.get("checkpointed_layers")


def peak_hbm(state: dict[str, Any], metrics: dict[str, Any]) -> None:
    info = state["xm"].get_memory_info(state["device"])
    metrics["hbm_device0"] = {
        key: info[key] for key in ("bytes_used", "bytes_limit", "peak_bytes_used") if key in info
    }
    if not metrics["hbm_device0"]:
        raise StepError(f"memory info had no usable keys: {sorted(info)}")


def save(path_name: str, state: dict[str, Any], metrics: dict[str, Any]) -> None:
    from transformers import AutoTokenizer

    CKPT.mkdir(parents=True, exist_ok=True)
    model = state["model"].to("cpu")
    model.save_pretrained(CKPT)
    AutoTokenizer.from_pretrained(HF_REPO).save_pretrained(CKPT)
    metrics["ckpt_gb"] = dir_size_gb(CKPT)
    metrics["ckpt_kind"] = "lora_adapter" if path_name == "lora_single_chip" else "full_weights"
    if metrics["ckpt_gb"] > MAX_CKPT_GB:
        raise StepError(f"checkpoint is {metrics['ckpt_gb']} GB, over the {MAX_CKPT_GB} GB limit")


def worker_main(path_name: str) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"path": path_name, "stages": {}, "metrics": {}}
    result_file = OUT / f"worker_{path_name}.json"
    state: dict[str, Any] = {}

    def step(name: str, action: Callable[[], Any]) -> Any:
        value = stage(result["stages"], name, action)
        result_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return value

    step("load_model", lambda: load_model(path_name, state))
    if result["stages"]["load_model"] != "ok":
        return 1
    step("train", lambda: train(path_name, state, result["metrics"]))
    if result["stages"]["train"] != "ok":
        return 1
    step("report", lambda: peak_hbm(state, result["metrics"]))
    step("save", lambda: save(path_name, state, result["metrics"]))
    return 0


def verify_main() -> int:
    """Reload the saved checkpoint on CPU and generate once for the held-out prompt. Prints only a verdict."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    tokenizer = AutoTokenizer.from_pretrained(CKPT)
    if (CKPT / "adapter_config.json").is_file():
        from peft import PeftModel

        base = AutoModelForCausalLM.from_pretrained(HF_REPO, dtype=torch.bfloat16)
        model = PeftModel.from_pretrained(base, CKPT)
    else:
        model = AutoModelForCausalLM.from_pretrained(CKPT, dtype=torch.bfloat16)
    inputs = tokenizer(meta["held_out_prompt"], return_tensors="pt", add_special_tokens=False)
    with torch.no_grad():
        output = model.generate(**inputs, max_new_tokens=GENERATE_TOKENS, do_sample=False)
    text = tokenizer.decode(output[0][inputs["input_ids"].shape[1] :], skip_special_tokens=False)
    name = parse_tool_name(text)
    verdict = {
        "parses_as_tool_call": name is not None,
        "tool_name": name,
        "expected_tool": meta["held_out_tool"],
    }
    verdict["tool_matches_expected"] = name == meta["held_out_tool"]
    (OUT / "verify.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    log(json.dumps(verdict))
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker" and sys.argv[2] in PATHS:
        raise SystemExit(worker_main(sys.argv[2]))
    if sys.argv[1:] == ["--verify"]:
        raise SystemExit(verify_main())
    raise SystemExit(main())
