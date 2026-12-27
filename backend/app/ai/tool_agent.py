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
import re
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
from app.ai.question_hints import _EVERYDAY_NAMES, _EVERYDAY_SHOPS, names_in, with_hints
from app.ai.zero_spend import with_zero_rows
from app.finance import ai_privacy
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
PRIVATE_CATEGORY_ANSWER = (
    "{name} is marked private, so I can't see it. You can look it up yourself in Transactions."
)
PRIVATE_MERCHANT_ANSWER = (
    "{name} is in a category you marked private, so I can't see it. "
    "You can look it up yourself in Transactions."
)
PRIVATE_LEFT_OUT = "Transactions in categories you marked private are left out."
# A search text that only names a date, such as "December 2026" or "20 Dec".
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    "|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_ISO_TEXT = re.compile(r"(?P<year>\d{4})-(?P<month>\d{2})(?:-(?P<day>\d{2}))?")
_WORD_DATE_TEXT = re.compile(
    rf"(?:(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+)?(?P<month>{_MONTH})"
    r"(?:\s+(?P<day_after>\d{1,2})(?:st|nd|rd|th)?)?(?:,?\s*(?P<year>\d{4}))?",
    re.IGNORECASE,
)
# What may follow a category name that is also an everyday word.
_AFTER_NAME = "this|last|next|in|during|from|since|between|over|for|and|or|vs|today|yesterday|category|so"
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


def _repeats_the_dates(arguments: Record) -> bool:
    """Whether the search text only repeats the day or month the date filter already covers. Such a text
    matches no description. A lone "May" may be a shop, so a month name needs a day or a year with it."""
    text, start, end = (arguments.get(key) for key in ("text", "start_date", "end_date"))
    if not all(isinstance(value, str) for value in (text, start, end)):
        return False
    match = _ISO_TEXT.fullmatch(text.strip()) or _WORD_DATE_TEXT.fullmatch(text.strip())
    if match is None:
        return False
    found = match.groupdict()
    month = found["month"].casefold()
    month_number = int(month) if month.isdigit() else _MONTHS.index(month[:3]) + 1
    day, year = found["day"] or found.get("day_after"), found["year"]
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if (first.year, first.month) != (last.year, last.month) or first.month != month_number:
        return False
    if year is not None and int(year) != first.year:
        return False
    if day is not None:
        return first == last and int(day) == first.day
    return year is not None


def run_tool(
    name: str, arguments: Record, conn: sqlite3.Connection, today: date, question: str = ""
) -> Record:
    """Runs one read-only function from app.mcp.tools, whose own validation raises ToolInputError."""
    arguments = {**server_defaults(name), **arguments}
    if name in TOOLS_WITH_TODAY:
        arguments = {**arguments, "today": today}
    payload = getattr(tools, name)(conn, **arguments)
    if name == "list_transactions" and not payload["total"] and _repeats_the_dates(arguments):
        payload = tools.list_transactions(conn, **{**arguments, "text": None})
    payload = with_zero_rows(name, payload, question, conn, today)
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


@dataclass(frozen=True)
class _Names:
    """Category and merchant names, read once per question. The private ones are casefolded."""

    categories: dict[str, str]
    merchants: list[str]
    private: frozenset[str]
    hidden: frozenset[str]


def _names(conn: sqlite3.Connection) -> _Names:
    """A name shared with a private category or a hidden merchant counts as private."""
    rows = conn.execute("SELECT name FROM categories WHERE is_sensitive_private = 1")
    private = frozenset(row[0].casefold() for row in rows)
    hidden = ai_privacy.hidden_merchants(conn).values() if private else ()
    return _Names(
        _category_ids(conn), _merchant_names(conn), private, frozenset(name.casefold() for name in hidden)
    )


def _asks_about(question: str, name: str) -> bool:
    """Whether the question uses a name as a category, such as "spent on Personal" or "Personal budget".

    names_in skips everyday words, because "my personal loan" does not ask about a category Personal.
    """
    word = re.escape(name)
    ends = rf"\s*(?:$|[?.,!;]|\b(?:{_AFTER_NAME})\b)"
    before = rf"\b(?:on|in|for|to|under|category)\s+(?:my\s+|the\s+)?{word}(?={ends})"
    after = rf"(?<!\w){word}\s+(?:category|spend\w*|expenses?|budget|bills?|transactions?)\b"
    hindi = rf"(?<!\w){word}\s+(?:ka|ke|ki|pe|par|mein|me)\s+(?:kharch\w*|kitn\w*)"
    return re.search(f"{before}|{after}|{hindi}", question, re.IGNORECASE) is not None


def _private_answer(question: str, names: _Names) -> str | None:
    """The fixed answer when the question names something private, so the model is not asked at all."""
    if not names.private:
        return None
    shops = [name for name in names.merchants if name.casefold() not in _EVERYDAY_SHOPS]
    named = names_in(question, {*names.categories, *shops})
    everyday = [name for name in names.categories if name.casefold() in _EVERYDAY_NAMES]
    named += [name for name in everyday if _asks_about(question, name)]
    for private, template in (
        (names.private, PRIVATE_CATEGORY_ANSWER),
        (names.hidden, PRIVATE_MERCHANT_ANSWER),
    ):
        found = sorted(name for name in named if name.casefold() in private)
        if found:
            return template.format(name=clean_name(found[0]))
    return None


def _open_history(history: Sequence[Record], names: _Names) -> Sequence[Record]:
    """The history without each question and answer that names something private: an answer may be older
    than the mark."""
    dropped: set[int] = set()
    for index, turn in enumerate(history):
        if _private_answer(str(turn["content"]), names) is None:
            continue
        dropped.add(index)
        other = index + 1 if turn["role"] == "user" else index - 1
        if 0 <= other < len(history) and history[other]["role"] != turn["role"]:
            dropped.add(other)
    return [turn for index, turn in enumerate(history) if index not in dropped]


def _hinted(question: str, today: date, names: _Names) -> str:
    """The question with its hints, which never carry a private or hidden name."""
    categories = {n: i for n, i in names.categories.items() if n.casefold() not in names.private}
    merchants = [n for n in names.merchants if n.casefold() not in names.hidden]
    return with_hints(question, today, categories, merchants)


def _day(value: Any) -> str:
    day = date.fromisoformat(value)
    return f"{day.day} {day:%B %Y}"


def _filters_exist(conn: sqlite3.Connection, searched: Record) -> bool:
    """Whether the category and account searched are real. A made-up id finds nothing, which says nothing."""
    for key, query in (
        ("category_id", "SELECT 1 FROM categories WHERE id = ?"),
        ("account_id", "SELECT 1 FROM accounts WHERE id = ?"),
    ):
        if searched.get(key) is not None and conn.execute(query, (searched[key],)).fetchone() is None:
            return False
    return True


def _nothing_found(conn: sqlite3.Connection, outcomes: Sequence[CallOutcome]) -> str | None:
    """The answer when the model looked for transactions first and every such listing was empty. The small
    model often says nothing then. It names what was searched, which may not be quite what was asked."""
    listings = [outcome for outcome in outcomes if outcome.name == "list_transactions"]
    if not listings or outcomes[0] is not listings[0] or not all(outcome.valid for outcome in listings):
        return None
    payloads = [json.loads(outcome.result) for outcome in listings]
    if any(payload["total"] for payload in payloads):
        return None
    searched = listings[0].arguments or {}
    if not _filters_exist(conn, searched):
        return None
    parts = ["I found no transactions"]
    words = [searched.get("merchant"), None if _repeats_the_dates(searched) else searched.get("text")]
    parts += [f'matching "{clean_name(word)}"' for word in words if word]
    parts += [f"in that {key}" for key in ("category", "account") if searched.get(f"{key}_id")]
    start, end = searched.get("start_date"), searched.get("end_date")
    if start and end:
        parts.append(f"on {_day(start)}" if start == end else f"from {_day(start)} to {_day(end)}")
    answer = " ".join(parts) + "."
    return f"{answer} {PRIVATE_LEFT_OUT}" if "private_note" in payloads[0] else answer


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
    stand without it, else the answer is withheld. A question naming something marked private is answered
    at once, with no request to the model.
    """
    names = _names(conn)
    blocked = _private_answer(question, names)
    if blocked is not None:
        return DialogueResult(blocked, ())
    history = _open_history(history, names)
    tool_names = frozenset(spec["function"]["name"] for spec in specs)
    asked = _hinted(question, today, names)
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
    if not answer and (nothing := _nothing_found(conn, outcomes)) is not None:
        return DialogueResult(nothing, tuple(outcomes))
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
