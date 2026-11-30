"""Run a suite of dataset evaluations from one JSON file and report pass rates with 95% Wilson intervals.

Run from the backend folder:
    uv run python scripts/eval_suite.py --suite scripts/suites/ten_ways.example.json --models qwen3.5:2b \
        --out-dir suite_out

The suite file is a JSON list. Each entry names one eval_dataset run (data, mode, think, temperature, repeats,
sample_per_intent, seed). Entries run through eval_dataset's own functions, so --resume and the results format
match eval_dataset. A record passes only if every repeat passes. Output in --out-dir: suite_report.md and
suite_summary.json, scores only: no answer text and no ledger figures.
"""

import argparse
import json
import math
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ai.ollama_provider import is_local_url  # noqa: E402
from scripts import eval_dataset as ed  # noqa: E402
from scripts import model_eval as me  # noqa: E402

Row = dict[str, Any]
Z_95 = 1.959963984540054  # two-sided 95% quantile of the standard normal
PERCENTILE = 90
NAME_PATTERN = r"^[A-Za-z0-9_-]+$"
REPORT_NAME = "suite_report.md"
SUMMARY_NAME = "suite_summary.json"
SUMMARY_HEADER = (
    "| Entry | Model | Mode | Think | Temperature | Repeats | Records | Passed | Pass rate | 95% CI "
    "| Mean latency (s) | p90 latency (s) |"
)
SUMMARY_RULE = "|" + "---|" * 12


class SuiteError(Exception):
    """The suite file or the run cannot be used. The message says what to fix."""


class SuiteEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME_PATTERN)
    data: str = Field(min_length=1)
    mode: Literal["facts", "tools", "both"] = "both"
    think: Literal["off", "on"] = ed.DEFAULT_THINK
    temperature: float = Field(default=ed.DEFAULT_TEMPERATURE, ge=0)
    repeats: int = Field(default=ed.DEFAULT_REPEATS, ge=1)
    sample_per_intent: int | None = Field(default=None, ge=1)
    seed: int = ed.SAMPLE_SEED


def parse_suite(text: str) -> list[SuiteEntry]:
    """A JSON list of entries. Names are unique, because each entry writes files named after it."""
    try:
        entries = TypeAdapter(list[SuiteEntry]).validate_json(text)
    except ValidationError as error:
        fields = sorted({".".join(str(part) for part in err["loc"]) or "json" for err in error.errors()})
        raise SuiteError(f"invalid suite ({', '.join(fields)})") from None
    if not entries:
        raise SuiteError("the suite has no entries")
    names = [entry.name for entry in entries]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise SuiteError(f"duplicate entry names: {', '.join(duplicates)}")
    return entries


def wilson_interval(passed: int, total: int) -> tuple[float, float]:
    """Wilson score interval for a pass rate at 95% confidence. Needs 0 <= passed <= total and total >= 1."""
    if total < 1 or not 0 <= passed <= total:
        raise ValueError("wilson_interval needs 0 <= passed <= total and total >= 1")
    rate = passed / total
    z_squared = Z_95 * Z_95
    denominator = 1 + z_squared / total
    centre = (rate + z_squared / (2 * total)) / denominator
    half_width = Z_95 * math.sqrt(rate * (1 - rate) / total + z_squared / (4 * total * total)) / denominator
    low = 0.0 if passed == 0 else max(0.0, centre - half_width)
    high = 1.0 if passed == total else min(1.0, centre + half_width)
    return low, high


def nearest_rank_p90(values: Sequence[float]) -> float:
    """The value at rank ceil(90% of n), computed in integers so 90% of 10 is exactly 9."""
    ordered = sorted(values)
    rank = (PERCENTILE * len(ordered) + 99) // 100
    return ordered[rank - 1]


def summarize(rows: Sequence[Row]) -> list[Row]:
    """One summary per model and mode. A record passes only if every repeat passes. Records skipped as not
    applicable are left out. Latency covers every scored run, repeats included."""
    runs = [row for row in rows if row["error"] != ed.NOT_APPLICABLE]
    records = ed.collapse_repeats(runs)
    summaries: list[Row] = []
    for model, mode in dict.fromkeys((row["model"], row["mode"]) for row in records):
        mine = [row for row in records if (row["model"], row["mode"]) == (model, mode)]
        latencies = [row["latency_s"] for row in runs if (row["model"], row["mode"]) == (model, mode)]
        passed = sum(bool(row["passed"]) for row in mine)
        low, high = wilson_interval(passed, len(mine))
        per_intent: Row = {}
        for intent in sorted({row["intent"] for row in mine}):
            members = [row for row in mine if row["intent"] == intent]
            hits = sum(bool(row["passed"]) for row in members)
            per_intent[intent] = {"n": len(members), "passed": hits, "pass_rate": hits / len(members)}
        summaries.append(
            {
                "model": model,
                "mode": mode,
                "n": len(mine),
                "passed": passed,
                "pass_rate": passed / len(mine),
                "ci95": [low, high],
                "per_intent": per_intent,
                "latency_mean_s": round(statistics.fmean(latencies), 3),
                "latency_p90_s": nearest_rank_p90(latencies),
            }
        )
    return summaries


def entry_argv(
    entry: SuiteEntry, models: Sequence[str], out_dir: Path, resume: bool, force: bool
) -> list[str]:
    """The eval_dataset command line for one suite entry, with its results and report inside out_dir."""
    argv = [
        "--data", entry.data,
        "--models", ",".join(models),
        "--mode", entry.mode,
        "--think", entry.think,
        "--temperature", str(entry.temperature),
        "--repeats", str(entry.repeats),
        "--seed", str(entry.seed),
        "--out", str(out_dir / f"{entry.name}.md"),
        "--results", str(out_dir / f"{entry.name}.results.jsonl"),
    ]  # fmt: skip
    if entry.sample_per_intent is not None:
        argv += ["--sample-per-intent", str(entry.sample_per_intent)]
    if resume:
        argv.append("--resume")
    if force:
        argv.append("--force")
    return argv


def run_suite(
    entries: Sequence[SuiteEntry],
    models: Sequence[str],
    out_dir: Path,
    client: httpx.Client,
    *,
    resume: bool,
    force: bool,
) -> dict[str, list[Row]]:
    """Runs every entry in order and returns each entry's result rows. Missing datasets are found first."""
    for entry in entries:
        if not Path(entry.data).is_file():
            raise SuiteError(f"entry {entry.name!r}: the dataset file was not found")
    rows_by_entry: dict[str, list[Row]] = {}
    for entry in entries:
        args = ed.parse_args(entry_argv(entry, models, out_dir, resume, force))
        ed.run_evaluation(args, client)
        rows = ed.read_results(args.results)
        args.out.write_text(ed.render_report(rows), encoding="utf-8")
        rows_by_entry[entry.name] = rows
    return rows_by_entry


def build_summary(entries: Sequence[SuiteEntry], rows_by_entry: dict[str, list[Row]]) -> Row:
    return {
        "entries": [
            {**entry.model_dump(), "summaries": summarize(rows_by_entry[entry.name])} for entry in entries
        ]
    }


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _entry_rows(entry: Row) -> list[str]:
    if not entry["summaries"]:
        return [f"| {entry['name']} | no scored records | | | | | | | | | | |"]
    lines = []
    for item in entry["summaries"]:
        low, high = item["ci95"]
        lines.append(
            f"| {entry['name']} | {item['model']} | {item['mode']} | {entry['think']} "
            f"| {entry['temperature']} | {entry['repeats']} | {item['n']} | {item['passed']} "
            f"| {_pct(item['pass_rate'])} | {_pct(low)} to {_pct(high)} "
            f"| {item['latency_mean_s']:.1f} | {item['latency_p90_s']:.1f} |"
        )
    return lines


def _intent_table(entry: Row) -> list[str]:
    if not entry["summaries"]:
        return []
    intents = sorted({intent for item in entry["summaries"] for intent in item["per_intent"]})
    header = "| Intent | " + " | ".join(f"{i['model']} {i['mode']}" for i in entry["summaries"]) + " |"
    lines = [f"### {entry['name']}", "", header, "|" + "---|" * (len(entry["summaries"]) + 1)]
    for intent in intents:
        cells = []
        for item in entry["summaries"]:
            stats = item["per_intent"].get(intent)
            cells.append("n/a" if stats is None else f"{_pct(stats['pass_rate'])} ({stats['n']})")
        lines.append(f"| {intent} | " + " | ".join(cells) + " |")
    return [*lines, ""]


def render_suite_report(summary: Row) -> str:
    lines = [
        "# FinSight eval suite",
        "",
        "A record passes only if every repeat passes. The 95% interval is a Wilson score interval on the "
        "pass rate. Scores only: no answer text or ledger figures are written here.",
        "",
        "## Summary",
        "",
        SUMMARY_HEADER,
        SUMMARY_RULE,
    ]
    for entry in summary["entries"]:
        lines.extend(_entry_rows(entry))
    lines.extend(["", "## Per-intent pass rates (records)", ""])
    for entry in summary["entries"]:
        lines.extend(_intent_table(entry))
    return "\n".join(lines) + "\n"


def _models(value: str) -> list[str]:
    models = [item.strip() for item in value.split(",") if item.strip()]
    if not models:
        raise argparse.ArgumentTypeError("give at least one model name")
    return models


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run an eval suite and report pass rates with 95% intervals."
    )
    parser.add_argument("--suite", required=True, type=Path, help="suite JSON: a list of entries")
    parser.add_argument("--models", required=True, type=_models, help="comma-separated model names")
    parser.add_argument("--out-dir", required=True, type=Path, help="folder for results, report and summary")
    parser.add_argument("--ollama-url", default=me.DEFAULT_OLLAMA_URL, help="loopback Ollama URL only")
    parser.add_argument("--resume", action="store_true", help="skip finished runs; retry failed ones")
    parser.add_argument("--force", action="store_true", help="overwrite non-empty results files")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not is_local_url(args.ollama_url):
        print("eval_suite: refusing --ollama-url; use an http(s) loopback address.", file=sys.stderr)
        return 2
    if not args.suite.is_file():
        print("eval_suite: the suite file was not found.", file=sys.stderr)
        return 1
    try:
        entries = parse_suite(args.suite.read_text(encoding="utf-8"))
        args.out_dir.mkdir(parents=True, exist_ok=True)
        client = httpx.Client(
            base_url=args.ollama_url,
            timeout=me.REQUEST_TIMEOUT_SECONDS,
            trust_env=False,
            follow_redirects=False,
        )
        with client:
            rows_by_entry = run_suite(
                entries, args.models, args.out_dir, client, resume=args.resume, force=args.force
            )
        summary = build_summary(entries, rows_by_entry)
        (args.out_dir / REPORT_NAME).write_text(render_suite_report(summary), encoding="utf-8")
        (args.out_dir / SUMMARY_NAME).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (SuiteError, ed.EvalDatasetError) as error:
        print(f"eval_suite: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("eval_suite: a file could not be read or written.", file=sys.stderr)
        return 1
    print(f"eval_suite: wrote {REPORT_NAME} and {SUMMARY_NAME} for {len(entries)} entries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
