"""Eval suite: suite parsing, Wilson intervals, repeat-aware summaries, and two entries run end to end.

No network: the Ollama calls go through an httpx MockTransport. Each record gets a copy of one tiny ledger.
"""

import json
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.database.migrate import apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect
from scripts import eval_dataset as ed
from scripts import eval_suite as es

URL = "http://127.0.0.1:11434"
SUITE_EXAMPLE = Path(es.__file__).parent / "suites" / "ten_ways.example.json"


def record(record_id: str, question: str) -> dict[str, Any]:
    return {
        "id": record_id,
        "split": "dev",
        "ledger": f"ledgers/{record_id}.db",
        "as_of": "2026-11-16",
        "intent": "bills",
        "template_id": "t1",
        "style": "plain",
        "question": question,
        "expected_tool": "bills",
        "acceptable_tools": ["bills"],
        "expected_args": None,
        "args_flex": {},
        "trajectory": [{"tool": "bills", "args": {}}],
        "truth": None,
        "required_numbers_minor": [424200],
        "allowed_numbers_minor": [424200],
        "truth_counts": [],
        "facts_applicable": True,
        "expected_behavior": "answer",
    }


def make_folder(folder: Path, template: Path, rows: list[dict[str, Any]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    data = folder / "eval.jsonl"
    data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    for row in rows:
        target = folder / row["ledger"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(template, target)
    return data


def answer_by_question(request: httpx.Request) -> httpx.Response:
    """Passing question gets the right figure; any other question gets a refusal to state one."""
    body = json.loads(request.content)
    content = (
        "Your balance is Rs 4242." if body["messages"][-1]["content"] == "Q-pass" else "Nothing to report."
    )
    message = {"role": "assistant", "content": content}
    return httpx.Response(
        200, json={"message": message, "eval_count": 20, "eval_duration": 10**9, "done": True}
    )


def client() -> httpx.Client:
    return httpx.Client(base_url=URL, transport=httpx.MockTransport(answer_by_question), trust_env=False)


def row(
    record_id: str,
    passed: bool,
    *,
    intent: str = "bills",
    repeat: int = 1,
    error: str | None = None,
    latency: float = 1.0,
) -> dict[str, Any]:
    return {
        "model": "m1",
        "mode": "facts",
        "id": record_id,
        "intent": intent,
        "error": error,
        "latency_s": latency,
        "think": "off",
        "temperature": 0.0,
        "repeat": repeat,
        "passed": passed,
    }


@pytest.fixture(scope="module")
def ledger_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("ledger") / "finsight.db"
    conn = connect(path)
    apply_migrations(conn)
    seed_system_accounts(conn)
    conn.close()
    return path


# ------------------------------------------------------------- statistics


def test_wilson_interval_for_45_of_50_matches_the_hand_computed_value() -> None:
    low, high = es.wilson_interval(45, 50)
    assert low == pytest.approx(0.786398, abs=1e-6)
    assert high == pytest.approx(0.956524, abs=1e-6)


def test_wilson_interval_stays_inside_zero_and_one_at_the_ends() -> None:
    assert es.wilson_interval(0, 10)[0] == 0.0
    assert es.wilson_interval(10, 10)[1] == 1.0


@pytest.mark.parametrize(("passed", "total"), [(-1, 5), (6, 5), (0, 0)])
def test_wilson_interval_refuses_impossible_counts(passed: int, total: int) -> None:
    with pytest.raises(ValueError):
        es.wilson_interval(passed, total)


def test_p90_is_the_nearest_rank_value() -> None:
    assert es.nearest_rank_p90(list(range(1, 11))) == 9
    assert es.nearest_rank_p90([4.0]) == 4.0


def test_summary_counts_a_record_once_and_passes_it_only_if_every_repeat_passes() -> None:
    rows = [row("r1", True, repeat=1), row("r1", False, repeat=2), row("r1", True, repeat=3)]
    rows += [row(f"b{i}", i < 45, intent="rent") for i in range(50)]
    rows += [row("skip", False, error=ed.NOT_APPLICABLE)]
    (summary,) = es.summarize(rows)
    assert summary["n"] == 51
    assert summary["passed"] == 45
    assert summary["per_intent"]["rent"]["pass_rate"] == pytest.approx(45 / 50)
    assert summary["per_intent"]["bills"] == {"n": 1, "passed": 0, "pass_rate": 0.0}
    assert summary["ci95"] == pytest.approx(list(es.wilson_interval(45, 51)))


def test_summary_latency_mean_and_p90_cover_every_run() -> None:
    rows = [row("r1", True, latency=1.0), row("r1", True, repeat=2, latency=3.0)]
    (summary,) = es.summarize(rows)
    assert summary["latency_mean_s"] == 2.0
    assert summary["latency_p90_s"] == 3.0


# ------------------------------------------------------------- suite file


def test_the_example_suite_has_the_ten_configurations() -> None:
    entries = es.parse_suite(SUITE_EXAMPLE.read_text(encoding="utf-8"))
    assert len(entries) == 10
    by_name = {entry.name: entry for entry in entries}
    assert by_name["consistency"].temperature == 0.7
    assert by_name["consistency"].repeats == 3
    assert by_name["multi_turn"].mode == "both"


def test_suite_entries_reject_unknown_keys_and_bad_names() -> None:
    with pytest.raises(es.SuiteError, match="invalid suite"):
        es.parse_suite(json.dumps([{"name": "a", "data": "d.jsonl", "shuffle": True}]))
    with pytest.raises(es.SuiteError, match="invalid suite"):
        es.parse_suite(json.dumps([{"name": "has space", "data": "d.jsonl"}]))


def test_suite_refuses_duplicate_and_empty_entry_lists() -> None:
    with pytest.raises(es.SuiteError, match="duplicate"):
        es.parse_suite(json.dumps([{"name": "a", "data": "d.jsonl"}, {"name": "a", "data": "e.jsonl"}]))
    with pytest.raises(es.SuiteError, match="no entries"):
        es.parse_suite("[]")


def test_entry_command_line_carries_thinking_sampling_and_resume(tmp_path: Path) -> None:
    entry = es.SuiteEntry(
        name="consistency",
        data="dataset/eval.jsonl",
        mode="tools",
        think="on",
        temperature=0.7,
        repeats=3,
        sample_per_intent=5,
        seed=9,
    )
    argv = es.entry_argv(entry, ["m1", "m2"], tmp_path, resume=True, force=False)
    args = ed.parse_args(argv)
    assert (args.think, args.temperature, args.repeats, args.seed) == ("on", 0.7, 3, 9)
    assert (args.sample_per_intent, args.mode, args.models) == (5, "tools", ["m1", "m2"])
    assert args.resume is True
    assert args.results == tmp_path / "consistency.results.jsonl"


def test_main_refuses_a_non_loopback_url(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps([{"name": "a", "data": "d.jsonl"}]), encoding="utf-8")
    code = es.main(
        [
            "--suite",
            str(suite),
            "--models",
            "m1",
            "--out-dir",
            str(tmp_path / "out"),
            "--ollama-url",
            "http://example.com:11434",
        ]
    )
    assert code == 2
    assert "loopback" in capsys.readouterr().err


# ------------------------------------------------------------- running two entries


def _two_entries(tmp_path: Path, template: Path) -> list[es.SuiteEntry]:
    alpha = make_folder(tmp_path / "alpha_data", template, [record("a1", "Q-pass"), record("a2", "Q-fail")])
    beta = make_folder(tmp_path / "beta_data", template, [record("b1", "Q-pass")])
    text = json.dumps(
        [
            {"name": "alpha", "data": str(alpha), "mode": "facts"},
            {"name": "beta", "data": str(beta), "mode": "facts"},
        ]
    )
    return es.parse_suite(text)


def test_suite_runs_two_entries_and_summarises_each(tmp_path: Path, ledger_template: Path) -> None:
    entries = _two_entries(tmp_path, ledger_template)
    out = tmp_path / "out"
    out.mkdir()
    with client() as http:
        rows_by_entry = es.run_suite(entries, ["m1"], out, http, resume=False, force=False)
    summary = es.build_summary(entries, rows_by_entry)
    by_name = {entry["name"]: entry["summaries"][0] for entry in summary["entries"]}
    assert (by_name["alpha"]["n"], by_name["alpha"]["passed"]) == (2, 1)
    assert (by_name["beta"]["n"], by_name["beta"]["passed"]) == (1, 1)
    assert by_name["alpha"]["ci95"] == pytest.approx(list(es.wilson_interval(1, 2)))
    report = es.render_suite_report(summary)
    assert "| alpha | m1 | facts | off | 0.0 | 1 | 2 | 1 | 50.0% |" in report
    assert (out / "alpha.results.jsonl").is_file()


def test_suite_resume_keeps_finished_runs_and_refuses_overwrite(
    tmp_path: Path, ledger_template: Path
) -> None:
    entries = _two_entries(tmp_path, ledger_template)
    out = tmp_path / "out"
    out.mkdir()
    with client() as http:
        first = es.run_suite(entries, ["m1"], out, http, resume=False, force=False)
        again = es.run_suite(entries, ["m1"], out, http, resume=True, force=False)
        assert [len(rows) for rows in again.values()] == [len(rows) for rows in first.values()]
        with pytest.raises(ed.EvalDatasetError, match="--resume"):
            es.run_suite(entries, ["m1"], out, http, resume=False, force=False)


def test_suite_refuses_a_missing_dataset_before_running_anything(tmp_path: Path) -> None:
    entries = es.parse_suite(json.dumps([{"name": "gone", "data": str(tmp_path / "none.jsonl")}]))
    with pytest.raises(es.SuiteError, match="not found"):
        es.run_suite(entries, ["m1"], tmp_path, client(), resume=False, force=False)
