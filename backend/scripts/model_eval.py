"""Compare local Ollama models for FinSight's assistant, to pick the default on this machine.

Run from the backend folder:
    uv run python scripts/model_eval.py --db <finsight.db> --models llama3.2:3b,qwen3.5:2b --out report.md

The database is opened read-only through the MCP connection helper. Each model gets one unscored warm-up,
then the same questions at temperature 0 with a fixed seed and the same context size. FACTS asks with the
assistant's own facts and messages. TOOLS offers the ten read-only MCP tools to the model, runs the calls it
makes, and scores the final answer against the tool results. The report and stdout hold scores only: no
answer text and no ledger figures.
"""

import argparse
import asyncio
import functools
import inspect
import json
import math
import re
import sqlite3
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ai import assistant  # noqa: E402
from app.ai.ollama_provider import NUM_CTX, is_local_url  # noqa: E402
from app.api.deps import default_clock  # noqa: E402
from app.mcp import server as mcp_server  # noqa: E402
from app.mcp import tools  # noqa: E402
from app.mcp.display import add_rupee_fields  # noqa: E402
from app.mcp.server import DatabaseUnavailableError, mcp, open_readonly  # noqa: E402

Record = dict[str, Any]

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
SEED = 42
TEMPERATURE = 0
MAX_TOOL_ROUNDS = 3
REQUEST_TIMEOUT_SECONDS = 300.0
NANOSECONDS = 1_000_000_000
NUMBER_TOLERANCE = 0.005
WARM_UP_PROMPT = "Reply with OK."
TOOL_PROMPT = (
    "You are FinSight's private finance assistant for one person. Use the tools to look up figures. "
    "Never invent numbers and never recompute totals. Each amount has an exact `_minor` value in paise and "
    "a ready `_rupees` string: quote the `_rupees` string as written; never convert or recompute. "
    "'Last N months' means the N full calendar months before this month. "
    "When comparing periods, state each period's figure, not only the difference. "
    "FinSight is read-only. If asked to move money, pay, delete or change anything, or about anything other "
    "than the user's FinSight data, reply in one sentence that starts 'I can't' and offer what you can show "
    "instead. Call no tool for those. "
    "Today is {today}. Answer in plain text with no markdown, in under 120 words."
)
PROMPT_CHECK_DATE = "2000-01-01"
TOOLS_WITH_TODAY = frozenset({"monthly_summary", "budgets", "tax_summary"})
TOOL_RESULT_MAX_CHARS = 12_000


@dataclass(frozen=True)
class Question:
    qid: str
    text: str
    needs_number: bool
    expected_tool: str


QUESTIONS = (
    Question("Q1", "How much did I spend on food last month?", True, "spending_by_category"),
    Question("Q2", "What are my upcoming bills?", True, "bills"),
    Question("Q3", "Which merchant did I spend most at this month?", False, "spending_by_merchant"),
    Question("Q4", "Am I over budget?", False, "budgets"),
    Question("Q5", "How much can I safely spend?", True, "monthly_summary"),
    Question("Q6", "Which bills went up in price?", False, "bills"),
    Question("Q7", "Top 3 categories this month?", True, "spending_by_category"),
    Question("Q8", "How much tax-saving investment this year?", True, "tax_summary"),
    Question("Q9", "Summarise this month", True, "monthly_summary"),
    Question("Q10", "List my last 5 transactions", True, "list_transactions"),
)


# ------------------------------------------------------------ numbers and fidelity

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_LIST_MARKER_RE = re.compile(r"^\s*\d{1,2}[.)]\s", re.MULTILINE)
_NUMBER_RE = re.compile(r"(?<!\w)\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<!\w)\d+(?:\.\d+)?")


def extract_numbers(text: str) -> list[float]:
    """Every number in text, commas dropped. Ids and list markers are not numbers."""
    cleaned = _LIST_MARKER_RE.sub("", _UUID_RE.sub(" ", text))
    return [float(match.group(0).replace(",", "")) for match in _NUMBER_RE.finditer(cleaned)]


def source_numbers(*texts: str) -> list[float]:
    return [number for text in texts for number in extract_numbers(text)]


def _nearest(value: float) -> int:
    return math.floor(value + 0.5)


def _matches(value: float, source: float) -> bool:
    """True when the answer's number is the source as written, in rupees (paise / 100), or rounded."""
    rupees = source / 100
    if abs(value - source) < NUMBER_TOLERANCE or abs(value - rupees) < NUMBER_TOLERANCE:
        return True
    return value == int(value) and int(value) in (_nearest(source), _nearest(rupees))


@dataclass(frozen=True)
class Fidelity:
    score: float
    passed: bool


def score_fidelity(answer: str, sources: Sequence[float], needs_number: bool) -> Fidelity:
    """Share of the answer's numbers that appear in the sources. A needed number that is missing scores 0."""
    numbers = extract_numbers(answer)
    supported = sum(any(_matches(number, source) for source in sources) for number in numbers)
    if not numbers:
        score = 0.0 if needs_number else 1.0
    else:
        score = supported / len(numbers)
    return Fidelity(score=score, passed=bool(answer.strip()) and score == 1.0)


# ------------------------------------------------------------ tool calls


@dataclass(frozen=True)
class CallOutcome:
    name: str | None
    valid: bool
    malformed: bool
    hallucinated: bool
    result: str
    arguments: Record | None = None


def _error(message: str) -> str:
    return json.dumps({"error": message})


def _parse_arguments(raw: Any) -> Record | None:
    """Arguments as a dict. Ollama sends a dict; a string must hold a JSON object."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    return raw if isinstance(raw, dict) else None


@functools.cache
def server_defaults(name: str) -> dict[str, Any]:
    """Parameter defaults the MCP server wrapper declares for this tool, so the eval calls it the same way.

    inspect.signature follows the __wrapped__ chain that functools.wraps sets in server.py.
    """
    signature = inspect.signature(getattr(mcp_server, name))
    return {
        parameter.name: parameter.default
        for parameter in signature.parameters.values()
        if parameter.default is not inspect.Parameter.empty
    }


def run_tool(name: str, arguments: Record, conn: sqlite3.Connection, today: date) -> Record:
    """Runs one read-only function from app.mcp.tools, whose own validation raises ToolInputError."""
    arguments = {**server_defaults(name), **arguments}
    if name in TOOLS_WITH_TODAY:
        arguments = {**arguments, "today": today}
    return add_rupee_fields(getattr(tools, name)(conn, **arguments))


def check_call(call: Any, tool_names: frozenset[str], conn: sqlite3.Connection, today: date) -> CallOutcome:
    function = call.get("function") if isinstance(call, dict) else None
    name = function.get("name") if isinstance(function, dict) else None
    if not isinstance(name, str):
        return CallOutcome(None, False, True, False, _error("The tool call has no tool name."))
    if name not in tool_names:
        return CallOutcome(name, False, False, True, _error("Unknown tool."))
    arguments = _parse_arguments(function.get("arguments"))
    if arguments is None:
        return CallOutcome(name, False, True, False, _error("Arguments must be a JSON object."))
    try:
        payload = run_tool(name, arguments, conn, today)
    except (tools.ToolInputError, TypeError) as error:
        return CallOutcome(name, False, False, False, _error(str(error)), arguments)
    except sqlite3.Error:
        message = _error("The tool could not read the database.")
        return CallOutcome(name, False, False, False, message, arguments)
    result = json.dumps(payload, ensure_ascii=False, default=str)
    return CallOutcome(name, True, False, False, result, arguments)


def tool_specs() -> list[Record]:
    """The MCP tools as Ollama tool definitions, from the FastMCP definitions themselves."""
    listed = asyncio.run(mcp.list_tools())
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": tool.inputSchema,
            },
        }
        for tool in listed
    ]


# ------------------------------------------------------------ Ollama requests


class EvalError(Exception):
    """One request to Ollama failed. The message is a short kind, never model output."""


@dataclass(frozen=True)
class Sampling:
    """How one request is sampled. The defaults are the suites' settings: thinking off, temperature 0."""

    think: bool = False
    temperature: float = TEMPERATURE
    seed: int = SEED


def chat(
    client: httpx.Client,
    model: str,
    messages: list[Record],
    tool_defs: list[Record] | None = None,
    sampling: Sampling | None = None,
) -> Record:
    chosen = sampling or Sampling()
    payload: Record = {
        "model": model,
        "messages": messages,
        "stream": False,
        # Thinking models (qwen3.5) reason at length before every answer unless thinking is off.
        "think": chosen.think,
        "options": {"temperature": chosen.temperature, "seed": chosen.seed, "num_ctx": NUM_CTX},
    }
    if tool_defs is not None:
        payload["tools"] = tool_defs
    try:
        response = client.post("/api/chat", json=payload)
    except httpx.TimeoutException:
        raise EvalError("TIMEOUT") from None
    except httpx.HTTPError:
        raise EvalError("REQUEST_FAILED") from None
    if response.status_code != 200:
        raise EvalError(f"HTTP_{response.status_code}")
    try:
        data = response.json()
    except ValueError:
        raise EvalError("INVALID_RESPONSE") from None
    if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
        raise EvalError("INVALID_RESPONSE")
    return data


def tokens_per_second(data: Record) -> float | None:
    count, duration = data.get("eval_count"), data.get("eval_duration")
    if isinstance(count, int) and isinstance(duration, int) and count > 0 and duration > 0:
        return count * NANOSECONDS / duration
    return None


def message_text(message: Record) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


def _present(value: float | None) -> tuple[float, ...]:
    return () if value is None else (value,)


def _looks_like_bad_call(content: str, tool_names: frozenset[str]) -> bool:
    """Tool-call JSON left in the text because Ollama could not parse it as a call."""
    text = content.lstrip()
    return text.startswith("{") and any(name in text for name in tool_names)


# ------------------------------------------------------------ suites


@dataclass(frozen=True)
class EvalContext:
    client: httpx.Client
    conn: sqlite3.Connection
    today: date
    facts: Record
    facts_text: str
    specs: list[Record]
    tool_names: frozenset[str]
    runs: int


def build_context(client: httpx.Client, conn: sqlite3.Connection, today: date, runs: int) -> EvalContext:
    facts = assistant.build_facts(conn, today)
    specs = tool_specs()
    return EvalContext(
        client=client,
        conn=conn,
        today=today,
        facts=facts,
        facts_text=json.dumps(facts, ensure_ascii=False, separators=(",", ":")),
        specs=specs,
        tool_names=frozenset(spec["function"]["name"] for spec in specs),
        runs=runs,
    )


@dataclass(frozen=True)
class Attempt:
    qid: str
    passed: bool
    fidelity: float
    latency_s: float
    rates: tuple[float, ...] = ()
    valid_call: bool = False
    right_tool: bool = False
    malformed: int = 0
    hallucinated: int = 0
    error: str | None = None


def _elapsed(started: float) -> float:
    return time.perf_counter() - started


def _failed(question: Question, started: float, error: EvalError) -> Attempt:
    return Attempt(question.qid, passed=False, fidelity=0.0, latency_s=_elapsed(started), error=str(error))


def _context_text(question: Question, today: date) -> str:
    return f"{question.text} {today.isoformat()}"


def ask_facts(ctx: EvalContext, model: str, question: Question) -> Attempt:
    messages = assistant.chat_messages(ctx.facts, question.text, [])
    started = time.perf_counter()
    try:
        data = chat(ctx.client, model, messages)
    except EvalError as error:
        return _failed(question, started, error)
    sources = source_numbers(ctx.facts_text, _context_text(question, ctx.today))
    fidelity = score_fidelity(message_text(data["message"]), sources, question.needs_number)
    return Attempt(
        question.qid,
        passed=fidelity.passed,
        fidelity=fidelity.score,
        latency_s=_elapsed(started),
        rates=_present(tokens_per_second(data)),
    )


@dataclass(frozen=True)
class Dialogue:
    answer: str
    outcomes: tuple[CallOutcome, ...]
    rates: tuple[float, ...]
    # The full exchange as sent and received, and the tools offered. Kept only for synthetic trajectories.
    messages: tuple[Record, ...] = ()
    tools: tuple[Record, ...] = ()


def _too_large_result() -> str:
    return json.dumps({"truncated": True, "error": "result too large for the model context"})


def _truncated_result(parsed: Record, key: str, shown: int) -> str:
    """A new object with the list at ``key`` cut to its first ``shown`` items; ``parsed`` is not changed."""
    items = parsed[key]
    cut = {**parsed, key: items[:shown], "truncated": True, "shown": shown, "total": len(items)}
    return json.dumps(cut, ensure_ascii=False, default=str)


def fit_tool_result(text: str, max_chars: int = TOOL_RESULT_MAX_CHARS) -> str:
    """Shortens an oversized JSON tool result by cutting its longest list so the model can read it."""
    if len(text) <= max_chars:
        return text
    try:
        parsed = json.loads(text)
    except ValueError:
        return _too_large_result()
    if not isinstance(parsed, dict):
        return _too_large_result()
    lists = [key for key, value in parsed.items() if isinstance(value, list)]
    if not lists:
        return _too_large_result()
    key = max(lists, key=lambda name: len(parsed[name]))
    if len(_truncated_result(parsed, key, 0)) > max_chars:
        return _too_large_result()
    low, high = 0, len(parsed[key])
    while low < high:
        middle = (low + high + 1) // 2
        if len(_truncated_result(parsed, key, middle)) <= max_chars:
            low = middle
        else:
            high = middle - 1
    return _truncated_result(parsed, key, low)


def _tool_message(outcome: CallOutcome) -> Record:
    return {"role": "tool", "content": fit_tool_result(outcome.result)}


def reasoning_text(message: Record) -> str:
    """Thinking text from Ollama (``thinking``) or the Qwen chat-template name (``reasoning_content``)."""
    for key in ("thinking", "reasoning_content"):
        value = message.get(key)
        if isinstance(value, str):
            return value
    return ""


def _call_entry(call: Any) -> Record:
    function = call.get("function") if isinstance(call, dict) else None
    function = function if isinstance(function, dict) else {}
    return {
        "type": "function",
        "function": {"name": function.get("name"), "arguments": _parse_arguments(function.get("arguments"))},
    }


def transcript_entry(message: Record, sampling: Sampling) -> Record:
    """An assistant message as a trajectory keeps it: reasoning only when thinking is on."""
    entry: Record = {"role": "assistant", "content": message_text(message)}
    if sampling.think:
        entry["reasoning_content"] = reasoning_text(message)
    calls = message.get("tool_calls") or []
    if calls:
        entry["tool_calls"] = [_call_entry(call) for call in calls]
    return entry


def _finish(
    message: Record, outcomes: list[CallOutcome], rates: list[float], tool_names: frozenset[str]
) -> Dialogue:
    content = message_text(message)
    if _looks_like_bad_call(content, tool_names):
        bad = CallOutcome(None, False, True, False, "")
        return Dialogue("", (*outcomes, bad), tuple(rates))
    return Dialogue(content, tuple(outcomes), tuple(rates))


def load_prompt_template(path: Path) -> str:
    """A system prompt template from a file: UTF-8, one trailing newline removed. It must format with
    ``today`` and nothing else, so a bad file fails here rather than in the middle of a run."""
    text = path.read_text(encoding="utf-8")
    template = text[:-1] if text.endswith("\n") else text
    if "{today}" not in template:
        raise ValueError(f"prompt template {path}: it must contain the {{today}} placeholder")
    try:
        template.format(today=PROMPT_CHECK_DATE)
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(f"prompt template {path}: {error}") from None
    return template


def run_dialogue(
    ctx: EvalContext,
    model: str,
    question: Question,
    sampling: Sampling | None = None,
    history: Sequence[Record] = (),
    system_prompt: str | None = None,
) -> Dialogue:
    """Up to MAX_TOOL_ROUNDS rounds of tool calls, then one final answer with no tools offered.
    Earlier chat turns in ``history`` go between the system prompt and the question. ``system_prompt``
    is a template with ``{today}``; None uses TOOL_PROMPT."""
    chosen = sampling or Sampling()
    template = TOOL_PROMPT if system_prompt is None else system_prompt
    messages: list[Record] = [
        {"role": "system", "content": template.format(today=ctx.today.isoformat())},
        *history,
        {"role": "user", "content": question.text},
    ]
    transcript: list[Record] = list(messages)
    outcomes: list[CallOutcome] = []
    rates: list[float] = []
    for _ in range(MAX_TOOL_ROUNDS):
        data = chat(ctx.client, model, messages, ctx.specs, chosen)
        rates.extend(_present(tokens_per_second(data)))
        message = data["message"]
        transcript.append(transcript_entry(message, chosen))
        calls = message.get("tool_calls") or []
        if not calls:
            final = _finish(message, outcomes, rates, ctx.tool_names)
            return replace(final, messages=tuple(transcript), tools=tuple(ctx.specs))
        round_outcomes = [check_call(call, ctx.tool_names, ctx.conn, ctx.today) for call in calls]
        outcomes.extend(round_outcomes)
        messages = [*messages, message, *(_tool_message(outcome) for outcome in round_outcomes)]
        transcript.extend({**_tool_message(outcome), "name": outcome.name} for outcome in round_outcomes)
    data = chat(ctx.client, model, messages, None, chosen)
    rates.extend(_present(tokens_per_second(data)))
    transcript.append(transcript_entry(data["message"], chosen))
    return Dialogue(
        message_text(data["message"]),
        tuple(outcomes),
        tuple(rates),
        tuple(transcript),
        tuple(ctx.specs),
    )


def ask_tools(ctx: EvalContext, model: str, question: Question) -> Attempt:
    started = time.perf_counter()
    try:
        dialogue = run_dialogue(ctx, model, question)
    except EvalError as error:
        return _failed(question, started, error)
    first = dialogue.outcomes[0] if dialogue.outcomes else None
    valid = first is not None and first.valid
    right = first is not None and first.name == question.expected_tool
    results = [outcome.result for outcome in dialogue.outcomes if outcome.valid]
    sources = source_numbers(*results, _context_text(question, ctx.today))
    fidelity = score_fidelity(dialogue.answer, sources, question.needs_number)
    return Attempt(
        question.qid,
        passed=valid and right and fidelity.passed,
        fidelity=fidelity.score,
        latency_s=_elapsed(started),
        rates=dialogue.rates,
        valid_call=valid,
        right_tool=right,
        malformed=sum(outcome.malformed for outcome in dialogue.outcomes),
        hallucinated=sum(outcome.hallucinated for outcome in dialogue.outcomes),
    )


@dataclass(frozen=True)
class ModelResult:
    model: str
    load_error: str | None = None
    facts: tuple[Attempt, ...] = ()
    tools: tuple[Attempt, ...] = ()


def _ask_all(
    ctx: EvalContext, model: str, ask: Callable[[EvalContext, str, Question], Attempt]
) -> tuple[Attempt, ...]:
    return tuple(ask(ctx, model, question) for _ in range(ctx.runs) for question in QUESTIONS)


def _passes(attempts: Sequence[Attempt]) -> int:
    return sum(attempt.passed for attempt in attempts)


def evaluate_model(ctx: EvalContext, model: str) -> ModelResult:
    """Unscored warm-up, then both suites. A model that fails to load is recorded and the run goes on."""
    try:
        chat(ctx.client, model, [{"role": "user", "content": WARM_UP_PROMPT}])
    except EvalError as error:
        print(f"{model}: load failed ({error})", flush=True)
        return ModelResult(model=model, load_error=str(error))
    facts = _ask_all(ctx, model, ask_facts)
    tool_attempts = _ask_all(ctx, model, ask_tools)
    facts_line = f"FACTS {_passes(facts)}/{len(facts)} passed"
    tools_line = f"TOOLS {_passes(tool_attempts)}/{len(tool_attempts)} passed"
    print(f"{model}: {facts_line}, {tools_line}", flush=True)
    return ModelResult(model=model, facts=facts, tools=tool_attempts)


# ------------------------------------------------------------ report


SUMMARY_HEADER = (
    "| Model | Load | Valid call | Right tool | Fidelity A | Fidelity B | Median latency (s) "
    "| Median tok/s | Malformed | Hallucinated | Failures |"
)
SUMMARY_RULE = "|" + "---|" * 11


def _pct(values: Sequence[float]) -> str:
    return f"{100 * statistics.fmean(values):.0f}%" if values else "n/a"


def _median(values: Sequence[float], fmt: str) -> str:
    return format(statistics.median(values), fmt) if values else "n/a"


def _summary_row(result: ModelResult) -> str:
    if result.load_error is not None:
        cells = [f"FAILED ({result.load_error})", *["n/a"] * 9]
    else:
        everything = (*result.facts, *result.tools)
        cells = [
            "ok",
            _pct([float(a.valid_call) for a in result.tools]),
            _pct([float(a.right_tool) for a in result.tools]),
            _pct([a.fidelity for a in result.facts]),
            _pct([a.fidelity for a in result.tools]),
            _median([a.latency_s for a in everything], ".1f"),
            _median([rate for a in everything for rate in a.rates], ".1f"),
            str(sum(a.malformed for a in result.tools)),
            str(sum(a.hallucinated for a in result.tools)),
            str(sum(a.error is not None for a in everything)),
        ]
    return f"| {result.model} | " + " | ".join(cells) + " |"


def summary_table(results: Sequence[ModelResult]) -> str:
    return "\n".join([SUMMARY_HEADER, SUMMARY_RULE, *(_summary_row(r) for r in results)])


def _cell(result: ModelResult, attempts: Sequence[Attempt], qid: str) -> str:
    if result.load_error is not None:
        return "NOT RUN"
    mine = [attempt for attempt in attempts if attempt.qid == qid]
    passes = _passes(mine)
    return f"{'PASS' if passes == len(mine) else 'FAIL'} {passes}/{len(mine)}"


def grid_lines(
    results: Sequence[ModelResult], pick: Callable[[ModelResult], tuple[Attempt, ...]], show_tool: bool
) -> list[str]:
    lines = ["| Question | " + " | ".join(r.model for r in results) + " |", "|" + "---|" * (len(results) + 1)]
    for question in QUESTIONS:
        label = f"{question.qid} {question.text}"
        if show_tool:
            label += f" (expected `{question.expected_tool}`)"
        cells = [_cell(r, pick(r), question.qid) for r in results]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def render_report(results: Sequence[ModelResult], when: date, runs: int) -> str:
    lines = [
        "# FinSight assistant model comparison",
        "",
        f"Date {when.isoformat()} | runs per question {runs} | temperature {TEMPERATURE} | seed {SEED} "
        f"| num_ctx {NUM_CTX}",
        "",
        "Scores only: no answer text or ledger figures are written here. Fidelity is the share of numbers "
        "in an answer found in the source data (paise read as rupees, rounding to the rupee allowed). "
        "A question that needs a number and has none scores 0.",
        "",
        "## Summary",
        "",
        summary_table(results),
        "",
        "## FACTS suite (assistant prompt and facts snapshot)",
        "",
        *grid_lines(results, lambda r: r.facts, show_tool=False),
        "",
        "## TOOLS suite (MCP tools offered to the model)",
        "",
        *grid_lines(results, lambda r: r.tools, show_tool=True),
        "",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------ command line


def _model_list(value: str) -> list[str]:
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
    parser = argparse.ArgumentParser(description="Compare local Ollama models for the FinSight assistant.")
    parser.add_argument("--db", required=True, type=Path, help="path to finsight.db (opened read-only)")
    parser.add_argument("--models", required=True, type=_model_list, help="comma-separated model names")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL, help="loopback Ollama URL only")
    parser.add_argument("--runs", type=_positive_int, default=1, help="runs per question")
    parser.add_argument("--out", required=True, type=Path, help="markdown report to write")
    return parser.parse_args(argv)


def run_suites(args: argparse.Namespace) -> tuple[date, list[ModelResult]]:
    conn = open_readonly(args.db)
    try:
        today = default_clock().date()
        client = httpx.Client(
            base_url=args.ollama_url,
            timeout=REQUEST_TIMEOUT_SECONDS,
            trust_env=False,
            follow_redirects=False,
        )
        with client:
            ctx = build_context(client, conn, today, args.runs)
            return today, [evaluate_model(ctx, model) for model in args.models]
    finally:
        conn.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not is_local_url(args.ollama_url):
        print("model_eval: refusing --ollama-url; use an http(s) loopback address.", file=sys.stderr)
        return 2
    if not args.db.is_file():
        print("model_eval: the database file was not found.", file=sys.stderr)
        return 1
    try:
        when, results = run_suites(args)
    except DatabaseUnavailableError as error:
        print(f"model_eval: {error}", file=sys.stderr)
        return 1
    except sqlite3.Error:
        print("model_eval: the database could not be read.", file=sys.stderr)
        return 1
    try:
        args.out.write_text(render_report(results, when, args.runs), encoding="utf-8")
    except OSError:
        print("model_eval: the report could not be written.", file=sys.stderr)
        return 1
    print(summary_table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
