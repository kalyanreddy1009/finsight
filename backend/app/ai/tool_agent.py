"""The assistant's tool-calling core: one prompt, one set of tool definitions, one loop.

The app's POST /api/v1/ai/chat and the eval script (scripts/model_eval.py) both use this module, so the
model that is evaluated is the model that ships. Changing TOOL_PROMPT or the tool specs changes accuracy;
the hash pins in tests/test_tool_agent.py guard them.
"""

import asyncio
import functools
import inspect
import json
import logging
import sqlite3
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.ai.figure_guard import (
    CUT_SHORT_REQUEST,
    Evidence,
    collect_evidence,
    correction_request,
    drops_the_amounts,
    false_comparisons,
    with_exact_differences,
    without_cut_off_line,
    without_wrong_comparison,
    without_wrong_total,
)
from app.ai.ollama_provider import CUT_OFF, INVALID_RESPONSE, TIMEOUT, OllamaError, OllamaProvider
from app.ai.question_hints import with_hints
from app.ai.zero_spend import with_zero_rows
from app.finance.insights import clean_name
from app.mcp import server as mcp_server
from app.mcp import tools
from app.mcp.display import add_rupee_fields

Record = dict[str, Any]

logger = logging.getLogger("finsight.ai")

MAX_TOOL_ROUNDS = 3
# More calls than this in one round is a model stuck repeating itself, not a question being answered.
MAX_CALLS_PER_ROUND = 8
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
TOOLS_WITH_TODAY = frozenset({"monthly_summary", "bills", "budgets", "tax_summary"})
TOOL_RESULT_MAX_CHARS = 12_000
# Free text the user or a bank supplied. It is cleaned before the model reads it.
NAME_KEYS = frozenset({"name", "institution", "merchant", "merchant_name", "category", "category_name"})
UNKNOWN_TOOL = "unknown"
UNCONFIRMED_ANSWER = (
    "I could not confirm the figures for that, so I have not guessed. "
    "Try asking about one month, category or account at a time."
)


@dataclass(frozen=True)
class CallOutcome:
    name: str | None
    valid: bool
    malformed: bool
    hallucinated: bool
    result: str
    arguments: Record | None = None


@dataclass(frozen=True)
class ToolUse:
    name: str
    ok: bool


@dataclass(frozen=True)
class ToolAnswer:
    answer: str
    tools_used: tuple[ToolUse, ...]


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


def _clean_names(value: Any) -> Any:
    """A new value whose name fields have no control characters and a bounded length, at any depth."""
    if isinstance(value, list):
        return [_clean_names(item) for item in value]
    if not isinstance(value, dict):
        return value
    return {
        key: clean_name(item) if key in NAME_KEYS and isinstance(item, str) else _clean_names(item)
        for key, item in value.items()
    }


def run_tool(
    name: str, arguments: Record, conn: sqlite3.Connection, today: date, question: str = ""
) -> Record:
    """Runs one read-only function from app.mcp.tools, whose own validation raises ToolInputError."""
    arguments = {**server_defaults(name), **arguments}
    if name in TOOLS_WITH_TODAY:
        arguments = {**arguments, "today": today}
    payload = with_zero_rows(name, getattr(tools, name)(conn, **arguments), question, conn, today)
    return add_rupee_fields(_clean_names(payload))


def check_call(
    call: Any, tool_names: frozenset[str], conn: sqlite3.Connection, today: date, question: str = ""
) -> CallOutcome:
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
        payload = run_tool(name, arguments, conn, today, question)
    except (tools.ToolInputError, TypeError) as error:
        return CallOutcome(name, False, False, False, _error(str(error)), arguments)
    except (ValueError, OverflowError):
        message = _error("The arguments are out of range.")
        return CallOutcome(name, False, False, False, message, arguments)
    except sqlite3.Error:
        message = _error("The tool could not read the database.")
        return CallOutcome(name, False, False, False, message, arguments)
    result = json.dumps(payload, ensure_ascii=False, default=str)
    return CallOutcome(name, True, False, False, result, arguments)


def _spec(tool: Any) -> Record:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": tool.inputSchema,
        },
    }


@functools.cache
def tool_specs() -> list[Record]:
    """The MCP tools as Ollama tool definitions, from the FastMCP definitions themselves. For sync callers."""
    return [_spec(tool) for tool in asyncio.run(mcp_server.mcp.list_tools())]


async def tool_specs_async() -> list[Record]:
    """Same list as tool_specs(), for callers already inside an event loop."""
    return [_spec(tool) for tool in await mcp_server.mcp.list_tools()]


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


def _sent_back(message: Record) -> Record:
    """The model's message as it goes into the next request, without the mark added here."""
    return {key: value for key, value in message.items() if key != CUT_OFF}


def looks_like_bad_call(content: str, tool_names: frozenset[str]) -> bool:
    """Tool-call JSON left in the text because Ollama could not parse it as a call."""
    text = content.lstrip()
    return text.startswith("{") and any(name in text for name in tool_names)


def _tool_use(outcome: CallOutcome, tool_names: frozenset[str]) -> ToolUse:
    """A name the model made up is free model text, so it is not passed on."""
    return ToolUse(outcome.name if outcome.name in tool_names else UNKNOWN_TOOL, outcome.valid)


def _message_text(message: Record) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


@dataclass(frozen=True)
class ModelRequest:
    """One request the dialogue wants sent. ``correcting`` marks the retry of a wrong answer, which may
    fail: the driver then sends None back instead of the model's message."""

    messages: list[Record]
    tools: list[Record] | None
    correcting: bool = False


@dataclass(frozen=True)
class DialogueResult:
    """``answer`` is empty when the model gave nothing usable. ``bad_call`` means tool-call JSON was left in
    the text. ``withheld`` means the figures could not be confirmed and UNCONFIRMED_ANSWER is given."""

    answer: str
    outcomes: tuple[CallOutcome, ...]
    bad_call: bool = False
    withheld: bool = False


Dialogue = Generator[ModelRequest, Record | None, DialogueResult]


def _evidence(question: str, history: Sequence[Record], outcomes: Sequence[CallOutcome]) -> Evidence:
    seen = [fit_tool_result(outcome.result) for outcome in outcomes if outcome.valid]
    return collect_evidence(question, [str(turn["content"]) for turn in history], seen)


def _run_calls(
    calls: Sequence[Any], tool_names: frozenset[str], conn: sqlite3.Connection, today: date, question: str
) -> list[CallOutcome]:
    if len(calls) > MAX_CALLS_PER_ROUND:
        raise OllamaError(INVALID_RESPONSE)
    return [check_call(call, tool_names, conn, today, question) for call in calls]


def _category_ids(conn: sqlite3.Connection) -> dict[str, str]:
    return {row[0]: row[1] for row in conn.execute("SELECT name, id FROM categories ORDER BY name")}


def _merchant_names(conn: sqlite3.Connection) -> list[str]:
    return [row[0] for row in conn.execute("SELECT canonical_name FROM merchants ORDER BY canonical_name")]


def tool_dialogue(
    conn: sqlite3.Connection,
    today: date,
    question: str,
    specs: list[Record],
    history: Sequence[Record] = (),
    system_prompt: str = TOOL_PROMPT,
) -> Dialogue:
    """The whole conversation for one question, as a generator that yields each request for the model.

    The app and the eval script both drive this, so what is scored is what ships. Up to MAX_TOOL_ROUNDS
    rounds of tool calls are followed by one request with no tools offered. An answer whose figures the
    lookups do not support is retried once. If that fails, the wrong part is left out where the rest can
    stand without it, else the answer is withheld.
    """
    tool_names = frozenset(spec["function"]["name"] for spec in specs)
    asked = with_hints(question, today, _category_ids(conn), _merchant_names(conn))
    messages: list[Record] = [
        {"role": "system", "content": system_prompt.format(today=today.isoformat())},
        *history,
        {"role": "user", "content": asked},
    ]
    outcomes: list[CallOutcome] = []
    for _ in range(MAX_TOOL_ROUNDS):
        message = yield ModelRequest(messages, specs)
        calls = message.get("tool_calls") or []
        if not calls:
            break
        round_outcomes = _run_calls(calls, tool_names, conn, today, question)
        outcomes.extend(round_outcomes)
        messages = [*messages, _sent_back(message), *(_tool_message(outcome) for outcome in round_outcomes)]
    else:
        message = yield ModelRequest(messages, None)
    answer = _message_text(message).strip()
    if looks_like_bad_call(answer, tool_names):
        return DialogueResult("", tuple(outcomes), bad_call=True)
    evidence = _evidence(question, history, outcomes)
    settled = _settled(message, evidence)
    if settled is not None:
        return DialogueResult(settled, tuple(outcomes))
    cut_off = bool(message.get(CUT_OFF))
    correction = correction_request(answer, evidence) or CUT_SHORT_REQUEST

    # The retry offers the tools again: the model was trained with them and often returns nothing without.
    messages = [*messages, _sent_back(message), {"role": "user", "content": correction}]
    message = yield ModelRequest(messages, specs, correcting=True)
    calls = (message or {}).get("tool_calls") or []
    if message is not None and calls and len(calls) <= MAX_CALLS_PER_ROUND:
        round_outcomes = _run_calls(calls, tool_names, conn, today, question)
        outcomes.extend(round_outcomes)
        messages = [*messages, _sent_back(message), *(_tool_message(outcome) for outcome in round_outcomes)]
        message = yield ModelRequest(messages, specs, correcting=True)
    revised = _message_text(message or {}).strip()
    evidence = _evidence(question, history, outcomes)
    if message is not None and revised and not looks_like_bad_call(revised, tool_names):
        settled = _settled(message, evidence)
        if settled is not None and not drops_the_amounts(settled, evidence):
            return DialogueResult(settled, tuple(outcomes))
    shortened = None if cut_off else without_wrong_comparison(answer, evidence)
    if shortened is not None:
        return DialogueResult(shortened, tuple(outcomes))
    return DialogueResult(UNCONFIRMED_ANSWER, tuple(outcomes), withheld=True)


def _settled(message: Record, evidence: Evidence) -> str | None:
    """The answer in this message as it can be shown, repaired where that is certain. None when it needs a
    retry. The end of a cut-off answer is never shown: "₹1,609" may be the start of "₹1,609.50"."""
    answer = _message_text(message).strip()
    if not answer:
        return answer
    if message.get(CUT_OFF):
        return without_cut_off_line(answer, evidence)
    answer = with_exact_differences(answer, evidence)
    if correction_request(answer, evidence) is None:
        return answer
    return None if false_comparisons(answer) else without_wrong_total(answer, evidence)


async def _send(provider: OllamaProvider, request: ModelRequest, deadline: float | None) -> Record | None:
    try:
        async with asyncio.timeout_at(deadline):
            return await provider.chat_message(request.messages, tools=request.tools)
    except (OllamaError, TimeoutError) as error:
        if request.correcting:
            logger.warning("assistant retry failed; the answer is withheld")
            return None
        raise OllamaError(TIMEOUT) if isinstance(error, TimeoutError) else error from None


async def answer_with_tools(
    provider: OllamaProvider,
    conn: sqlite3.Connection,
    today: date,
    question: str,
    history: Sequence[Record] = (),
    system_prompt: str = TOOL_PROMPT,
    time_limit: float | None = None,
) -> ToolAnswer:
    """Drives ``tool_dialogue`` with the local model. ``time_limit`` is in seconds and covers every request.

    Tool results, arguments and the answer are never logged.
    """
    deadline = None if time_limit is None else asyncio.get_running_loop().time() + time_limit
    specs = await tool_specs_async()
    dialogue = tool_dialogue(conn, today, question, specs, history, system_prompt)
    try:
        request = next(dialogue)
        while True:
            request = dialogue.send(await _send(provider, request, deadline))
    except StopIteration as finished:
        result: DialogueResult = finished.value
    if not result.answer:
        raise OllamaError(INVALID_RESPONSE)
    tool_names = frozenset(spec["function"]["name"] for spec in specs)
    return ToolAnswer(result.answer, tuple(_tool_use(outcome, tool_names) for outcome in result.outcomes))
