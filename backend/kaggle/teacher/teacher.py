"""Teacher trajectory kernel: qwen3.5:35b-a3b answers sampled synthetic training records, tools mode.

Runs as a Kaggle script kernel (2x GPU and internet on). Inputs are the private code bundle
`finsight-bundle` and the six non-sealed training datasets `finsight-synth-<variant>`; each variant
dataset is located by the "variant" key in its manifest.json. Sealed holdout folders (manifest
"holdout": true, or a HOLDOUT_DO_NOT_TRAIN file) are refused. One Ollama server runs on port 11434
using both GPUs. Each training variant is evaluated in order; passing trajectories are saved for SFT.
Everything is written to /kaggle/working/teacher (a top-up run: its topup/ folder), and summary.json
is printed at the end. A failed variant is recorded and the run goes on. No variant starts after the
time budget is spent.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

WORK = Path("/kaggle/working")
TEACHER = WORK / "teacher"
DATA = WORK / "data"
# Code and its venv stay off /kaggle/working so the kernel output holds only results (fast to download).
BUNDLE = Path("/tmp/bundle")
# The 21 GB teacher model must not live in /kaggle/working (20 GB output cap); /tmp is scratch disk.
MODELS_DIR = Path("/tmp/ollama-models")
INPUT_ROOT = Path("/kaggle/input")
VARIANTS = ("base", "resample", "scale", "edge", "dateshift", "safety")
MANIFEST_NAME = "manifest.json"
VARIANT_KEY = "variant"
HOLDOUT_KEY = "holdout"
HOLDOUT_MARKER = "HOLDOUT_DO_NOT_TRAIN"
TRAIN_FILE = "train.jsonl"
MODEL = "qwen3.5:35b-a3b"
SAMPLE_PER_INTENT = 20  # thinking on costs ~3x tokens per row
# Top-up run: fresh questions for intents the last run left short of training examples.
# Empty dict = the original full run (SAMPLE_PER_INTENT for every intent).
TOPUP_QUOTA: dict[str, int] = {
    "account_balances": 47,
    "transactions_by_category": 26,
    "category_vs_last_month": 13,
    "upcoming_bills": 12,
    "transactions_by_account": 11,
    "merchant_spend": 10,
    "budget_month": 5,
}
TOPUP_DIR = "topup"
SEED = 20261201
TIME_BUDGET_S = 3.5 * 3600  # top-up run; the weekly GPU quota left is about 5h
TIME_BUDGET_HARD_S = 4.25 * 3600
DATA_KEEP = frozenset({TRAIN_FILE, MANIFEST_NAME, "ledgers"})
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_PORT = 11434
OLLAMA_GPUS = "0,1"
OLLAMA_PARALLEL = 1
OLLAMA_FLASH_ATTENTION = "1"
OLLAMA_KEEP_ALIVE = -1
OLLAMA_WAIT_S = 120
OLLAMA_POLL_S = 2
WARM_PROMPT = "Reply with OK."
WARM_TOKENS = 8
WARM_TIMEOUT_S = 1800
NOT_APPLICABLE = "NOT_APPLICABLE"
SKIPPED_BUDGET = "skipped: time budget"
NOT_RUN = "not run: setup failed"
TIMEOUT_ERROR = "timeout"
TIMED_OUT_STATUS = f"failed: {TIMEOUT_ERROR}"
ALL_ERRORED_STATUS = "failed: all runs errored"
TAIL_LINES = 20
ENV = dict(os.environ)
ENV["PATH"] = os.pathsep.join(
    [str(Path(sys.executable).parent), str(Path.home() / ".local" / "bin"), ENV.get("PATH", "")]
)


class StepError(Exception):
    """A stage failed. The message is the exact failing output tail or the reason."""


def log(message: str) -> None:
    print(message, flush=True)


def tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def run(
    cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, timeout: float | None = None
) -> str:
    log("$ " + " ".join(cmd))
    try:
        result = subprocess.run(
            cmd, cwd=cwd, env=env or ENV, capture_output=True, text=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        log(f"timed out after {timeout} s")
        raise StepError(TIMEOUT_ERROR) from None
    output = (result.stdout or "") + (result.stderr or "")
    log(tail(output))
    if result.returncode != 0:
        raise StepError(f"exit {result.returncode}: {tail(output)}")
    return result.stdout.strip() or result.stderr.strip()


def stage(steps: dict[str, str], name: str, action: Callable[[], Any]) -> Any:
    """Runs one stage. A failure is printed and recorded in steps; the result is None then."""
    log(f"== stage {name}")
    try:
        value = action()
    except Exception as error:  # recorded in summary.json and printed below; not swallowed
        traceback.print_exc()
        steps[name] = f"failed: {error}"
        return None
    steps[name] = "ok"
    return value


def is_holdout(folder: Path, manifest: dict[str, Any]) -> bool:
    """A sealed holdout folder: its manifest says so, or it carries the do-not-train marker file."""
    return manifest.get(HOLDOUT_KEY) is True or (folder / HOLDOUT_MARKER).is_file()


def find_variant_dirs(root: Path = INPUT_ROOT) -> dict[str, Path]:
    """Maps each training variant to the one folder whose manifest.json names it. Holdout folders are
    refused: they are never candidates. A variant with no usable folder, or with two, fails."""
    found: dict[str, Path] = {}
    refused: list[str] = []
    for manifest_path in sorted(root.rglob(MANIFEST_NAME)):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError:
            raise StepError(f"{manifest_path} is not valid JSON") from None
        if not isinstance(manifest, dict):
            raise StepError(f"{manifest_path} must hold a JSON object")
        variant = manifest.get(VARIANT_KEY)
        if variant not in VARIANTS:
            continue
        if is_holdout(manifest_path.parent, manifest):
            refused.append(str(manifest_path.parent))
            continue
        if variant in found:
            raise StepError(
                f"variant {variant!r} is named by more than one manifest: "
                f"{found[variant]}, {manifest_path.parent}"
            )
        found[variant] = manifest_path.parent
    missing = [variant for variant in VARIANTS if variant not in found]
    if missing:
        detail = f"; refused holdout folder(s): {', '.join(refused)}" if refused else ""
        raise StepError(f"no training dataset under {root} names variant(s): {', '.join(missing)}{detail}")
    return found


def materialize(src: Path, dest: Path, keep: frozenset[str] | None = None) -> Path:
    """Copies a dataset mount to dest. Folder uploads arrive as <name>.zip, so each is unpacked to <name>/.
    With keep, only top-level entries named there are copied (a zip counts by its stem)."""
    dest.mkdir(parents=True, exist_ok=True)
    for entry in sorted(src.iterdir()):
        if keep is not None and (entry.stem if entry.suffix == ".zip" else entry.name) not in keep:
            continue
        if entry.is_dir():
            shutil.copytree(entry, dest / entry.name, dirs_exist_ok=True)
        elif entry.suffix == ".zip":
            with zipfile.ZipFile(entry) as archive:
                archive.extractall(dest / entry.stem)
        else:
            shutil.copy2(entry, dest / entry.name)
    return dest


def find_dataset_root(marker: str) -> Path:
    """The mounted dataset folder that holds the marker file."""
    for candidate in sorted(INPUT_ROOT.rglob(marker)):
        return candidate.parent
    raise StepError(f"no dataset under {INPUT_ROOT} holds {marker}")


def prepare_data() -> dict[str, Path]:
    sources = find_variant_dirs(INPUT_ROOT)
    return {variant: materialize(sources[variant], DATA / variant, DATA_KEEP) for variant in VARIANTS}


def setup_python(bundle_src: Path) -> bool:
    run([sys.executable, "-m", "pip", "install", "-q", "uv"])
    run(["uv", "python", "install", "3.12"])
    materialize(bundle_src, BUNDLE)
    run(["uv", "sync", "--frozen"], cwd=BUNDLE)
    return True


def install_ollama() -> str:
    # The Ollama installer extracts a .tar.zst archive; the Kaggle image has no zstd.
    run(["sh", "-c", "apt-get update -qq && apt-get install -y -qq zstd"])
    run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"])
    return run(["ollama", "--version"])


def server_env() -> dict[str, str]:
    return {
        **ENV,
        "CUDA_VISIBLE_DEVICES": OLLAMA_GPUS,
        "OLLAMA_HOST": f"127.0.0.1:{OLLAMA_PORT}",
        "OLLAMA_MODELS": str(MODELS_DIR),
        "OLLAMA_NUM_PARALLEL": str(OLLAMA_PARALLEL),
        "OLLAMA_KEEP_ALIVE": str(OLLAMA_KEEP_ALIVE),
        "OLLAMA_FLASH_ATTENTION": OLLAMA_FLASH_ATTENTION,
    }


def start_ollama() -> subprocess.Popen:
    serve_log = (TEACHER / f"ollama_{OLLAMA_PORT}.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(["ollama", "serve"], stdout=serve_log, stderr=subprocess.STDOUT, env=server_env())
    deadline = time.monotonic() + OLLAMA_WAIT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise StepError(f"ollama serve on port {OLLAMA_PORT} exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(OLLAMA_URL, timeout=5) as response:
                if response.status == 200:
                    return proc
        except (urllib.error.URLError, OSError):
            time.sleep(OLLAMA_POLL_S)
    raise StepError(f"ollama did not answer at {OLLAMA_URL} within {OLLAMA_WAIT_S}s")


def pull_model() -> bool:
    run(["ollama", "pull", MODEL], env=server_env())
    return True


def warm_model() -> str:
    """One short generate so the weights load before the evals. Logs `ollama ps` (shows CPU offload)."""
    body = {
        "model": MODEL,
        "prompt": WARM_PROMPT,
        "stream": False,
        "think": False,
        "options": {"num_predict": WARM_TOKENS, "temperature": 0},
    }
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=WARM_TIMEOUT_S) as response:
        reply = json.loads(response.read().decode("utf-8"))
    if reply.get("done") is not True:
        raise StepError("warm-up request did not finish")
    return run(["ollama", "ps"], env=server_env())


def out_root_for(quota: Mapping[str, int]) -> Path:
    """A top-up run writes to its own folder so the full run's results stay separate."""
    return TEACHER / TOPUP_DIR if quota else TEACHER


def sampling_args(quota: Mapping[str, int]) -> list[str]:
    if not quota:
        return ["--sample-per-intent", str(SAMPLE_PER_INTENT)]
    intent_quota = ",".join(f"{name}={count}" for name, count in sorted(quota.items()))
    return ["--intent-quota", intent_quota, "--exclude-sample-per-intent", str(SAMPLE_PER_INTENT)]


def eval_command(
    variant: str,
    data_root: Path = DATA,
    out_root: Path | None = None,
    quota: Mapping[str, int] | None = None,
) -> list[str]:
    quota = TOPUP_QUOTA if quota is None else quota
    out_root = out_root_for(quota) if out_root is None else out_root
    return [
        "uv", "run", "--no-sync", "python", "scripts/eval_dataset.py",
        "--data", str(data_root / variant / TRAIN_FILE),
        "--models", MODEL,
        "--mode", "tools",
        "--think", "on",
        "--temperature", "0",
        *sampling_args(quota),
        "--seed", str(SEED),
        "--ollama-url", OLLAMA_URL,
        "--out", str(out_root / f"{variant}.md"),
        "--save-trajectories", str(out_root / f"{variant}.traj.jsonl"),
        "--save-all-answers", str(out_root / f"{variant}.answers.jsonl"),
    ]  # fmt: skip


def results_path(variant: str, out_root: Path = TEACHER) -> Path:
    """eval_dataset writes the results JSONL next to --out."""
    return out_root / f"{variant}.results.jsonl"


def trajectories_path(variant: str, out_root: Path = TEACHER) -> Path:
    return out_root / f"{variant}.traj.jsonl"


def load_rows(path: Path) -> tuple[list[dict[str, Any]], int]:
    """Rows of a results file and the count of lines that are not JSON (a truncated write, say)."""
    if not path.is_file():
        return [], 0
    rows: list[dict[str, Any]] = []
    corrupt = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            corrupt += 1
    return rows, corrupt


def count_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def pass_rate(rows: list[dict[str, Any]]) -> float | None:
    """Passed over total. An errored row is never a pass, so it counts as a failure. None when empty."""
    scored = [row for row in rows if row["error"] != NOT_APPLICABLE]
    if not scored:
        return None
    passed = sum(1 for row in scored if row["error"] is None and row["passed"])
    return round(passed / len(scored), 4)


def evaluate(variant: str, timeout_s: float) -> None:
    run(eval_command(variant), cwd=BUNDLE, env={**ENV, "UV_NO_SYNC": "1"}, timeout=timeout_s)


def variant_summary(
    variant: str, status: str, seconds: float, out_root: Path | None = None
) -> dict[str, Any]:
    """What one variant produced, read from its files. Partial trajectories of a failed run still count.
    A variant whose results exist but where every run errored is reported as failed."""
    out_root = out_root_for(TOPUP_QUOTA) if out_root is None else out_root
    rows, corrupt = load_rows(results_path(variant, out_root))
    scored = [row for row in rows if row["error"] != NOT_APPLICABLE]
    if status == "ok" and rows and all(row["error"] is not None for row in rows):
        status = ALL_ERRORED_STATUS
    return {
        "status": status,
        "pass_rate": pass_rate(rows),
        "scored": len(scored),
        "errored": sum(1 for row in scored if row["error"] is not None),
        "corrupt_lines": corrupt,
        "trajectories": count_lines(trajectories_path(variant, out_root)),
        "seconds": round(seconds, 1),
    }


def run_variants(
    steps: dict[str, str], started: float, now: Callable[[], float] = time.perf_counter
) -> dict[str, dict[str, Any]]:
    """Evaluates the variants in order. Once the time budget is spent, or one variant hits the hard
    timeout, the rest are recorded as skipped."""
    summaries: dict[str, dict[str, Any]] = {}
    out_root = out_root_for(TOPUP_QUOTA)
    out_of_time = False
    for variant in VARIANTS:
        if out_of_time or now() - started > TIME_BUDGET_S:
            out_of_time = True
            summaries[variant] = variant_summary(variant, SKIPPED_BUDGET, 0.0, out_root)
            continue
        began = now()
        name = f"eval_{variant}"
        remaining = max(TIME_BUDGET_HARD_S - (began - started), 1)
        stage(steps, name, partial(evaluate, variant, remaining))
        status = steps.get(name, "failed: not run")
        out_of_time = status == TIMED_OUT_STATUS
        summaries[variant] = variant_summary(variant, status, now() - began, out_root)
    return summaries


def gpu_names() -> list[str]:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if result.returncode != 0:
        return [f"unavailable: {result.stderr.strip()}"]
    return result.stdout.strip().splitlines()


def build_summary(
    steps: dict[str, str],
    variants: dict[str, dict[str, Any]],
    gpus: list[str],
    ollama_version: str | None,
    elapsed_seconds: float,
) -> dict[str, Any]:
    """summary.json content. variants maps each training variant to its status and counts."""
    return {
        "steps": steps,
        "gpus": gpus,
        "model": MODEL,
        "ollama_version": ollama_version,
        "variants": variants,
        "total_trajectories": sum(variant["trajectories"] for variant in variants.values()),
        "elapsed_seconds": round(elapsed_seconds, 1),
        "topup_quota": dict(TOPUP_QUOTA),
    }


def not_run_variants() -> dict[str, dict[str, Any]]:
    return {variant: variant_summary(variant, NOT_RUN, 0.0) for variant in VARIANTS}


def run_pipeline(steps: dict[str, str], started: float) -> tuple[dict[str, dict[str, Any]], str | None]:
    """Runs the setup stages, then the variants. A failed setup stage leaves every variant not run."""
    if stage(steps, "data_prepare", prepare_data) is None:
        return not_run_variants(), None
    if not stage(steps, "python_env", lambda: setup_python(find_dataset_root("pyproject.toml"))):
        return not_run_variants(), None
    ollama_version = stage(steps, "ollama_install", install_ollama)
    if not ollama_version:
        return not_run_variants(), None
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    if stage(steps, "ollama_serve", start_ollama) is None:
        return not_run_variants(), ollama_version
    if not stage(steps, "ollama_pull", pull_model):
        return not_run_variants(), ollama_version
    if stage(steps, "ollama_warm", warm_model) is None:
        return not_run_variants(), ollama_version
    return run_variants(steps, started), ollama_version


def main() -> int:
    started = time.perf_counter()
    TEACHER.mkdir(parents=True, exist_ok=True)
    out_root = out_root_for(TOPUP_QUOTA)
    out_root.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    variants, ollama_version = run_pipeline(steps, started)
    summary = build_summary(steps, variants, gpu_names(), ollama_version, time.perf_counter() - started)
    (out_root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(summary, indent=2))
    log(f"TEACHER_DONE total_trajectories={summary['total_trajectories']}")
    complete = all(variant["status"] == "ok" for variant in variants.values())
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
