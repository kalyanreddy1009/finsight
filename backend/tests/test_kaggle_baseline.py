"""Kaggle baseline kernel: variant discovery, eval commands, scoring, summary and kernel metadata.

The kernel is one file with no package, so it is loaded by path. No network and no Kaggle calls.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

KAGGLE_DIR = Path(__file__).resolve().parents[1] / "kaggle" / "baseline"
VARIANTS = ("base", "resample", "scale", "edge", "dateshift", "safety", "sealed")
EXPECTED_SOURCES = {
    "pavanmasani/finsight-bundle",
    *(f"pavanmasani/finsight-synth-{variant}" for variant in VARIANTS),
}


def load_kernel() -> ModuleType:
    spec = importlib.util.spec_from_file_location("finsight_baseline_kernel", KAGGLE_DIR / "baseline.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kernel = load_kernel()


def write_dataset(root: Path, folder: str, variant: str) -> Path:
    """A mounted variant folder: manifest.json names the variant; the quick file sits beside it."""
    path = root / folder
    path.mkdir(parents=True)
    (path / "manifest.json").write_text(json.dumps({"variant": variant}), encoding="utf-8")
    (path / "test_quick.jsonl").write_text("", encoding="utf-8")
    return path


def row(mode: str, passed: bool, error: str | None = None, latency: float = 1.0) -> dict:
    return {"mode": mode, "passed": passed, "error": error, "latency_s": latency}


def test_second_gpu_falls_back_to_the_first_without_nvidia_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(kernel.subprocess, "run", missing)

    assert kernel._second_gpu() == "0"


def test_discovery_finds_all_seven_variants_by_manifest(tmp_path: Path) -> None:
    expected = {variant: write_dataset(tmp_path, f"ds-{variant}", variant) for variant in VARIANTS}
    (tmp_path / "bundle").mkdir()
    (tmp_path / "bundle" / "pyproject.toml").write_text("", encoding="utf-8")

    found = kernel.find_variant_dirs(tmp_path)

    assert found == expected


def test_discovery_reports_missing_variant(tmp_path: Path) -> None:
    for variant in VARIANTS:
        if variant != "sealed":
            write_dataset(tmp_path, f"ds-{variant}", variant)

    with pytest.raises(kernel.StepError, match="sealed"):
        kernel.find_variant_dirs(tmp_path)


def test_discovery_reports_duplicate_variant(tmp_path: Path) -> None:
    for variant in VARIANTS:
        write_dataset(tmp_path, f"ds-{variant}", variant)
    write_dataset(tmp_path, "ds-base-copy", "base")

    with pytest.raises(kernel.StepError, match="'base' is named by more than one manifest"):
        kernel.find_variant_dirs(tmp_path)


def test_discovery_reports_invalid_manifest(tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "manifest.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(kernel.StepError, match="is not valid JSON"):
        kernel.find_variant_dirs(tmp_path)


@pytest.mark.parametrize("think", ["off", "on"])
def test_eval_command_argv_for_each_worker(tmp_path: Path, think: str) -> None:
    port = 11434 if think == "off" else 11435
    data_root = tmp_path / "data"
    out_root = tmp_path / "baseline"

    argv = kernel.eval_command("edge", think, data_root=data_root, out_root=out_root)

    assert argv == [
        "uv", "run", "--no-sync", "python", "scripts/eval_dataset.py",
        "--data", str(data_root / "edge" / "test_quick.jsonl"),
        "--models", "qwen3.5:2b",
        "--mode", "both",
        "--think", think,
        "--seed", "42",
        "--ollama-url", f"http://127.0.0.1:{port}",
        "--out", str(out_root / f"edge.{think}.md"),
        "--results", str(out_root / f"edge.{think}.results.jsonl"),
        "--resume",
    ]  # fmt: skip


def test_workers_use_separate_ports() -> None:
    assert kernel.THINK_SERVERS["off"] == kernel.Server(gpu="0", port=11434)
    assert kernel.THINK_SERVERS["on"].port == 11435


TWO_GPUS = "GPU 0: T4" + chr(10) + "GPU 1: T4"


@pytest.mark.parametrize(("listing", "expected"), [(TWO_GPUS, "1"), ("GPU 0: P100", "0")])
def test_thinking_server_takes_second_gpu_only_when_present(
    monkeypatch: pytest.MonkeyPatch, listing: str, expected: str
) -> None:
    class Done:
        returncode = 0
        stdout = listing

    monkeypatch.setattr(kernel.subprocess, "run", lambda *a, **k: Done())
    assert kernel._second_gpu() == expected


def test_score_rows_counts_errored_row_as_failure() -> None:
    rows = [
        row("facts", True),
        row("facts", True, error="timeout", latency=9.0),
        row("facts", False),
        row("facts", True, error=kernel.NOT_APPLICABLE),
        row("tools", True),
    ]

    scores = kernel.score_rows(rows)["by_mode"]

    assert scores["facts"] == {
        "records": 3,
        "records_evaluated": 2,
        "records_errored": 1,
        "pass_rate": 0.3333,
        "mean_seconds": 1.0,
        "p90_seconds": 1.0,
    }
    assert scores["tools"]["records_errored"] == 0
    assert scores["tools"]["pass_rate"] == 1.0


def test_build_summary_assembles_runs_and_steps() -> None:
    steps = {"data_prepare": "ok", "eval_on_base": "failed: exit 1"}
    runs = {variant: {"off": None, "on": None} for variant in VARIANTS}
    runs["base"]["off"] = kernel.score_rows([row("facts", True), row("facts", True, error="boom")])

    summary = kernel.build_summary(steps, runs, "Tesla T4\nTesla T4", "ollama version is 0.9", 12.34)

    assert summary["steps"] == steps
    assert summary["gpu"] == "Tesla T4\nTesla T4"
    assert summary["ollama_version"] == "ollama version is 0.9"
    assert summary["elapsed_seconds"] == 12.3
    assert set(summary["runs"]) == set(VARIANTS)
    assert summary["runs"]["base"]["off"]["by_mode"]["facts"]["pass_rate"] == 0.5
    assert summary["runs"]["base"]["off"]["by_mode"]["facts"]["records_errored"] == 1
    assert summary["runs"]["base"]["on"] is None


def test_kernel_metadata_lists_eight_sources_and_is_private() -> None:
    metadata = json.loads((KAGGLE_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))

    assert metadata["id"] == "pavanmasani/finsight-baseline"
    assert metadata["code_file"] == "baseline.py"
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is True
    assert len(metadata["dataset_sources"]) == 8
    assert set(metadata["dataset_sources"]) == EXPECTED_SOURCES
