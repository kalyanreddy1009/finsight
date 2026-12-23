"""Model comparison script: number extraction and fidelity, tool-call checks, request flow and report.

No network: every Ollama call goes through an httpx MockTransport handler.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ai import assistant
from app.database.migrate import apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect
from scripts import model_eval as me

TODAY = date(2026, 11, 16)
URL = "http://127.0.0.1:11434"
EXPECTED_TOOLS = {
    "monthly_summary",
    "list_transactions",
    "spending_by_category",
    "spending_by_merchant",
    "accounts_and_balances",
    "bills",
    "budgets",
    "goals",
    "tax_summary",
    "search_merchants",
}
Handler = Callable[[httpx.Request], httpx.Response]


def reply(message: dict[str, Any]) -> httpx.Response:
    body = {"message": message, "eval_count": 20, "eval_duration": 1_000_000_000, "done": True}
    return httpx.Response(200, json=body)


def text(content: str) -> dict[str, Any]:
    return {"role": "assistant", "content": content}


def tool_call(name: str, arguments: Any = None) -> dict[str, Any]:
    function: dict[str, Any] = {"name": name, "arguments": {} if arguments is None else arguments}
    return {"role": "assistant", "content": "", "tool_calls": [{"function": function}]}


def scripted(*messages: dict[str, Any]) -> tuple[Handler, list[dict[str, Any]]]:
    """Answers with the given assistant messages in order and records every request body."""
    queue = list(messages)
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return reply(queue.pop(0))

    return handler, seen


def client_for(handler: Handler) -> httpx.Client:
    return httpx.Client(base_url=URL, transport=httpx.MockTransport(handler), trust_env=False)


def question(expected: str, needs_number: bool = False) -> me.Question:
    return me.Question("Q1", "What are my upcoming bills?", needs_number, expected)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "finsight.db"
    conn = connect(path)
    apply_migrations(conn)
    seed_system_accounts(conn)
    conn.close()
    return path


@pytest.fixture
def ro(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = me.open_readonly(db_path)
    yield conn
    conn.close()


@pytest.fixture
def names() -> frozenset[str]:
    return frozenset(spec["function"]["name"] for spec in me.tool_specs())


def context(handler: Handler, ro: sqlite3.Connection, runs: int = 1) -> me.EvalContext:
    return me.build_context(client_for(handler), ro, TODAY, runs)


# ------------------------------------------------------------- numbers


def test_extract_numbers_reads_indian_and_western_grouping() -> None:
    assert me.extract_numbers("₹1,23,456.50 and Rs 99, INR 1,000 and 45%") == [123456.5, 99, 1000, 45]


def test_extract_numbers_ignores_list_markers_and_ids() -> None:
    assert me.extract_numbers("1. Food\n2) Rent 3f2a9c1e-1111-4222-8333-944455556666") == []


def test_extract_numbers_keeps_dates_and_decimals() -> None:
    assert me.extract_numbers("On 2026-11-03 I paid 1.5 times") == [2026, 11, 3, 1.5]


# ------------------------------------------------------------- fidelity


@pytest.mark.parametrize("answer", ["Rs 123.45", "₹123", "123 rupees"])
def test_paise_in_facts_are_accepted_as_rupees_and_rounded_rupees(answer: str) -> None:
    assert me.score_fidelity(answer, [12345], needs_number=True).score == 1.0


def test_basis_points_in_facts_are_accepted_as_percent() -> None:
    assert me.score_fidelity("45%", [4500], needs_number=True).score == 1.0


def test_number_missing_from_the_facts_lowers_the_score() -> None:
    fidelity = me.score_fidelity("Rs 999 and Rs 123.45", [12345], needs_number=True)
    assert fidelity.score == 0.5
    assert not fidelity.passed


def test_answer_without_a_needed_number_fails() -> None:
    fidelity = me.score_fidelity("Nothing to report.", [12345], needs_number=True)
    assert fidelity.score == 0.0
    assert not fidelity.passed


def test_answer_without_a_number_passes_when_none_is_needed() -> None:
    assert me.score_fidelity("Nothing to report.", [], needs_number=False).passed


def test_blank_answer_never_passes() -> None:
    assert not me.score_fidelity("   ", [], needs_number=False).passed


def test_numbers_in_the_question_are_allowed() -> None:
    sources = me.source_numbers("List my last 5 transactions")
    assert me.score_fidelity("Your last 5 transactions", sources, needs_number=True).score == 1.0


# ------------------------------------------------------------- tool calls


def spending_call(start: str, end: str) -> dict[str, Any]:
    arguments = {"start_date": start, "end_date": end}
    return {"function": {"name": "spending_by_category", "arguments": arguments}}


def test_valid_call_passes_tools_validation(names: frozenset[str], ro: sqlite3.Connection) -> None:
    outcome = me.check_call(spending_call("2026-11-01", "2026-11-30"), names, ro, TODAY)
    assert outcome.valid
    assert outcome.name == "spending_by_category"
    assert not outcome.malformed and not outcome.hallucinated


def test_argument_value_rejected_by_tools_is_invalid_not_malformed(
    names: frozenset[str], ro: sqlite3.Connection
) -> None:
    outcome = me.check_call(spending_call("2026-13-01", "2026-11-30"), names, ro, TODAY)
    assert not outcome.valid
    assert not outcome.malformed
    assert "YYYY-MM-DD" in outcome.result


def test_string_arguments_that_are_not_json_are_malformed(
    names: frozenset[str], ro: sqlite3.Connection
) -> None:
    call = {"function": {"name": "bills", "arguments": "{not json"}}
    outcome = me.check_call(call, names, ro, TODAY)
    assert outcome.malformed
    assert not outcome.valid


def test_unknown_tool_name_is_hallucinated(names: frozenset[str], ro: sqlite3.Connection) -> None:
    outcome = me.check_call({"function": {"name": "get_balance", "arguments": {}}}, names, ro, TODAY)
    assert outcome.hallucinated
    assert not outcome.valid


def test_call_without_a_tool_name_is_malformed(names: frozenset[str], ro: sqlite3.Connection) -> None:
    outcome = me.check_call({"function": {"arguments": {}}}, names, ro, TODAY)
    assert outcome.malformed


def test_tool_that_takes_no_arguments_is_valid_without_them(
    names: frozenset[str], ro: sqlite3.Connection
) -> None:
    assert me.check_call({"function": {"name": "bills"}}, names, ro, TODAY).valid


def test_tool_result_sent_to_the_model_carries_rupee_strings(
    names: frozenset[str], ro: sqlite3.Connection
) -> None:
    outcome = me.check_call(spending_call("2026-11-01", "2026-11-30"), names, ro, TODAY)
    payload = json.loads(outcome.result)
    assert payload["total_expense_minor"] == 0
    assert payload["total_expense_rupees"] == "₹0.00"


def test_tool_prompt_says_to_quote_rupee_strings_and_refuse_actions_plainly() -> None:
    prompt = me.TOOL_PROMPT.format(today="2026-11-16")
    assert "`_rupees` string as written" in prompt
    assert "read-only" in prompt
    assert "starts 'I can't'" in prompt
    assert "Call no tool for those" in prompt


# ------------------------------------------------------------- request flow


def test_facts_request_uses_the_app_messages_and_fixed_options(ro: sqlite3.Connection) -> None:
    handler, seen = scripted(text("No numbers."))
    ctx = context(handler, ro)
    me.ask_facts(ctx, "llama3.2:3b", me.QUESTIONS[0])
    body = seen[0]
    assert body["messages"][0]["content"].startswith(assistant.SYSTEM_PROMPT)
    assert body["options"] == {"temperature": 0, "seed": 42, "num_ctx": 8192}
    assert "tools" not in body


def test_wrong_tool_is_valid_but_not_right(ro: sqlite3.Connection) -> None:
    handler, _ = scripted(tool_call("bills"), text("No bills are due."))
    attempt = me.ask_tools(context(handler, ro), "m", question("budgets"))
    assert attempt.valid_call
    assert not attempt.right_tool
    assert not attempt.passed


def test_tool_result_goes_back_for_one_final_answer(ro: sqlite3.Connection) -> None:
    handler, seen = scripted(tool_call("bills"), text("No bills are due."))
    attempt = me.ask_tools(context(handler, ro), "m", question("bills"))
    assert attempt.passed
    assert len(seen) == 2
    assert seen[0]["tools"] and {t["function"]["name"] for t in seen[0]["tools"]} == EXPECTED_TOOLS
    assert seen[1]["messages"][-1]["role"] == "tool"


def test_final_answer_figures_must_come_from_tool_results(ro: sqlite3.Connection) -> None:
    # The correction round repeats the figure, so the answer is withheld and still fails.
    handler, _ = scripted(tool_call("bills"), text("You owe Rs 500."), text("You owe Rs 500."))
    attempt = me.ask_tools(context(handler, ro), "m", question("bills", needs_number=True))
    assert attempt.valid_call and attempt.right_tool
    assert attempt.fidelity == 0.0
    assert not attempt.passed


def test_hallucinated_tool_is_counted_and_not_valid(ro: sqlite3.Connection) -> None:
    handler, _ = scripted(tool_call("get_balance"), text("No data."))
    attempt = me.ask_tools(context(handler, ro), "m", question("bills"))
    assert attempt.hallucinated == 1
    assert not attempt.valid_call
    assert not attempt.passed


def test_tool_call_json_left_in_text_is_counted_as_malformed(ro: sqlite3.Connection) -> None:
    handler, _ = scripted(text('{"name": "bills", "arguments": {'))
    attempt = me.ask_tools(context(handler, ro), "m", question("bills"))
    assert attempt.malformed == 1
    assert not attempt.passed


def test_three_tool_rounds_then_one_final_answer_without_tools(ro: sqlite3.Connection) -> None:
    handler, seen = scripted(tool_call("bills"), tool_call("bills"), tool_call("bills"), text("No bills."))
    attempt = me.ask_tools(context(handler, ro), "m", question("bills"))
    assert len(seen) == 4
    assert "tools" not in seen[3]
    assert len(attempt.rates) == 4
    assert attempt.passed


def test_tokens_per_second_comes_from_ollama_counters() -> None:
    assert me.tokens_per_second({"eval_count": 100, "eval_duration": 2_000_000_000}) == 50.0
    assert me.tokens_per_second({}) is None


def test_the_ten_read_only_tools_are_offered_with_their_schemas() -> None:
    specs = me.tool_specs()
    assert {spec["function"]["name"] for spec in specs} == EXPECTED_TOOLS
    assert all(spec["function"]["parameters"]["type"] == "object" for spec in specs)


# ------------------------------------------------------------- runs and report


def test_model_load_failure_is_recorded_and_the_run_continues(ro: sqlite3.Connection) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["model"] == "broken:1b":
            return httpx.Response(404, json={"error": "model not found"})
        return reply(text("No numbers."))

    ctx = context(handler, ro)
    broken = me.evaluate_model(ctx, "broken:1b")
    good = me.evaluate_model(ctx, "good:1b")
    assert broken.load_error == "HTTP_404"
    assert broken.facts == () and broken.tools == ()
    assert good.load_error is None
    assert len(good.facts) == len(me.QUESTIONS)
    assert len(good.tools) == len(me.QUESTIONS)


def test_summary_and_grid_render_scores_only(ro: sqlite3.Connection) -> None:
    facts = (me.Attempt("Q1", True, 1.0, 2.0, (40.0,)), me.Attempt("Q2", False, 0.5, 4.0, (20.0,)))
    tools = (
        me.Attempt("Q1", True, 1.0, 1.0, (30.0,), valid_call=True, right_tool=True),
        me.Attempt("Q2", False, 0.0, 3.0, error="TIMEOUT", hallucinated=1),
    )
    results = [
        me.ModelResult("good:1b", facts=facts, tools=tools),
        me.ModelResult("broken:1b", load_error="HTTP_404"),
    ]
    report = me.render_report(results, TODAY, runs=1)
    assert "| good:1b | ok | 50% | 50% | 75% | 50% | 2.5 | 30.0 | 0 | 1 | 1 |" in report
    assert "| broken:1b | FAILED (HTTP_404) | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |" in report
    assert f"| Q1 {me.QUESTIONS[0].text} | PASS 1/1 | NOT RUN |" in report
    assert f"| Q2 {me.QUESTIONS[1].text} | FAIL 0/1 | NOT RUN |" in report


@pytest.mark.parametrize("url", ["http://example.com:11434", "http://192.168.1.5:11434"])
def test_non_loopback_ollama_url_is_refused_before_any_request(
    url: str, db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.md"
    code = me.main(["--db", str(db_path), "--models", "llama3.2:3b", "--ollama-url", url, "--out", str(out)])
    assert code == 2
    assert "loopback" in capsys.readouterr().err
    assert not out.exists()


def test_missing_database_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = me.main(["--db", str(tmp_path / "nope.db"), "--models", "m", "--out", str(tmp_path / "r.md")])
    assert code == 1
    assert "not found" in capsys.readouterr().err


# ------------------------------------------------------------- sampling and transcripts


def test_think_and_sampling_reach_the_request_body() -> None:
    handler, seen = scripted(text("OK"))
    sampling = me.Sampling(think=True, temperature=0.7, seed=44)
    me.chat(client_for(handler), "m1", [{"role": "user", "content": "hi"}], sampling=sampling)
    assert seen[0]["think"] is True
    assert seen[0]["options"]["temperature"] == 0.7
    assert seen[0]["options"]["seed"] == 44


def test_default_request_keeps_thinking_off_at_the_suite_settings() -> None:
    handler, seen = scripted(text("OK"))
    me.chat(client_for(handler), "m1", [{"role": "user", "content": "hi"}])
    assert seen[0]["think"] is False
    assert seen[0]["options"]["temperature"] == me.TEMPERATURE
    assert seen[0]["options"]["seed"] == me.SEED


def test_history_sits_between_the_system_prompt_and_the_question(ro: sqlite3.Connection) -> None:
    handler, seen = scripted(text("No data."))
    history = [{"role": "user", "content": "Earlier question"}, {"role": "assistant", "content": "Earlier"}]
    me.run_dialogue(context(handler, ro), "m1", question("bills"), history=history)
    messages = seen[0]["messages"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert [message["content"] for message in messages[1:3]] == ["Earlier question", "Earlier"]
    assert messages[3]["content"] == "What are my upcoming bills?"


def test_transcript_keeps_reasoning_calls_and_tool_results_when_thinking_is_on(
    ro: sqlite3.Connection,
) -> None:
    first = {
        "role": "assistant",
        "content": "",
        "thinking": "Check the bills.",
        "tool_calls": [{"function": {"name": "bills", "arguments": {}}}],
    }
    final = {"role": "assistant", "content": "No bills are due.", "thinking": "Done."}
    handler, seen = scripted(first, final)
    dialogue = me.run_dialogue(
        context(handler, ro), "m1", question("bills"), sampling=me.Sampling(think=True)
    )
    assert seen[0]["think"] is True
    exchange = list(dialogue.messages)
    assert [message["role"] for message in exchange] == ["system", "user", "assistant", "tool", "assistant"]
    assert exchange[2]["reasoning_content"] == "Check the bills."
    assert exchange[2]["tool_calls"] == [{"type": "function", "function": {"name": "bills", "arguments": {}}}]
    assert exchange[3]["name"] == "bills"
    assert exchange[4] == {"role": "assistant", "content": "No bills are due.", "reasoning_content": "Done."}
    assert "bills" in {spec["function"]["name"] for spec in dialogue.tools}


def test_transcript_has_no_reasoning_when_thinking_is_off(ro: sqlite3.Connection) -> None:
    handler, _ = scripted(text("No data."))
    dialogue = me.run_dialogue(context(handler, ro), "m1", question("bills"))
    assert all("reasoning_content" not in message for message in dialogue.messages)


# ------------------------------------------------------------- system prompt


def test_run_dialogue_without_a_system_prompt_sends_tool_prompt_formatted_with_today(
    ro: sqlite3.Connection,
) -> None:
    handler, seen = scripted(text("No data."))
    me.run_dialogue(context(handler, ro), "m1", question("bills"), system_prompt=None)
    assert seen[0]["messages"][0] == {"role": "system", "content": me.TOOL_PROMPT.format(today="2026-11-16")}


def test_run_dialogue_sends_a_custom_template_formatted_with_today(ro: sqlite3.Connection) -> None:
    handler, seen = scripted(text("No data."))
    me.run_dialogue(
        context(handler, ro), "m1", question("bills"), system_prompt="Custom rules. Today is {today}."
    )
    assert seen[0]["messages"][0] == {"role": "system", "content": "Custom rules. Today is 2026-11-16."}


def test_prompt_file_keeps_one_trailing_newline_only(tmp_path: Path) -> None:
    path = tmp_path / "prompt.txt"
    path.write_text("Rules for {today}.\n\n", encoding="utf-8")
    assert me.load_prompt_template(path) == "Rules for {today}.\n"


def test_prompt_file_without_a_trailing_newline_is_read_as_is(tmp_path: Path) -> None:
    path = tmp_path / "prompt.txt"
    path.write_text("Rules for {today}.", encoding="utf-8")
    assert me.load_prompt_template(path) == "Rules for {today}."


@pytest.mark.parametrize(
    "content",
    ["No date here.\n", "Unknown {foo} in {today}.\n", "Stray { brace in {today}.\n", "Index {0} {today}\n"],
)
def test_prompt_file_that_does_not_format_with_today_is_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "prompt.txt"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="prompt template"):
        me.load_prompt_template(path)


def test_prompt_file_missing_the_today_placeholder_names_it(tmp_path: Path) -> None:
    path = tmp_path / "prompt.txt"
    path.write_text("No date here.\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\{today\}"):
        me.load_prompt_template(path)
