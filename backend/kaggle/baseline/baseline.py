"""Baseline eval of stock qwen3.5:2b over seven synthetic datasets, thinking off and on.

Runs as a Kaggle script kernel (2x GPU and internet on). Inputs are the private code bundle
`finsight-bundle` and one private dataset per variant, `finsight-synth-<variant>`; each variant
dataset is located by the "variant" key in its manifest.json. Two Ollama servers run at once,
one per GPU: thinking off on GPU0 (port 11434), thinking on GPU1 (port 11435). Each worker
evaluates the variants in order. Everything is written to /kaggle/working/baseline, and
summary.json is printed at the end. A failed stage or variant is recorded and the run goes on.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

WORK = Path("/kaggle/working")
BASELINE = WORK / "baseline"
DATA = WORK / "data"
BUNDLE = WORK / "bundle"
MODELS_DIR = WORK / "ollama-models"
INPUT_ROOT = Path("/kaggle/input")
VARIANTS = ("base", "resample", "scale", "edge", "dateshift", "safety", "sealed")
MANIFEST_NAME = "manifest.json"
VARIANT_KEY = "variant"
QUICK_FILE = "test_quick.jsonl"
STOCK_MODEL = "qwen3.5:2b"
SAMPLE_SEED = 42
OLLAMA_WAIT_S = 120
OLLAMA_POLL_S = 2
NOT_APPLICABLE = "NOT_APPLICABLE"
TAIL_LINES = 20
ENV = dict(os.environ)
ENV["PATH"] = os.pathsep.join(
    [str(Path(sys.executable).parent), str(Path.home() / ".local" / "bin"), ENV.get("PATH", "")]
)


class StepError(Exception):
    """A stage failed. The message is the exact failing output tail or the reason."""


class Server(NamedTuple):
    """One Ollama server pinned to one GPU."""

    gpu: str
    port: int

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _second_gpu() -> str:
    """GPU for the thinking-on server: GPU1 on a T4 x2 box, else share GPU0 (a 2B model fits twice)."""
    try:
        result = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, check=False)
    except FileNotFoundError:  # no NVIDIA driver, so there is no second GPU
        return "0"
    return "1" if result.returncode == 0 and len(result.stdout.strip().splitlines()) > 1 else "0"


THINK_SERVERS = {"off": Server(gpu="0", port=11434), "on": Server(gpu=_second_gpu(), port=11435)}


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


def find_dataset_root(marker: str) -> Path:
    """The mounted dataset folder that holds the marker file."""
    for candidate in sorted(INPUT_ROOT.rglob(marker)):
        return candidate.parent
    raise StepError(f"no dataset under {INPUT_ROOT} holds {marker}")


def find_variant_dirs(root: Path = INPUT_ROOT) -> dict[str, Path]:
    """Maps each target variant to the folder whose manifest.json names it. Missing or duplicate fails."""
    found: dict[str, Path] = {}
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
        if variant in found:
            raise StepError(
                f"variant {variant!r} is named by more than one manifest: "
                f"{found[variant]}, {manifest_path.parent}"
            )
        found[variant] = manifest_path.parent
    missing = [variant for variant in VARIANTS if variant not in found]
    if missing:
        raise StepError(f"no dataset under {root} names variant(s): {', '.join(missing)}")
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


def server_env(server: Server) -> dict[str, str]:
    return {
        **ENV,
        "CUDA_VISIBLE_DEVICES": server.gpu,
        "OLLAMA_HOST": f"127.0.0.1:{server.port}",
        "OLLAMA_MODELS": str(MODELS_DIR),
    }


def start_ollama(server: Server) -> subprocess.Popen:
    serve_log = (BASELINE / f"ollama_{server.port}.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        ["ollama", "serve"], stdout=serve_log, stderr=subprocess.STDOUT, env=server_env(server)
    )
    deadline = time.monotonic() + OLLAMA_WAIT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise StepError(f"ollama serve on port {server.port} exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(server.url, timeout=5) as response:
                if response.status == 200:
                    return proc
        except (urllib.error.URLError, OSError):
            time.sleep(OLLAMA_POLL_S)
    raise StepError(f"ollama did not answer at {server.url} within {OLLAMA_WAIT_S}s")


def pull_stock_model() -> bool:
    run(["ollama", "pull", STOCK_MODEL], env=server_env(THINK_SERVERS["off"]))
    return True


def eval_command(variant: str, think: str, data_root: Path = DATA, out_root: Path = BASELINE) -> list[str]:
    label = f"{variant}.{think}"
    return [
        "uv", "run", "--no-sync", "python", "scripts/eval_dataset.py",
        "--data", str(data_root / variant / QUICK_FILE),
        "--models", STOCK_MODEL,
        "--mode", "both",
        "--think", think,
        "--seed", str(SAMPLE_SEED),
        "--ollama-url", THINK_SERVERS[think].url,
        "--out", str(out_root / f"{label}.md"),
        "--results", str(out_root / f"{label}.results.jsonl"),
        "--resume",
    ]  # fmt: skip


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def p90(values: list[float]) -> float:
    """Nearest-rank 90th percentile."""
    ordered = sorted(values)
    return ordered[max(math.ceil(0.9 * len(ordered)) - 1, 0)]


def score_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-mode scores. An errored row is never a pass, so it counts as a failure in pass_rate."""
    scored = [row for row in rows if row["error"] != NOT_APPLICABLE]
    by_mode: dict[str, Any] = {}
    for mode in sorted({row["mode"] for row in scored}):
        mode_rows = [row for row in scored if row["mode"] == mode]
        latencies = [row["latency_s"] for row in mode_rows if row["error"] is None]
        passed = [row for row in mode_rows if row["error"] is None and row["passed"]]
        by_mode[mode] = {
            "records": len(mode_rows),
            "records_evaluated": len(latencies),
            "records_errored": len(mode_rows) - len(latencies),
            "pass_rate": round(len(passed) / len(mode_rows), 4),
            "mean_seconds": round(statistics.fmean(latencies), 2) if latencies else None,
            "p90_seconds": round(p90(latencies), 2) if latencies else None,
        }
    return {"by_mode": by_mode}


def evaluate(variant: str, think: str) -> dict[str, Any]:
    results = BASELINE / f"{variant}.{think}.results.jsonl"
    run(eval_command(variant, think), cwd=BUNDLE, env={**ENV, "UV_NO_SYNC": "1"})
    return score_rows(load_rows(results))


def run_worker(think: str, steps: dict[str, str]) -> dict[str, dict[str, Any] | None]:
    """Evaluates every variant in order at one thinking setting. A failed variant is None."""
    return {
        variant: stage(steps, f"eval_{think}_{variant}", partial(evaluate, variant, think))
        for variant in VARIANTS
    }


def gpu_name() -> str:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return result.stdout.strip() if result.returncode == 0 else f"unavailable: {result.stderr.strip()}"


def build_summary(
    steps: dict[str, str],
    runs: dict[str, dict[str, Any] | None],
    gpu: str,
    ollama_version: str | None,
    elapsed_seconds: float,
) -> dict[str, Any]:
    """summary.json content. runs maps each variant to its {"off": ..., "on": ...} score dicts or None."""
    return {
        "steps": steps,
        "gpu": gpu,
        "ollama_version": ollama_version,
        "runs": runs,
        "elapsed_seconds": round(elapsed_seconds, 1),
    }


def run_pipeline(steps: dict[str, str], summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Runs the stages in order and returns the runs by variant. A failed setup stage leaves its runs None."""
    runs: dict[str, dict[str, Any]] = {variant: {"off": None, "on": None} for variant in VARIANTS}
    if stage(steps, "data_prepare", prepare_data) is None:
        return runs
    if not stage(steps, "python_env", lambda: setup_python(find_dataset_root("pyproject.toml"))):
        return runs
    summary["ollama_version"] = stage(steps, "ollama_install", install_ollama)
    if not summary["ollama_version"]:
        return runs
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    for think, server in THINK_SERVERS.items():
        if stage(steps, f"ollama_serve_{think}", partial(start_ollama, server)) is None:
            return runs
    if not stage(steps, "ollama_pull", pull_stock_model):
        return runs
    with ThreadPoolExecutor(max_workers=len(THINK_SERVERS)) as pool:
        futures = {think: pool.submit(run_worker, think, steps) for think in THINK_SERVERS}
        for think, future in futures.items():
            for variant, result in future.result().items():
                runs[variant][think] = result
    return runs


def main() -> int:
    started = time.perf_counter()
    BASELINE.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    summary: dict[str, Any] = {"ollama_version": None}
    runs = run_pipeline(steps, summary)
    summary = build_summary(steps, runs, gpu_name(), summary["ollama_version"], time.perf_counter() - started)
    (BASELINE / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(summary, indent=2))
    complete = all(result is not None for variant_runs in runs.values() for result in variant_runs.values())
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
