"""Teacher trajectory kernel: qwen3.5:35b-a3b answers sampled synthetic training records, tools mode.

Runs as a Kaggle script kernel (2x GPU and internet on). Inputs are the private code bundle
`finsight-bundle` and the six non-sealed training datasets `finsight-synth-<variant>`; each variant
dataset is located by the "variant" key in its manifest.json. Sealed holdout folders (manifest
"holdout": true, or a HOLDOUT_DO_NOT_TRAIN file) are refused. One Ollama server runs on port 11434
using both GPUs. Each training variant is evaluated in order; passing trajectories are saved for SFT.
Everything is written to /kaggle/working/teacher, and summary.json is printed at the end. A failed
variant is recorded and the run goes on. No variant starts after the time budget is spent.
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
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

WORK = Path("/kaggle/working")
TEACHER = WORK / "teacher"
DATA = WORK / "data"
BUNDLE = WORK / "bundle"
MODELS_DIR = WORK / "ollama-models"
INPUT_ROOT = Path("/kaggle/input")
VARIANTS = ("base", "resample", "scale", "edge", "dateshift", "safety")
MANIFEST_NAME = "manifest.json"
VARIANT_KEY = "variant"
HOLDOUT_KEY = "holdout"
HOLDOUT_MARKER = "HOLDOUT_DO_NOT_TRAIN"
TRAIN_FILE = "train.jsonl"
MODEL = "qwen3.5:35b-a3b"
SAMPLE_PER_INTENT = 40
SEED = 20261201
TIME_BUDGET_S = 10.5 * 3600
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_PORT = 11434
OLLAMA_GPUS = "0,1"
OLLAMA_PARALLEL = 2
OLLAMA_KEEP_ALIVE = -1
OLLAMA_WAIT_S = 120
OLLAMA_POLL_S = 2
NOT_APPLICABLE = "NOT_APPLICABLE"
SKIPPED_BUDGET = "skipped: time budget"
NOT_RUN = "not run: setup failed"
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


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
    log("$ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=cwd, env=env or ENV, capture_output=True, text=True, check=False)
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


def materialize(src: Path, dest: Path) -> Path:
    """Copies a dataset mount to dest. Folder uploads arrive as <name>.zip, so each is unpacked to <name>/."""
    dest.mkdir(parents=True, exist_ok=True)
    for entry in sorted(src.iterdir()):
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
    return {variant: materialize(sources[variant], DATA / variant) for variant in VARIANTS}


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


def eval_command(variant: str, data_root: Path = DATA, out_root: Path = TEACHER) -> list[str]:
    return [
        "uv", "run", "--no-sync", "python", "scripts/eval_dataset.py",
        "--data", str(data_root / variant / TRAIN_FILE),
        "--models", MODEL,
        "--mode", "tools",
        "--think", "off",
        "--temperature", "0",
        "--sample-per-intent", str(SAMPLE_PER_INTENT),
        "--seed", str(SEED),
        "--ollama-url", OLLAMA_URL,
        "--out", str(out_root / f"{variant}.md"),
        "--save-trajectories", str(out_root / f"{variant}.traj.jsonl"),
    ]  # fmt: skip


def results_path(variant: str, out_root: Path = TEACHER) -> Path:
    """eval_dataset writes the results JSONL next to --out."""
    return out_root / f"{variant}.results.jsonl"


def trajectories_path(variant: str, out_root: Path = TEACHER) -> Path:
    return out_root / f"{variant}.traj.jsonl"


def load_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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


def evaluate(variant: str) -> None:
    run(eval_command(variant), cwd=BUNDLE, env={**ENV, "UV_NO_SYNC": "1"})


def variant_summary(variant: str, status: str, seconds: float, out_root: Path = TEACHER) -> dict[str, Any]:
    """What one variant produced, read from its files. Partial trajectories of a failed run still count."""
    return {
        "status": status,
        "pass_rate": pass_rate(load_rows(results_path(variant, out_root))),
        "trajectories": count_lines(trajectories_path(variant, out_root)),
        "seconds": round(seconds, 1),
    }


def run_variants(
    steps: dict[str, str], started: float, now: Callable[[], float] = time.perf_counter
) -> dict[str, dict[str, Any]]:
    """Evaluates the variants in order. Once the time budget is spent, the rest are recorded as skipped."""
    summaries: dict[str, dict[str, Any]] = {}
    out_of_time = False
    for variant in VARIANTS:
        if out_of_time or now() - started > TIME_BUDGET_S:
            out_of_time = True
            summaries[variant] = variant_summary(variant, SKIPPED_BUDGET, 0.0)
            continue
        began = now()
        name = f"eval_{variant}"
        stage(steps, name, partial(evaluate, variant))
        summaries[variant] = variant_summary(variant, steps.get(name, "failed: not run"), now() - began)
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
    return run_variants(steps, started), ollama_version


def main() -> int:
    started = time.perf_counter()
    TEACHER.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    variants, ollama_version = run_pipeline(steps, started)
    summary = build_summary(steps, variants, gpu_names(), ollama_version, time.perf_counter() - started)
    (TEACHER / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(summary, indent=2))
    log(f"TEACHER_DONE total_trajectories={summary['total_trajectories']}")
    complete = all(variant["status"] == "ok" for variant in variants.values())
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
