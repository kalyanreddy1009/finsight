"""Score local Ollama models on a JSONL question dataset, one synthetic ledger per question.

Run from the backend folder, e.g. --data eval.jsonl --models qwen3.5:2b --out report.md. Each record's
ledger (inside the JSONL's folder) is opened read-only. FACTS asks with the record's as_of facts for records
marked facts_applicable; TOOLS runs the MCP tools against that ledger. Results and the report hold scores
only, never answer text. Money is compared in Decimal rupees; the dataset lists are absolute paise.

--think on turns on model thinking; --temperature and --repeats set sampling. Each repeat uses seed+N and a
record passes only if every repeat passes. Records with history get those earlier turns first. With
--save-trajectories, each passing run's full exchange is written too, but only for a synthetic dataset.
With --save-all-answers PATH, every scored turn is written as one JSON line (answer text and tool calls),
passed or not; it is off by default.
"""

import argparse
import hashlib
import json
import math
import os
import random
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import ExitStack, closing
from dataclasses import dataclass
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
DEFAULT_THINK = "off"
THINK_CHOICES = ("off", "on")
DEFAULT_TEMPERATURE = 0.0
DEFAULT_REPEATS = 1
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


def prompt_sha256(template: str) -> str:
    return hashlib.sha256(template.encode("utf-8")).hexdigest()


DEFAULT_PROMPT_SHA256 = prompt_sha256(me.TOOL_PROMPT)


class EvalDatasetError(Exception):
    """The dataset, the results file or the run cannot be used. The message says what to fix."""


@dataclass(frozen=True)
class Job:
    """One record run in one mode. ``repeat`` counts from 1."""

    mode: str
    record: EvalRecord
    repeat: int


@dataclass(frozen=True)
class Settings:
    """Run-wide choices from the command line. ``seed`` is the first repeat's Ollama seed."""

    think: str
    temperature: float
    seed: int
    repeats: int
    system_prompt: str | None = None  # None means TOOL_PROMPT; used in TOOLS mode only


def settings_prompt_sha256(settings: Settings) -> str:
    """Hash of the system prompt a TOOLS run sends: the file's template, or TOOL_PROMPT by default."""
    if settings.system_prompt is None:
        return DEFAULT_PROMPT_SHA256
    return prompt_sha256(settings.system_prompt)


def sampling_for(settings: Settings, job: Job) -> me.Sampling:
    return me.Sampling(
        think=settings.think == "on", temperature=settings.temperature, seed=settings.seed + job.repeat - 1
    )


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


def _quota_records(
    records: Sequence[EvalRecord],
    intent_quota: Mapping[str, int],
    seed: int,
    exclude_sample_per_intent: int | None,
) -> list[EvalRecord]:
    """K seeded picks for each quota intent only, skipping the records the excluded sample would pick."""
    excluded: set[str] = set()
    if exclude_sample_per_intent is not None:
        excluded = {item.id for item in select_records(records, None, exclude_sample_per_intent, seed)}
    by_intent: dict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(records):
        by_intent[item.intent].append(index)
    for intent in sorted(intent_quota):
        if intent not in by_intent:
            raise EvalDatasetError(
                f"--intent-quota names intent {intent!r}, which has no records in the dataset"
            )
    rng = random.Random(seed)
    picked: set[int] = set()
    for intent in sorted(intent_quota):
        indexes = [index for index in by_intent[intent] if records[index].id not in excluded]
        picked.update(rng.sample(indexes, min(intent_quota[intent], len(indexes))))
    return [records[index] for index in sorted(picked)]


def select_records(
    records: Sequence[EvalRecord],
    limit: int | None,
    sample_per_intent: int | None,
    seed: int,
    intent_quota: Mapping[str, int] | None = None,
    exclude_sample_per_intent: int | None = None,
) -> list[EvalRecord]:
    """K seeded picks per intent, kept in file order, then the first ``limit`` of them.
    With ``intent_quota``, K seeded picks for each named intent only, skipping the records
    ``exclude_sample_per_intent`` would pick."""
    if intent_quota is not None:
        quota_chosen = _quota_records(records, intent_quota, seed, exclude_sample_per_intent)
        return quota_chosen if limit is None else quota_chosen[:limit]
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


def _ask(client: httpx.Client, model: str, job: Job, settings: Settings, conn: sqlite3.Connection) -> Turn:
    record = job.record
    sampling = sampling_for(settings, job)
    history = [turn.model_dump() for turn in record.history]
    if job.mode == FACTS:
        facts = assistant.build_facts(conn, record.as_of)
        messages = assistant.chat_messages(facts, record.question, history)
        data = me.chat(client, model, messages, sampling=sampling)
        rate = me.tokens_per_second(data)
        exchange = (*messages, me.transcript_entry(data["message"], sampling))
        return Turn(me.message_text(data["message"]), (), () if rate is None else (rate,), exchange)
    ctx = me.build_context(client, conn, record.as_of, runs=1)
    question = me.Question(
        record.id, record.question, bool(record.required_numbers_minor), record.expected_tool or ""
    )
    dialogue = me.run_dialogue(ctx, model, question, sampling, history, system_prompt=settings.system_prompt)
    return Turn(dialogue.answer, dialogue.outcomes, dialogue.rates, dialogue.messages, dialogue.tools)


def _row(
    model: str,
    job: Job,
    settings: Settings,
    started: float,
    turn: Turn | None = None,
    error: str | None = None,
) -> Row:
    rates = turn.rates if turn is not None else ()
    scored = score_turn(job.record, job.mode, turn) if turn is not None else UNSCORED
    return {
        "model": model,
        "mode": job.mode,
        "id": job.record.id,
        "intent": job.record.intent,
        "style": job.record.style,
        "expected_behavior": job.record.expected_behavior,
        "error": error,
        "latency_s": round(time.perf_counter() - started, 3),
        "tok_per_s": round(statistics.fmean(rates), 1) if rates else None,
        "think": settings.think,
        "temperature": settings.temperature,
        "seed": settings.seed,
        "repeat": job.repeat,
        "prompt_sha256": settings_prompt_sha256(settings) if job.mode == TOOLS else None,
        **scored,
    }


def _run_one(
    client: httpx.Client, model: str, job: Job, settings: Settings, path: Path
) -> tuple[Row, Turn | None]:
    started = time.perf_counter()
    try:
        with closing(me.open_readonly(path)) as conn:
            turn = _ask(client, model, job, settings, conn)
        return _row(model, job, settings, started, turn=turn), turn
    except me.EvalError as error:
        return _row(model, job, settings, started, error=str(error)), None
    except (sqlite3.Error, DatabaseUnavailableError):
        return _row(model, job, settings, started, error=LEDGER_UNREADABLE), None


def _trajectory(model: str, job: Job, settings: Settings, turn: Turn) -> Row:
    record = job.record
    return {
        "id": record.id,
        "intent": record.intent,
        "variant": record.variant,
        "model": model,
        "mode": job.mode,
        "think": settings.think,
        "messages": list(turn.messages),
        "tools": list(turn.tools),
    }


def _write_if_every_repeat_passed(
    trajectories: Any, model: str, group: Sequence[tuple[Row, Job, Turn | None]], settings: Settings
) -> None:
    """Pass^k for trajectories: a record's runs are kept only when all of its repeats passed."""
    if not all(row["passed"] for row, _, _ in group):
        return
    for _, job, turn in group:
        if turn is not None:
            trajectories.write(json.dumps(_trajectory(model, job, settings, turn), ensure_ascii=False) + "\n")
    trajectories.flush()


def _answer_line(model: str, job: Job, settings: Settings, row: Row, turn: Turn) -> Row:
    """One scored turn for --save-all-answers: its identity, pass or fail, the answer text and the calls."""
    return {
        "id": job.record.id,
        "intent": job.record.intent,
        "variant": job.record.variant,
        "model": model,
        "mode": job.mode,
        "think": settings.think,
        "repeat": job.repeat,
        "passed": row["passed"],
        "answer": turn.answer,
        "calls": [{"name": call.name, "arguments": call.arguments} for call in turn.outcomes],
    }


def _run_model(
    client: httpx.Client,
    model: str,
    pending: Sequence[Job],
    paths: dict[str, Path],
    sink: Any,
    stamp: dict[str, Any],
    settings: Settings,
    trajectories: Any | None,
    answers: Any | None,
) -> None:
    """One unscored warm-up, then each pending run. A model that does not load marks its runs failed.
    With trajectories given, a record's runs are written only when every one of its repeats passed.
    With answers given, every scored turn is written, passed or not."""
    try:
        me.chat(client, model, [{"role": "user", "content": me.WARM_UP_PROMPT}])
        load_error = None
    except me.EvalError as error:
        print(f"{model}: load failed ({error})", flush=True)
        load_error = LOAD_FAILED
    runs_by_record: dict[tuple[str, str], list[tuple[Row, Job, Turn | None]]] = defaultdict(list)
    for number, job in enumerate(pending, start=1):
        turn: Turn | None = None
        if job.mode == FACTS and not job.record.facts_applicable:
            row = _row(model, job, settings, time.perf_counter(), error=NOT_APPLICABLE)
        elif load_error is not None:
            row = _row(model, job, settings, time.perf_counter(), error=load_error)
        else:
            row, turn = _run_one(client, model, job, settings, paths[job.record.id])
        sink.write(json.dumps({**row, **stamp}, ensure_ascii=False) + "\n")
        sink.flush()
        if answers is not None and turn is not None:
            line = _answer_line(model, job, settings, row, turn)
            answers.write(json.dumps(line, ensure_ascii=False) + "\n")
            answers.flush()
        if trajectories is not None:
            group = runs_by_record[(job.mode, job.record.id)]
            group.append((row, job, turn))
            if len(group) == settings.repeats:
                _write_if_every_repeat_passed(trajectories, model, group, settings)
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


def _read_manifest(data: Path) -> dict[str, Any]:
    """manifest.json beside the data file, as a dict. A missing file gives an empty dict."""
    path = data.parent / MANIFEST_NAME
    if not path.is_file():
        return {}
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise EvalDatasetError("manifest.json is not valid JSON") from None
    if not isinstance(manifest, dict):
        raise EvalDatasetError("manifest.json must hold a JSON object")
    return manifest


def load_manifest(data: Path) -> dict[str, Any]:
    """Dataset hash and generator version from manifest.json beside the data file. Missing gives None."""
    manifest = _read_manifest(data)
    return {key: manifest.get(key) for key in ("dataset_hash", "generator_version")}


def is_synthetic_dataset(data: Path) -> bool:
    """Synthetic when manifest.json says "synthetic": true, or, without a "synthetic" key, when it has a
    generator_version. An explicit "synthetic": false always means not synthetic."""
    manifest = _read_manifest(data)
    if "synthetic" in manifest:
        return manifest["synthetic"] is True
    return manifest.get("generator_version") is not None


def _replace_file(path: Path, lines: Sequence[str]) -> None:
    """Writes through a temp file and swaps it in, so a crash never leaves a half-written results file."""
    temp = path.with_name(path.name + ".tmp")
    temp.write_text("".join(lines), encoding="utf-8")
    os.replace(temp, path)


def _identity(model: str, mode: str, record_id: str, think: str, repeat: int) -> tuple[Any, ...]:
    return (model, mode, record_id, think, repeat)


def _row_identity(row: Row) -> tuple[Any, ...]:
    """Rows from before think and repeat existed count as think off and repeat 1."""
    return _identity(
        row["model"], row["mode"], row["id"], row.get("think", DEFAULT_THINK), row.get("repeat", 1)
    )


def _kept_rows(args: argparse.Namespace, stamp: dict[str, Any], settings: Settings) -> list[Row]:
    """On --resume keep finished rows (failed rows are retried) and refuse rows from another dataset hash,
    temperature, seed or system prompt. Otherwise refuse to overwrite a non-empty results file."""
    if args.resume:
        prior = read_results(args.results)
        if any(row.get("dataset_hash") != stamp["dataset_hash"] for row in prior):
            raise EvalDatasetError("results were made from a different dataset; use another --results file")
        if any(float(row.get("temperature", DEFAULT_TEMPERATURE)) != settings.temperature for row in prior):
            raise EvalDatasetError("results were made at another temperature; use another --results file")
        if any(int(row.get("seed", SAMPLE_SEED)) != settings.seed for row in prior):
            raise EvalDatasetError("results were made with another seed; use another --results file")
        current_prompt = settings_prompt_sha256(settings)
        if any(
            row.get("prompt_sha256", DEFAULT_PROMPT_SHA256) != current_prompt
            for row in prior
            if row["mode"] == TOOLS
        ):
            raise EvalDatasetError("results were made with another prompt; use another --results file")
        return [row for row in prior if row["error"] in (None, NOT_APPLICABLE)]
    if args.results.is_file() and args.results.stat().st_size > 0 and not args.force:
        raise EvalDatasetError("results file has rows; use --resume to continue or --force to overwrite")
    return []


def _system_prompt(path: Path | None) -> str | None:
    """The --system-prompt-file template, checked before any model call. None when no file is given."""
    if path is None:
        return None
    try:
        return me.load_prompt_template(path)
    except ValueError as error:
        raise EvalDatasetError(str(error)) from None


def run_evaluation(args: argparse.Namespace, client: httpx.Client) -> None:
    """Rewrites the kept rows atomically, then appends one result line per (model, mode, record, repeat).
    With --save-trajectories, each passing run also appends a trajectory line."""
    system_prompt = _system_prompt(args.system_prompt_file)
    records = select_records(
        load_records(args.data),
        args.limit,
        args.sample_per_intent,
        args.seed,
        intent_quota=args.intent_quota,
        exclude_sample_per_intent=args.exclude_sample_per_intent,
    )
    paths = {item.id: ledger_file(args.data, item) for item in records}
    missing = [item.id for item in records if not paths[item.id].is_file()]
    if missing:
        raise EvalDatasetError(f"{len(missing)} record(s) have no ledger file; first id {missing[0]!r}")
    if args.save_trajectories is not None and not is_synthetic_dataset(args.data):
        raise EvalDatasetError(
            "trajectories are saved only for synthetic datasets; manifest.json must mark the folder "
            'synthetic ("synthetic": true, or a generator_version)'
        )
    if args.save_all_answers is not None and not is_synthetic_dataset(args.data):
        raise EvalDatasetError(
            "all answers are saved only for synthetic datasets; manifest.json must mark the folder "
            'synthetic ("synthetic": true, or a generator_version)'
        )
    stamp = load_manifest(args.data)
    settings = Settings(
        think=args.think,
        temperature=args.temperature,
        seed=args.seed,
        repeats=args.repeats,
        system_prompt=system_prompt,
    )
    kept = _kept_rows(args, stamp, settings)
    if kept and args.save_trajectories is not None:
        raise EvalDatasetError("trajectories must be saved in a fresh run; use --force")
    _replace_file(args.results, [json.dumps(row, ensure_ascii=False) + "\n" for row in kept])
    done = {_row_identity(row) for row in kept}
    jobs = [
        Job(mode, item, repeat)
        for mode in MODES[args.mode]
        for item in records
        for repeat in range(1, args.repeats + 1)
    ]
    with ExitStack() as stack:
        sink = stack.enter_context(args.results.open("a", encoding="utf-8"))
        trajectories = None
        if args.save_trajectories is not None:
            mode = "a" if args.resume else "w"
            trajectories = stack.enter_context(args.save_trajectories.open(mode, encoding="utf-8"))
        answers = None
        if args.save_all_answers is not None:
            mode = "a" if args.resume else "w"
            answers = stack.enter_context(args.save_all_answers.open(mode, encoding="utf-8"))
        for model in args.models:
            pending = [
                job
                for job in jobs
                if _identity(model, job.mode, job.record.id, settings.think, job.repeat) not in done
            ]
            if pending:
                _run_model(client, model, pending, paths, sink, stamp, settings, trajectories, answers)


def collapse_repeats(rows: Sequence[Row]) -> list[Row]:
    """One row per record. With repeats a record passes only if every repeat passed (pass^k). Its error is
    the first repeat's error, its latency the mean, and its scores come from the first repeat."""
    grouped: dict[tuple[Any, ...], list[Row]] = {}
    for row in rows:
        key = (row["model"], row["mode"], row["id"], row.get("think", DEFAULT_THINK))
        grouped.setdefault(key, []).append(row)
    collapsed: list[Row] = []
    for members in grouped.values():
        errors = [row["error"] for row in members if row["error"] is not None]
        collapsed.append(
            {
                **members[0],
                "passed": all(row["passed"] for row in members),
                "error": errors[0] if errors else None,
                "latency_s": round(statistics.fmean(row["latency_s"] for row in members), 3),
            }
        )
    return collapsed


SUMMARY_HEADER = (
    "| Model | Mode | Records | Skipped | Tool valid | Tool right | First call right | Args match "
    "| Number recall | Number precision | Count recall | Coarse figures | Unsupported figures "
    "| Decline accuracy (heuristic) | Median latency (s) | Median tok/s | Failures |"
)
SUMMARY_RULE = "|" + "---|" * 17


def _mode_label(mode: str, think: str) -> str:
    return mode if think == DEFAULT_THINK else f"{mode} (think {think})"


def _groups(rows: Sequence[Row]) -> dict[tuple[str, str, str], list[Row]]:
    grouped: dict[tuple[str, str, str], list[Row]] = defaultdict(list)
    for row in rows:
        grouped[(row["model"], row["mode"], row.get("think", DEFAULT_THINK))].append(row)
    return dict(grouped)


def _values(rows: Sequence[Row], key: str) -> list[float]:
    return [float(row[key]) for row in rows if row[key] is not None]


def _pct(values: Sequence[float]) -> str:
    return f"{100 * statistics.fmean(values):.0f}%" if values else "n/a"


def _median(values: Sequence[float], fmt: str) -> str:
    return format(statistics.median(values), fmt) if values else "n/a"


def _summary_row(model: str, mode: str, think: str, rows: Sequence[Row]) -> str:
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
    return f"| {model} | {_mode_label(mode, think)} | " + " | ".join(cells) + " |"


def _breakdown(rows: Sequence[Row], key: str, title: str) -> list[str]:
    groups = _groups(rows)
    labels = sorted({row[key] for row in rows})
    names = [f"{model} {_mode_label(mode, think)}" for model, mode, think in groups]
    header = f"| {title} | " + " | ".join(names) + " |"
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
    for (model, mode, think), group in _groups(rows).items():
        by_intent: dict[str, list[Row]] = defaultdict(list)
        for row in group:
            if row["error"] != NOT_APPLICABLE:
                by_intent[row["intent"]].append(row)
        ranked = sorted(
            by_intent.items(), key=lambda item: (sum(_values(item[1], "passed")) / len(item[1]), item[0])
        )
        for intent, members in ranked[:WORST_COUNT]:
            rate = _pct(_values(members, "passed"))
            lines.append(f"| {model} | {_mode_label(mode, think)} | {intent} | {rate} | {len(members)} |")
    return lines


def render_report(rows: Sequence[Row]) -> str:
    rows = collapse_repeats(rows)
    skipped = sum(row["error"] == NOT_APPLICABLE for row in rows)
    lines = [
        "# FinSight dataset evaluation",
        "",
        f"Records {len(rows)}. Skipped (facts not applicable): {skipped}. A record run several times "
        "(repeats) passes only if every run passes. Scores only: no answer text "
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
        *[_summary_row(model, mode, think, group) for (model, mode, think), group in _groups(rows).items()],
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


def _intent_quota(value: str) -> dict[str, int]:
    quota: dict[str, int] = {}
    for item in value.split(","):
        name, separator, count = item.partition("=")
        name = name.strip()
        if not separator or not name:
            raise argparse.ArgumentTypeError("use intent=K items, e.g. account_balances=47,transactions=26")
        if name in quota:
            raise argparse.ArgumentTypeError(f"intent {name!r} is given more than once")
        try:
            number = int(count)
        except ValueError:
            raise argparse.ArgumentTypeError(f"quota for {name!r} must be a whole number") from None
        if number < 1:
            raise argparse.ArgumentTypeError(f"quota for {name!r} must be at least 1")
        quota[name] = number
    return quota


def _temperature(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number") from None
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be a finite number, 0 or more")
    return number


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Score local Ollama models on a JSONL question dataset.")
    parser.add_argument("--data", required=True, type=Path, help="JSONL dataset (ledgers inside its folder)")
    parser.add_argument("--models", required=True, type=_models, help="comma-separated model names")
    parser.add_argument("--mode", choices=sorted(MODES), default="both", help="facts, tools or both")
    parser.add_argument("--limit", type=_positive_int, help="run only the first N records, after sampling")
    parser.add_argument("--sample-per-intent", type=_positive_int, help="K seeded records per intent")
    parser.add_argument(
        "--intent-quota",
        type=_intent_quota,
        help="K seeded records for each named intent only, as intent=K,intent=K",
    )
    parser.add_argument(
        "--exclude-sample-per-intent",
        type=_positive_int,
        help="with --intent-quota, skip the records --sample-per-intent K (same --seed) would pick",
    )
    parser.add_argument(
        "--system-prompt-file",
        type=Path,
        help="TOOLS-mode system prompt template from a UTF-8 file, with {today} and no other fields "
        "(default: the built-in TOOL_PROMPT)",
    )
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED, help="seed for sampling and repeats")
    parser.add_argument(
        "--think", choices=THINK_CHOICES, default=DEFAULT_THINK, help="model thinking on or off (default off)"
    )
    parser.add_argument(
        "--temperature",
        type=_temperature,
        default=DEFAULT_TEMPERATURE,
        help="sampling temperature (default 0)",
    )
    parser.add_argument(
        "--repeats", type=_positive_int, default=DEFAULT_REPEATS, help="runs per record; all must pass"
    )
    parser.add_argument("--ollama-url", default=me.DEFAULT_OLLAMA_URL, help="loopback Ollama URL only")
    parser.add_argument("--out", required=True, type=Path, help="markdown report to write")
    parser.add_argument("--results", type=Path, help="results JSONL (default: next to --out)")
    parser.add_argument("--resume", action="store_true", help="skip finished runs; retry failed ones")
    parser.add_argument("--force", action="store_true", help="overwrite a non-empty results file")
    parser.add_argument(
        "--save-trajectories",
        type=Path,
        help="JSONL of passing runs' full exchanges; synthetic datasets only",
    )
    parser.add_argument(
        "--save-all-answers",
        type=Path,
        help="JSONL with one line per scored turn (answer, pass or fail, and tool calls); off by default. "
        "With --resume a retried turn appends a new line; the last line for an id/model/mode/repeat wins.",
    )
    args = parser.parse_args(argv)
    if args.intent_quota is not None and args.sample_per_intent is not None:
        parser.error("--intent-quota and --sample-per-intent cannot be used together")
    if args.exclude_sample_per_intent is not None and args.intent_quota is None:
        parser.error("--exclude-sample-per-intent needs --intent-quota")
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
    print(f"eval_dataset: report written for {len(rows)} result rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
