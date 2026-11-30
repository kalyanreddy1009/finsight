"""Kaggle GPU pilot: local eval latency for qwen3.5:2b, and a Qwen3.5-2B GGUF round trip into Ollama.

Runs as a Kaggle script kernel (GPU and internet on). Inputs are the private datasets
`finsight-bundle` (code) and `finsight-synth-d1` (dataset). Everything is written to
/kaggle/working/pilot, and summary.json holds the numbers. Each stage records its own
failure text in summary.json; the run stops at the first failed stage that the others need.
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
from pathlib import Path
from typing import Any

WORK = Path("/kaggle/working")
PILOT = WORK / "pilot"
BUNDLE = WORK / "bundle"
LLAMA = WORK / "llama.cpp"
HF_DIR = WORK / "hf" / "Qwen3.5-2B"
GGUF = PILOT / "model.gguf"
MODELFILE = PILOT / "Modelfile"
INPUT_ROOT = Path("/kaggle/input")
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_WAIT_S = 120
OLLAMA_POLL_S = 2
STOCK_MODEL = "qwen3.5:2b"
ROUNDTRIP_MODEL = "finsight-roundtrip"
HF_REPO = "Qwen/Qwen3.5-2B"
LLAMA_REPO = "https://github.com/ggml-org/llama.cpp"
SAMPLE_PER_INTENT = "2"
SAMPLE_SEED = "42"
NOT_APPLICABLE = "NOT_APPLICABLE"
TAIL_LINES = 20
MODELFILE_TEXT = """FROM ./model.gguf
RENDERER qwen3.5
PARSER qwen3.5
PARAMETER temperature 1
PARAMETER top_k 20
PARAMETER top_p 0.95
PARAMETER presence_penalty 1.5
"""
ENV = dict(os.environ)
ENV["PATH"] = os.pathsep.join(
    [str(Path(sys.executable).parent), str(Path.home() / ".local" / "bin"), ENV.get("PATH", "")]
)


class StepError(Exception):
    """A pilot stage failed. The message is the exact failing output tail."""


def log(message: str) -> None:
    print(message, flush=True)


def tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def run(cmd: list[str], cwd: Path | None = None) -> str:
    log("$ " + " ".join(cmd))
    result = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, check=False)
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


def pull_stock_model() -> bool:
    run(["ollama", "pull", STOCK_MODEL])
    return True


def start_ollama() -> subprocess.Popen:
    serve_log = (PILOT / "ollama_serve.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(["ollama", "serve"], stdout=serve_log, stderr=subprocess.STDOUT, env=ENV)
    deadline = time.monotonic() + OLLAMA_WAIT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise StepError(f"ollama serve exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(OLLAMA_URL, timeout=5) as response:
                if response.status == 200:
                    return proc
        except (urllib.error.URLError, OSError):
            time.sleep(OLLAMA_POLL_S)
    raise StepError(f"ollama did not answer at {OLLAMA_URL} within {OLLAMA_WAIT_S}s")


def load_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def p90(values: list[float]) -> float:
    """Nearest-rank 90th percentile."""
    ordered = sorted(values)
    return ordered[max(math.ceil(0.9 * len(ordered)) - 1, 0)]


def score_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [row for row in rows if row["error"] != NOT_APPLICABLE]
    by_mode: dict[str, Any] = {}
    for mode in sorted({row["mode"] for row in scored}):
        mode_rows = [row for row in scored if row["mode"] == mode]
        latencies = [row["latency_s"] for row in mode_rows if row["error"] is None]
        by_mode[mode] = {
            "records": len(mode_rows),
            "records_evaluated": len(latencies),
            "records_errored": len(mode_rows) - len(latencies),
            "pass_rate": round(sum(bool(row["passed"]) for row in mode_rows) / len(mode_rows), 4),
            "mean_seconds": round(statistics.fmean(latencies), 2) if latencies else None,
            "p90_seconds": round(p90(latencies), 2) if latencies else None,
        }
    return {"by_mode": by_mode}


def run_eval(label: str, model: str, data_file: Path) -> dict[str, Any]:
    results = PILOT / f"{label}.results.jsonl"
    started = time.perf_counter()
    run(
        [
            "uv", "run", "python", "-m", "scripts.eval_dataset",
            "--data", str(data_file),
            "--models", model,
            "--mode", "both",
            "--sample-per-intent", SAMPLE_PER_INTENT,
            "--seed", SAMPLE_SEED,
            "--ollama-url", OLLAMA_URL,
            "--out", str(PILOT / f"{label}.md"),
            "--results", str(results),
        ],
        cwd=BUNDLE,
    )  # fmt: skip
    total = time.perf_counter() - started
    rows = load_rows(results)
    return {"model": model, "total_seconds": round(total, 1), "rows": rows, **score_rows(rows)}


def download_hf() -> bool:
    run([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub"])
    from huggingface_hub import snapshot_download

    snapshot_download(repo_id=HF_REPO, local_dir=str(HF_DIR))
    return True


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
    PILOT.mkdir(parents=True, exist_ok=True)
    run(
        [
            sys.executable, str(LLAMA / "convert_hf_to_gguf.py"), str(HF_DIR),
            "--outtype", "q8_0", "--outfile", str(GGUF),
        ],
    )  # fmt: skip
    return True


def create_model() -> bool:
    MODELFILE.write_text(MODELFILE_TEXT, encoding="utf-8")
    run(["ollama", "create", ROUNDTRIP_MODEL, "-f", str(MODELFILE)], cwd=PILOT)
    return True


def agreement(stock_rows: list[dict[str, Any]], round_rows: list[dict[str, Any]]) -> dict[str, Any]:
    def verdicts(rows: list[dict[str, Any]]) -> dict[tuple[str, str], bool]:
        return {
            (row["mode"], row["id"]): bool(row["passed"]) for row in rows if row["error"] != NOT_APPLICABLE
        }

    stock, round_trip = verdicts(stock_rows), verdicts(round_rows)
    shared = sorted(set(stock) & set(round_trip))
    differing = [
        {"mode": mode, "id": rid} for mode, rid in shared if stock[(mode, rid)] != round_trip[(mode, rid)]
    ]
    share = round(1 - len(differing) / len(shared), 4) if shared else None
    return {"compared": len(shared), "matching_share": share, "differing": differing}


def gpu_name() -> str:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return result.stdout.strip() if result.returncode == 0 else f"unavailable: {result.stderr.strip()}"


def without_rows(run_summary: dict[str, Any] | None) -> dict[str, Any] | None:
    """Run summary for summary.json: scores and ids only, no answer text or ledger figures."""
    if run_summary is None:
        return None
    return {key: value for key, value in run_summary.items() if key != "rows"}


def roundtrip(steps: dict[str, str]) -> bool:
    for name, action in (
        ("hf_download", download_hf),
        ("llama_cpp_clone", clone_llama),
        ("convert_gguf", convert_gguf),
        ("ollama_create", create_model),
    ):
        if stage(steps, name, action) is None:
            return False
    return True


def run_pipeline(steps: dict[str, str], summary: dict[str, Any]) -> tuple[dict | None, dict | None]:
    """Runs the stages in order. Returns (stock run, round-trip run); a failed stage leaves its run None."""
    data = stage(steps, "data_prepare", lambda: materialize(find_dataset_root("test.jsonl"), WORK / "d1"))
    if data is None or not stage(
        steps, "python_env", lambda: setup_python(find_dataset_root("pyproject.toml"))
    ):
        return None, None
    summary["ollama_version"] = stage(steps, "ollama_install", install_ollama)
    if not summary["ollama_version"] or not stage(steps, "ollama_serve", start_ollama):
        return None, None
    if not stage(steps, "ollama_pull", pull_stock_model):
        return None, None
    test_file = data / "test.jsonl"
    stock = stage(steps, "stock_eval", lambda: run_eval("stock", STOCK_MODEL, test_file))
    if not roundtrip(steps):
        return stock, None
    return stock, stage(steps, "roundtrip_eval", lambda: run_eval("roundtrip", ROUNDTRIP_MODEL, test_file))


def main() -> int:
    PILOT.mkdir(parents=True, exist_ok=True)
    steps: dict[str, str] = {}
    summary: dict[str, Any] = {"steps": steps}
    stock, round_run = run_pipeline(steps, summary)
    summary["gpu"] = gpu_name()
    summary["runs"] = {"stock": without_rows(stock), "roundtrip": without_rows(round_run)}
    if stock is not None and round_run is not None:
        summary["agreement"] = agreement(stock["rows"], round_run["rows"])
    (PILOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    log(json.dumps(summary, indent=2))
    return 0 if stock is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
