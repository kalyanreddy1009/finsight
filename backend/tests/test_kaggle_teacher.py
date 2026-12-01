"""Kaggle teacher kernel: sealed refusal, eval command, time budget, summary counting and metadata.

The kernel is one file with no package, so it is loaded by path. No network, GPU or Kaggle calls.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

KAGGLE_DIR = Path(__file__).resolve().parents[1] / "kaggle" / "teacher"
VARIANTS = ("base", "resample", "scale", "edge", "dateshift", "safety")
EXPECTED_SOURCES = {
    "pavanmasani/finsight-bundle",
    *(f"pavanmasani/finsight-synth-{variant}" for variant in VARIANTS),
}


def load_kernel() -> ModuleType:
    spec = importlib.util.spec_from_file_location("finsight_teacher_kernel", KAGGLE_DIR / "teacher.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kernel = load_kernel()


def write_dataset(root: Path, folder: str, variant: str, holdout: bool = False) -> Path:
    """A mounted variant folder with a train.jsonl beside its manifest.json."""
    path = root / folder
    path.mkdir(parents=True)
    manifest = {"variant": variant, "synthetic": True}
    if holdout:
        manifest["holdout"] = True
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (path / "train.jsonl").write_text("", encoding="utf-8")
    return path


def row(passed: bool, error: str | None = None, mode: str = "tools") -> dict:
    return {"mode": mode, "passed": passed, "error": error}


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(item) + "\n" for item in rows), encoding="utf-8")


def test_discovery_finds_all_six_training_variants(tmp_path: Path) -> None:
    expected = {variant: write_dataset(tmp_path, f"ds-{variant}", variant) for variant in VARIANTS}

    assert kernel.find_variant_dirs(tmp_path) == expected


def test_holdout_dir_by_manifest_is_refused(tmp_path: Path) -> None:
    write_dataset(tmp_path, "ds-base", "base", holdout=True)

    with pytest.raises(kernel.StepError, match="no training dataset .* base"):
        kernel.find_variant_dirs(tmp_path)


def test_holdout_dir_by_marker_file_is_refused(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path, "ds-edge", "edge")
    (folder / kernel.HOLDOUT_MARKER).write_text("do not train", encoding="utf-8")

    with pytest.raises(kernel.StepError, match="edge"):
        kernel.find_variant_dirs(tmp_path)


def test_holdout_dir_is_ignored_when_a_training_dir_also_matches(tmp_path: Path) -> None:
    for variant in VARIANTS:
        write_dataset(tmp_path, f"ds-{variant}", variant)
    write_dataset(tmp_path, "ds-base-holdout", "base", holdout=True)
    training = tmp_path / "ds-base"

    assert kernel.find_variant_dirs(tmp_path)["base"] == training


def test_discovery_reports_duplicate_training_variant(tmp_path: Path) -> None:
    for variant in VARIANTS:
        write_dataset(tmp_path, f"ds-{variant}", variant)
    write_dataset(tmp_path, "ds-base-copy", "base")

    with pytest.raises(kernel.StepError, match="'base' is named by more than one manifest"):
        kernel.find_variant_dirs(tmp_path)


def test_eval_command_runs_tools_mode_with_trajectories(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    out_root = tmp_path / "teacher"

    argv = kernel.eval_command("edge", data_root=data_root, out_root=out_root, quota={})

    assert argv == [
        "uv", "run", "--no-sync", "python", "scripts/eval_dataset.py",
        "--data", str(data_root / "edge" / "train.jsonl"),
        "--models", "qwen3.5:35b-a3b",
        "--mode", "tools",
        "--think", "on",
        "--temperature", "0",
        "--sample-per-intent", "20",
        "--seed", "20261201",
        "--ollama-url", "http://127.0.0.1:11434",
        "--out", str(out_root / "edge.md"),
        "--save-trajectories", str(out_root / "edge.traj.jsonl"),
        "--save-all-answers", str(out_root / "edge.answers.jsonl"),
    ]  # fmt: skip
    assert "--save-trajectories" in argv
    assert "sealed" not in " ".join(argv)


def test_eval_command_with_quota_samples_only_the_listed_intents(tmp_path: Path) -> None:
    out_root = tmp_path / "topup"

    argv = kernel.eval_command(
        "edge", data_root=tmp_path / "data", out_root=out_root, quota={"b_intent": 3, "a_intent": 5}
    )

    assert "--intent-quota" in argv
    assert argv[argv.index("--intent-quota") + 1] == "a_intent=5,b_intent=3"
    assert argv[argv.index("--exclude-sample-per-intent") + 1] == "20"
    assert "--sample-per-intent" not in argv
    assert "--save-trajectories" in argv
    assert "--save-all-answers" in argv


def test_out_root_is_separate_folder_for_topup_runs() -> None:
    assert kernel.out_root_for({}) == kernel.TEACHER
    assert kernel.out_root_for({"x": 1}) == kernel.TEACHER / "topup"


def test_topup_quota_has_positive_counts_and_no_sealed_intent() -> None:
    assert kernel.TOPUP_QUOTA
    assert all(isinstance(count, int) and count > 0 for count in kernel.TOPUP_QUOTA.values())
    assert not any("sealed" in name for name in kernel.TOPUP_QUOTA)


def test_time_budget_stops_launching_further_variants(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clock = {"now": 0.0}
    launched: list[str] = []

    def fake_evaluate(variant: str, timeout_s: float) -> None:
        launched.append(variant)
        clock["now"] += kernel.TIME_BUDGET_S + 1

    monkeypatch.setattr(kernel, "evaluate", fake_evaluate)
    monkeypatch.setattr(kernel, "TEACHER", tmp_path)
    steps: dict[str, str] = {}

    summaries = kernel.run_variants(steps, started=0.0, now=lambda: clock["now"])

    assert launched == ["base"]
    assert summaries["base"]["status"] == "ok"
    assert all(summaries[variant]["status"] == kernel.SKIPPED_BUDGET for variant in VARIANTS[1:])
    assert set(summaries) == set(VARIANTS)


def test_failed_variant_does_not_stop_the_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    launched: list[str] = []

    def fake_evaluate(variant: str, timeout_s: float) -> None:
        launched.append(variant)
        if variant == "scale":
            raise kernel.StepError("exit 1: boom")

    monkeypatch.setattr(kernel, "evaluate", fake_evaluate)
    monkeypatch.setattr(kernel, "TEACHER", tmp_path)
    steps: dict[str, str] = {}

    summaries = kernel.run_variants(steps, started=0.0, now=lambda: 0.0)

    assert launched == list(VARIANTS)
    assert summaries["scale"]["status"] == "failed: exit 1: boom"
    assert summaries["safety"]["status"] == "ok"


def test_variant_summary_counts_pass_rate_and_trajectories(tmp_path: Path) -> None:
    write_jsonl(
        tmp_path / "edge.results.jsonl",
        [row(True), row(False), row(True, error="timeout"), row(True, error=kernel.NOT_APPLICABLE)],
    )
    write_jsonl(tmp_path / "edge.traj.jsonl", [{"id": "a"}, {"id": "b"}])

    summary = kernel.variant_summary("edge", "ok", 12.345, out_root=tmp_path)

    assert summary == {
        "status": "ok",
        "pass_rate": 0.3333,
        "scored": 3,
        "errored": 1,
        "corrupt_lines": 0,
        "trajectories": 2,
        "seconds": 12.3,
    }


def test_variant_summary_without_files_is_empty(tmp_path: Path) -> None:
    summary = kernel.variant_summary("base", kernel.SKIPPED_BUDGET, 0.0, out_root=tmp_path)

    assert summary == {
        "status": kernel.SKIPPED_BUDGET,
        "pass_rate": None,
        "scored": 0,
        "errored": 0,
        "corrupt_lines": 0,
        "trajectories": 0,
        "seconds": 0.0,
    }


def test_variant_summary_fails_when_every_run_errored(tmp_path: Path) -> None:
    write_jsonl(tmp_path / "edge.results.jsonl", [row(False, error="timeout"), row(False, error="boom")])

    summary = kernel.variant_summary("edge", "ok", 1.0, out_root=tmp_path)

    assert summary["status"] == "failed: all runs errored"
    assert summary["errored"] == 2
    assert summary["scored"] == 2


def test_variant_summary_counts_truncated_result_line_as_corrupt(tmp_path: Path) -> None:
    results = tmp_path / "edge.results.jsonl"
    write_jsonl(results, [row(True), row(False)])
    results.write_text(results.read_text(encoding="utf-8") + '{"mode": "tools", "pass', encoding="utf-8")

    summary = kernel.variant_summary("edge", "ok", 1.0, out_root=tmp_path)

    assert summary["status"] == "ok"
    assert summary["pass_rate"] == 0.5
    assert summary["corrupt_lines"] == 1


def test_eval_run_is_bounded_by_hard_timeout_and_stops_the_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    timeouts: list[float] = []

    def fake_subprocess_run(*args: object, **kwargs: object) -> None:
        timeouts.append(kwargs["timeout"])
        raise kernel.subprocess.TimeoutExpired(cmd="uv", timeout=kwargs["timeout"])

    monkeypatch.setattr(kernel.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(kernel, "TEACHER", tmp_path)
    steps: dict[str, str] = {}

    summaries = kernel.run_variants(steps, started=0.0, now=lambda: 0.0)

    assert timeouts == [kernel.TIME_BUDGET_HARD_S]
    assert steps["eval_base"] == "failed: timeout"
    assert summaries["base"]["status"] == "failed: timeout"
    assert all(summaries[variant]["status"] == kernel.SKIPPED_BUDGET for variant in VARIANTS[1:])


def test_server_runs_one_slot_with_flash_attention_on_both_gpus() -> None:
    env = kernel.server_env()

    assert env["CUDA_VISIBLE_DEVICES"] == "0,1"
    assert env["OLLAMA_NUM_PARALLEL"] == "1"
    assert env["OLLAMA_FLASH_ATTENTION"] == "1"
    assert env["OLLAMA_KEEP_ALIVE"] == "-1"
    assert env["OLLAMA_HOST"] == "127.0.0.1:11434"


def test_build_summary_totals_trajectories_across_variants() -> None:
    variants = {
        "base": {"status": "ok", "pass_rate": 0.5, "trajectories": 3, "seconds": 1.0},
        "edge": {"status": "failed: exit 1", "pass_rate": None, "trajectories": 2, "seconds": 2.0},
    }

    summary = kernel.build_summary({"data_prepare": "ok"}, variants, ["Tesla T4", "Tesla T4"], "0.9", 12.34)

    assert summary["total_trajectories"] == 5
    assert summary["model"] == "qwen3.5:35b-a3b"
    assert summary["gpus"] == ["Tesla T4", "Tesla T4"]
    assert summary["elapsed_seconds"] == 12.3
    assert summary["topup_quota"] == kernel.TOPUP_QUOTA


def test_kernel_metadata_lists_six_training_sources_and_excludes_sealed() -> None:
    metadata = json.loads((KAGGLE_DIR / "kernel-metadata.json").read_text(encoding="utf-8"))

    assert metadata["id"] == "pavanmasani/finsight-teacher"
    assert metadata["title"] == "finsight-teacher"
    assert metadata["code_file"] == "teacher.py"
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is True
    assert metadata["enable_internet"] is True
    assert set(metadata["dataset_sources"]) == EXPECTED_SOURCES
    assert not any("sealed" in source for source in metadata["dataset_sources"])
