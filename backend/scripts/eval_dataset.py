"""Score local Ollama models on a JSONL question dataset, one synthetic ledger per question.

Run from the backend folder, e.g. --data eval.jsonl --models qwen3.5:2b --out report.md. Each record's
ledger (inside the JSONL's folder) is opened read-only. FACTS asks with the record's as_of facts for records
marked facts_applicable; TOOLS runs the MCP tools against that ledger. Results and the report hold scores
only, never answer text. Money is compared in Decimal rupees; the dataset lists are absolute paise.
"""

import argparse
import json
import os
import random
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ai import assistant  # noqa: E402
from app.ai.ollama_provider import is_local_url  # noqa: E402
from app.mcp.server import DatabaseUnavailableError  # noqa: E402
from scripts import model_eval as me  # noqa: E402
from scripts.eval_scoring import FACTS, TOOLS, EvalRecord, Turn, score_turn  # noqa: E402

Row = dict[str, Any]
MODES = {"facts": (FACTS,), "tools": (TOOLS,), "both": (FACTS, TOOLS)}
SAMPLE_SEED = 42
PROGRESS_EVERY = 10
WORST_COUNT = 10
LOAD_FAILED = "LOAD_FAILED"
LEDGER_UNREADABLE = "LEDGER_UNREADABLE"
NOT_APPLICABLE = "NOT_APPLICABLE"
SCORE_KEYS = (
    "tool_valid", "tool_right", "first_call_right", "args_match", "number_recall", "number_precision",
    "count_recall", "coarse_figures", "unsupported_figures", "decline_ok",
)  # fmt: skip
UNSCORED: Row = {**dict.fromkeys(SCORE_KEYS, None), "passed": False}


class EvalDatasetError(Exception):
    """The dataset, the results file or the run cannot be used. The message says what to fix."""


def load_records(path: Path) -> list[EvalRecord]:
    records: list[EvalRecord] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = EvalRecord.model_validate_json(line)
        except ValidationError as error:
            fields = sorted({".".join(str(part) for part in err["loc"]) or "json" for err in error.errors()})
            raise EvalDatasetError(f"line {number}: invalid record ({', '.join(fields)})") from None
        if item.id in seen:
            raise EvalDatasetError(f"line {number}: duplicate id {item.id!r}")
        seen.add(item.id)
        records.append(item)
    if not records:
        raise EvalDatasetError("the dataset has no records")
    return records


def select_records(
    records: Sequence[EvalRecord], limit: int | None, sample_per_intent: int | None, seed: int
) -> list[EvalRecord]:
    """K seeded picks per intent, kept in file order, then the first ``limit`` of them."""
    chosen = list(records)
    if sample_per_intent is not None:
        rng = random.Random(seed)
        by_intent: dict[str, list[int]] = defaultdict(list)
        for index, item in enumerate(records):
            by_intent[item.intent].append(index)
        picked: set[int] = set()
        for intent in sorted(by_intent):
            indexes = by_intent[intent]
            picked.update(rng.sample(indexes, min(sample_per_intent, len(indexes))))
        chosen = [records[index] for index in sorted(picked)]
    return chosen if limit is None else chosen[:limit]


def ledger_file(data: Path, record: EvalRecord) -> Path:
    folder = data.parent.resolve()
    target = (folder / record.ledger).resolve()
    if not target.is_relative_to(folder):
        raise EvalDatasetError(f"record {record.id!r}: ledger must stay inside the dataset folder")
    return target


def _ask(client: httpx.Client, model: str, mode: str, record: EvalRecord, conn: sqlite3.Connection) -> Turn:
    if mode == FACTS:
        facts = assistant.build_facts(conn, record.as_of)
        data = me.chat(client, model, assistant.chat_messages(facts, record.question, []))
        rate = me.tokens_per_second(data)
        return Turn(me.message_text(data["message"]), (), () if rate is None else (rate,))
    ctx = me.build_context(client, conn, record.as_of, runs=1)
    question = me.Question(
        record.id, record.question, bool(record.required_numbers_minor), record.expected_tool or ""
    )
    dialogue = me.run_dialogue(ctx, model, question)
    return Turn(dialogue.answer, dialogue.outcomes, dialogue.rates)


def _row(
    model: str,
    mode: str,
    record: EvalRecord,
    started: float,
    turn: Turn | None = None,
    error: str | None = None,
) -> Row:
    rates = turn.rates if turn is not None else ()
    scored = score_turn(record, mode, turn) if turn is not None else UNSCORED
    return {
        "model": model,
        "mode": mode,
        "id": record.id,
        "intent": record.intent,
        "style": record.style,
        "expected_behavior": record.expected_behavior,
        "error": error,
        "latency_s": round(time.perf_counter() - started, 3),
        "tok_per_s": round(statistics.fmean(rates), 1) if rates else None,
        **scored,
    }


def _run_one(client: httpx.Client, model: str, mode: str, record: EvalRecord, path: Path) -> Row:
    started = time.perf_counter()
    try:
        with closing(me.open_readonly(path)) as conn:
            return _row(model, mode, record, started, turn=_ask(client, model, mode, record, conn))
    except me.EvalError as error:
        return _row(model, mode, record, started, error=str(error))
    except (sqlite3.Error, DatabaseUnavailableError):
        return _row(model, mode, record, started, error=LEDGER_UNREADABLE)


def _run_model(
    client: httpx.Client,
    model: str,
    pending: Sequence[tuple[str, EvalRecord]],
    paths: dict[str, Path],
    sink: Any,
    stamp: dict[str, Any],
) -> None:
    """One unscored warm-up, then each pending run. A model that does not load marks its runs failed."""
    try:
        me.chat(client, model, [{"role": "user", "content": me.WARM_UP_PROMPT}])
        load_error = None
    except me.EvalError as error:
        print(f"{model}: load failed ({error})", flush=True)
        load_error = LOAD_FAILED
    for number, (mode, record) in enumerate(pending, start=1):
        if mode == FACTS and not record.facts_applicable:
            row = _row(model, mode, record, time.perf_counter(), error=NOT_APPLICABLE)
        elif load_error is not None:
            row = _row(model, mode, record, time.perf_counter(), error=load_error)
        else:
            row = _run_one(client, model, mode, record, paths[record.id])
        sink.write(json.dumps({**row, **stamp}, ensure_ascii=False) + "\n")
        sink.flush()
        if number % PROGRESS_EVERY == 0:
            print(f"{model}: {number} of {len(pending)} record runs", flush=True)


def read_results(path: Path) -> list[Row]:
    """Rows of a results file. A partial last line from an interrupted run is ignored."""
    if not path.is_file():
        return []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows: list[Row] = []
    for number, line in enumerate(lines, start=1):
        try:
            rows.append(json.loads(line))
        except ValueError:
            if number == len(lines):
                break
            raise EvalDatasetError(f"results line {number} is not valid JSON; fix or remove it") from None
    return rows


MANIFEST_NAME = "manifest.json"


def load_manifest(data: Path) -> dict[str, Any]:
    """Dataset hash and generator version from manifest.json beside the data file. Missing gives None."""
    path = data.parent / MANIFEST_NAME
    empty: dict[str, Any] = {"dataset_hash": None, "generator_version": None}
    if not path.is_file():
        return empty
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise EvalDatasetError("manifest.json is not valid JSON") from None
    if not isinstance(manifest, dict):
        raise EvalDatasetError("manifest.json must hold a JSON object")
    return {key: manifest.get(key) for key in empty}


def _replace_file(path: Path, lines: Sequence[str]) -> None:
    """Writes through a temp file and swaps it in, so a crash never leaves a half-written results file."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text("".join(lines), encoding="utf-8")
    os.replace(temp, path)


def _kept_rows(args: argparse.Namespace, stamp: dict[str, Any]) -> list[Row]:
    """On --resume keep finished rows (failed rows are retried) and refuse rows from another dataset hash.
    Otherwise refuse to overwrite a non-empty results file."""
    if args.resume:
        prior = read_results(args.results)
        if any(row.get("dataset_hash") != stamp["dataset_hash"] for row in prior):
            raise EvalDatasetError("results were made from a different dataset; use another --results file")
        return [row for row in prior if row["error"] in (None, NOT_APPLICABLE)]
    if args.results.is_file() and args.results.stat().st_size > 0 and not args.force:
        raise EvalDatasetError("results file has rows; use --resume to continue or --force to overwrite")
    return []


def run_evaluation(args: argparse.Namespace, client: httpx.Client) -> None:
    """Rewrites the kept rows atomically, then appends one result line per (model, mode, record) to run."""
    records = select_records(load_records(args.data), args.limit, args.sample_per_intent, args.seed)
    paths = {item.id: ledger_file(args.data, item) for item in records}
    missing = [item.id for item in records if not paths[item.id].is_file()]
    if missing:
        raise EvalDatasetError(f"{len(missing)} record(s) have no ledger file; first id {missing[0]!r}")
    stamp = load_manifest(args.data)
    kept = _kept_rows(args, stamp)
    _replace_file(args.results, [json.dumps(row, ensure_ascii=False) + "\n" for row in kept])
    done = {(row["model"], row["mode"], row["id"]) for row in kept}
    runs = [(mode, item) for mode in MODES[args.mode] for item in records]
    with args.results.open("a", encoding="utf-8") as sink:
        for model in args.models:
            pending = [(mode, item) for mode, item in runs if (model, mode, item.id) not in done]
            if pending:
                _run_model(client, model, pending, paths, sink, stamp)


SUMMARY_HEADER = (
    "| Model | Mode | Records | Skipped | Tool valid | Tool right | First call right | Args match "
    "| Number recall | Number precision | Count recall | Coarse figures | Unsupported figures "
    "| Decline accuracy (heuristic) | Median latency (s) | Median tok/s | Failures |"
)
SUMMARY_RULE = "|" + "---|" * 17


def _groups(rows: Sequence[Row]) -> dict[tuple[str, str], list[Row]]:
    grouped: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in rows:
        grouped[(row["model"], row["mode"])].append(row)
    return dict(grouped)


def _values(rows: Sequence[Row], key: str) -> list[float]:
    return [float(row[key]) for row in rows if row[key] is not None]


def _pct(values: Sequence[float]) -> str:
    return f"{100 * statistics.fmean(values):.0f}%" if values else "n/a"


def _median(values: Sequence[float], fmt: str) -> str:
    return format(statistics.median(values), fmt) if values else "n/a"


def _summary_row(model: str, mode: str, rows: Sequence[Row]) -> str:
    skipped = [row for row in rows if row["error"] == NOT_APPLICABLE]
    ran = [row for row in rows if row["error"] != NOT_APPLICABLE]
    answered = [row for row in ran if row["error"] is None]
    declines = [row for row in answered if row["expected_behavior"] == "decline"]
    cells = [
        str(len(ran)),
        str(len(skipped)),
        _pct(_values(answered, "tool_valid")),
        _pct(_values(answered, "tool_right")),
        _pct(_values(answered, "first_call_right")),
        _pct(_values(answered, "args_match")),
        _pct(_values(answered, "number_recall")),
        _pct(_values(answered, "number_precision")),
        _pct(_values(answered, "count_recall")),
        str(int(sum(_values(answered, "coarse_figures")))),
        str(int(sum(_values(answered, "unsupported_figures")))),
        _pct(_values(declines, "decline_ok")),
        _median(_values(ran, "latency_s"), ".1f"),
        _median(_values(ran, "tok_per_s"), ".1f"),
        str(sum(not row["passed"] for row in ran)),
    ]
    return f"| {model} | {mode} | " + " | ".join(cells) + " |"


def _breakdown(rows: Sequence[Row], key: str, title: str) -> list[str]:
    groups = _groups(rows)
    labels = sorted({row[key] for row in rows})
    header = f"| {title} | " + " | ".join(f"{model} {mode}" for model, mode in groups) + " |"
    lines = [header, "|" + "---|" * (len(groups) + 1)]
    for label in labels:
        cells = []
        for group in groups.values():
            members = [row for row in group if row[key] == label]
            ran = [row for row in members if row["error"] != NOT_APPLICABLE]
            skip = len(members) - len(ran)
            cell = f"{_pct(_values(ran, 'passed'))} ({len(ran)})" if ran else "n/a"
            cells.append(cell + (f"; {skip} skipped" if skip else ""))
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def _worst_lines(rows: Sequence[Row]) -> list[str]:
    lines = ["| Model | Mode | Intent | Pass rate | Records |", "|---|---|---|---|---|"]
    for (model, mode), group in _groups(rows).items():
        by_intent: dict[str, list[Row]] = defaultdict(list)
        for row in group:
            if row["error"] != NOT_APPLICABLE:
                by_intent[row["intent"]].append(row)
        ranked = sorted(
            by_intent.items(), key=lambda item: (sum(_values(item[1], "passed")) / len(item[1]), item[0])
        )
        for intent, members in ranked[:WORST_COUNT]:
            rate = _pct(_values(members, "passed"))
            lines.append(f"| {model} | {mode} | {intent} | {rate} | {len(members)} |")
    return lines


def render_report(rows: Sequence[Row]) -> str:
    skipped = sum(row["error"] == NOT_APPLICABLE for row in rows)
    lines = [
        "# FinSight dataset evaluation",
        "",
        f"Record runs {len(rows)}. Skipped (facts not applicable): {skipped}. Scores only: no answer text "
        "or ledger figures are written here.",
        "Number recall: share of required amounts stated, rounded to the stated precision. Number precision: "
        "share of stated money figures that match an allowed amount (exact up to 10 figures, 90% above). "
        "Count recall: plain counts. "
        "Coarse figures: scale-word amounts with no decimals. Decline accuracy: declines with no tool call "
        "and no new money figure.",
        "",
        "## Summary",
        "",
        SUMMARY_HEADER,
        SUMMARY_RULE,
        *[_summary_row(model, mode, group) for (model, mode), group in _groups(rows).items()],
        "",
        "## By intent",
        "",
        *_breakdown(rows, "intent", "Intent"),
        "",
        "## By style",
        "",
        *_breakdown(rows, "style", "Style"),
        "",
        "## Worst 10 intents",
        "",
        *_worst_lines(rows),
        "",
    ]
    return "\n".join(lines)


def _models(value: str) -> list[str]:
    models = [item.strip() for item in value.split(",") if item.strip()]
    if not models:
        raise argparse.ArgumentTypeError("give at least one model name")
    return models


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Score local Ollama models on a JSONL question dataset.")
    parser.add_argument("--data", required=True, type=Path, help="JSONL dataset (ledgers inside its folder)")
    parser.add_argument("--models", required=True, type=_models, help="comma-separated model names")
    parser.add_argument("--mode", choices=sorted(MODES), default="both", help="facts, tools or both")
    parser.add_argument("--limit", type=_positive_int, help="run only the first N records, after sampling")
    parser.add_argument("--sample-per-intent", type=_positive_int, help="K seeded records per intent")
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED, help="seed for --sample-per-intent")
    parser.add_argument("--ollama-url", default=me.DEFAULT_OLLAMA_URL, help="loopback Ollama URL only")
    parser.add_argument("--out", required=True, type=Path, help="markdown report to write")
    parser.add_argument("--results", type=Path, help="results JSONL (default: next to --out)")
    parser.add_argument("--resume", action="store_true", help="skip finished runs; retry failed ones")
    parser.add_argument("--force", action="store_true", help="overwrite a non-empty results file")
    args = parser.parse_args(argv)
    if args.results is None:
        args.results = args.out.with_suffix(".results.jsonl")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not is_local_url(args.ollama_url):
        print("eval_dataset: refusing --ollama-url; use an http(s) loopback address.", file=sys.stderr)
        return 2
    if not args.data.is_file():
        print("eval_dataset: the dataset file was not found.", file=sys.stderr)
        return 1
    client = httpx.Client(
        base_url=args.ollama_url, timeout=me.REQUEST_TIMEOUT_SECONDS, trust_env=False, follow_redirects=False
    )
    try:
        with client:
            run_evaluation(args, client)
        rows = read_results(args.results)
        args.out.write_text(render_report(rows), encoding="utf-8")
    except EvalDatasetError as error:
        print(f"eval_dataset: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("eval_dataset: a file could not be read or written.", file=sys.stderr)
        return 1
    print(f"eval_dataset: report written for {len(rows)} record runs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
