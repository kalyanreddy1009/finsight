"""The shared tool-calling core: pinned prompt and tool specs, and the answer loop."""

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.ai import ollama_provider, tool_agent
from app.ai.ollama_provider import INVALID_RESPONSE, MODEL_MISSING, OllamaError, OllamaProvider
from app.mcp.server import open_readonly
from scripts import model_eval as me
from tests.api_helpers import ApiEnv, build_env

TODAY = date(2026, 11, 12)
MODEL = "finsight-sft:2b"
URL = "http://127.0.0.1:11434"
PROMPT_SHA256 = "04c0b65cedfb942c47c6c92e27b16cf068ef9dcbc36c44a00f8f2e990b985cde"
SPECS_SHA256 = "99930f4c64ce52057576f1b51afeb917916d76aec9aea2449f1fa9855f277794"

Handler = Callable[[httpx.Request], httpx.Response]


def reply(message: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"message": message, "done": True})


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


def provider_for(handler: Handler) -> OllamaProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OllamaProvider(URL, MODEL, 30, client=client)


def sha256(text_value: str) -> str:
    return hashlib.sha256(text_value.encode("utf-8")).hexdigest()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def ro(env: ApiEnv) -> Iterator[Any]:
    conn = open_readonly(Path(env.settings.db_path))
    yield conn
    conn.close()


def run(provider: OllamaProvider, conn: Any, question: str = "How much did I spend?", **kwargs: Any) -> Any:
    return asyncio.run(tool_agent.answer_with_tools(provider, conn, TODAY, question, **kwargs))


# ------------------------------------------------------------ pinned contract


def test_tool_prompt_hash_is_pinned() -> None:
    assert sha256(tool_agent.TOOL_PROMPT) == PROMPT_SHA256


def test_tool_specs_hash_is_pinned() -> None:
    assert sha256(json.dumps(tool_agent.tool_specs(), sort_keys=True)) == SPECS_SHA256


def test_eval_script_uses_the_same_prompt_and_specs() -> None:
    assert me.TOOL_PROMPT is tool_agent.TOOL_PROMPT
    assert me.tool_specs() == tool_agent.tool_specs()


def test_async_specs_match_the_sync_specs_inside_a_running_loop() -> None:
    async def inside_loop() -> list[dict[str, Any]]:
        return await tool_agent.tool_specs_async()

    assert asyncio.run(inside_loop()) == tool_agent.tool_specs()


# ------------------------------------------------------------ answer loop


def test_plain_answer_without_a_tool_call(ro: Any) -> None:
    handler, seen = scripted(text("Nothing to show yet."))
    answer = run(provider_for(handler), ro)
    assert answer == tool_agent.ToolAnswer("Nothing to show yet.", ())
    [body] = seen
    assert "tools" in body
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_messages_put_history_between_system_prompt_and_question(ro: Any) -> None:
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    handler, seen = scripted(text("ok"))
    run(provider_for(handler), ro, "next?", history=history)
    messages = seen[0]["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[0]["content"] == tool_agent.TOOL_PROMPT.format(today=TODAY.isoformat())
    assert messages[-1] == {"role": "user", "content": "next?"}


def test_one_valid_call_runs_the_tool_and_returns_the_final_answer(env: ApiEnv, ro: Any) -> None:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    env.expense(account, env.category("Food"), 300_000, "2026-11-05")
    handler, seen = scripted(tool_call("monthly_summary"), text("You spent 3000 rupees."))
    answer = run(provider_for(handler), ro)
    assert answer == tool_agent.ToolAnswer(
        "You spent 3000 rupees.", (tool_agent.ToolUse("monthly_summary", True),)
    )
    second = seen[1]["messages"]
    tool_message = second[-1]
    assert tool_message["role"] == "tool"
    assert "300000" in tool_message["content"]
    assert "error" not in json.loads(tool_message["content"])


def test_unknown_tool_is_reported_and_the_loop_continues(ro: Any) -> None:
    handler, seen = scripted(tool_call("transfer_money"), text("I can't move money."))
    answer = run(provider_for(handler), ro)
    assert answer.tools_used == (tool_agent.ToolUse("unknown", False),)
    assert answer.answer == "I can't move money."
    assert len(seen) == 2
    assert json.loads(seen[1]["messages"][-1]["content"]) == {"error": "Unknown tool."}


def test_max_rounds_then_a_final_request_without_tools(ro: Any) -> None:
    rounds = [tool_call("monthly_summary") for _ in range(tool_agent.MAX_TOOL_ROUNDS)]
    handler, seen = scripted(*rounds, text("Final figure."))
    answer = run(provider_for(handler), ro)
    assert len(seen) == tool_agent.MAX_TOOL_ROUNDS + 1
    assert "tools" not in seen[-1]
    assert all("tools" in body for body in seen[:-1])
    assert answer.answer == "Final figure."
    assert answer.tools_used == (tool_agent.ToolUse("monthly_summary", True),) * tool_agent.MAX_TOOL_ROUNDS


def test_tool_call_json_left_in_the_text_is_an_invalid_response(ro: Any) -> None:
    handler, _ = scripted(text('{"name": "monthly_summary", "arguments": {}}'))
    with pytest.raises(OllamaError) as caught:
        run(provider_for(handler), ro)
    assert caught.value.kind == INVALID_RESPONSE


@pytest.mark.parametrize("content", ["", "   "])
def test_blank_final_answer_is_an_invalid_response(ro: Any, content: str) -> None:
    handler, _ = scripted(text(content))
    with pytest.raises(OllamaError) as caught:
        run(provider_for(handler), ro)
    assert caught.value.kind == INVALID_RESPONSE


def test_missing_model_surfaces_as_model_missing(ro: Any) -> None:
    handler = lambda _: httpx.Response(404, json={"error": "model not found"})  # noqa: E731
    with pytest.raises(OllamaError) as caught:
        run(provider_for(handler), ro)
    assert caught.value.kind == MODEL_MISSING


def test_app_samples_tool_turns_exactly_as_the_eval_does() -> None:
    sampling = me.Sampling()
    assert (ollama_provider.TOOL_TEMPERATURE, ollama_provider.TOOL_SEED, ollama_provider.NUM_CTX) == (
        sampling.temperature,
        sampling.seed,
        me.NUM_CTX,
    )


def test_too_many_calls_in_one_round_is_an_invalid_response(ro: Any) -> None:
    burst = {"role": "assistant", "content": "", "tool_calls": tool_call("goals")["tool_calls"] * 9}
    handler, bodies = scripted(burst, text("never asked"))
    with pytest.raises(OllamaError) as caught:
        run(provider_for(handler), ro)
    assert caught.value.kind == INVALID_RESPONSE
    assert len(bodies) == 1


def test_a_month_out_of_calendar_range_is_a_tool_error_not_a_crash(ro: Any) -> None:
    handler, bodies = scripted(tool_call("monthly_summary", {"month": "0001-01"}), text("No data."))
    answer = run(provider_for(handler), ro)
    assert [(use.name, use.ok) for use in answer.tools_used] == [("monthly_summary", False)]
    assert "error" in json.loads(bodies[1]["messages"][-1]["content"])


def test_an_invented_tool_name_is_not_passed_on(ro: Any) -> None:
    handler, _ = scripted(tool_call("rent to Ramesh"), text("Sorry."))
    assert [use.name for use in run(provider_for(handler), ro).tools_used] == ["unknown"]


INVENTED = "You saved ₹1,687.34."


def test_an_answer_with_an_invented_figure_is_sent_back_once_with_the_tools(ro: Any) -> None:
    handler, bodies = scripted(tool_call("goals"), text(INVENTED), text("You have no goals."))
    answer = run(provider_for(handler), ro)
    assert answer.answer == "You have no goals."
    correction = bodies[2]["messages"][-1]
    assert correction["role"] == "user"
    assert "₹1,687.34 is not in the tool results" in correction["content"]
    assert bodies[2]["tools"] == bodies[0]["tools"]


def test_the_retry_may_look_figures_up_again(ro: Any) -> None:
    handler, bodies = scripted(text(INVENTED), tool_call("goals"), text("You have no goals."))
    answer = run(provider_for(handler), ro)
    assert answer.answer == "You have no goals."
    assert [use.name for use in answer.tools_used] == ["goals"]
    assert len(bodies) == 3


@pytest.mark.parametrize(
    "retry",
    [[text("It is ₹1,687.35.")], [text("")], [text('{"name": "goals"')], [tool_call("goals"), text("")]],
)
def test_a_retry_that_does_not_help_ends_in_the_fixed_answer(ro: Any, retry: list[dict[str, Any]]) -> None:
    handler, _ = scripted(tool_call("goals"), text(INVENTED), *retry)
    assert run(provider_for(handler), ro).answer == tool_agent.UNCONFIRMED_ANSWER


def test_a_failed_retry_request_ends_in_the_fixed_answer_not_an_error(ro: Any) -> None:
    working, _ = scripted(text(INVENTED))

    def handler(request: httpx.Request) -> httpx.Response:
        first = len(json.loads(request.content)["messages"]) == 2
        return working(request) if first else httpx.Response(500)

    assert run(provider_for(handler), ro).answer == tool_agent.UNCONFIRMED_ANSWER


def test_running_out_of_time_during_the_retry_ends_in_the_fixed_answer(ro: Any) -> None:
    class SlowRetry(OllamaProvider):
        async def chat_message(self, messages: list[Any], tools: Any = None) -> dict[str, Any]:
            if len(messages) > 2:
                await asyncio.sleep(5)
            return text(INVENTED)

    answer = run(SlowRetry(URL, MODEL, 30), ro, time_limit=0.3)
    assert answer.answer == tool_agent.UNCONFIRMED_ANSWER


def test_a_wrong_extra_line_is_removed_without_asking_again(env: ApiEnv, ro: Any) -> None:
    env.account("Bank", opening_balance_minor=50_000, opening_date="2026-01-01")
    handler, bodies = scripted(tool_call("accounts_and_balances"), text("Bank: ₹500.00\nTotal: ₹900.00"))
    assert run(provider_for(handler), ro).answer == "Bank: ₹500.00"
    assert len(bodies) == 2


def test_a_retry_with_too_many_calls_is_an_error_free_fixed_answer(ro: Any) -> None:
    flood = {**tool_call("goals"), "tool_calls": tool_call("goals")["tool_calls"] * 9}
    handler, bodies = scripted(text(INVENTED), flood)
    assert run(provider_for(handler), ro).answer == tool_agent.UNCONFIRMED_ANSWER
    assert len(bodies) == 2


def _eval_dialogue(ro: Any, *replies: dict[str, Any]) -> me.Dialogue:
    handler, _ = scripted(*replies)
    client = httpx.Client(base_url=URL, transport=httpx.MockTransport(handler))
    ctx = me.build_context(client, ro, TODAY, runs=1)
    return me.run_dialogue(ctx, MODEL, me.Question("q", "Balances?", False, ""))


def test_the_eval_marks_a_trimmed_answer_as_corrected_and_a_sound_one_as_not(env: ApiEnv, ro: Any) -> None:
    env.account("Bank", opening_balance_minor=50_000, opening_date="2026-01-01")
    call = tool_call("accounts_and_balances")
    trimmed = _eval_dialogue(ro, call, text("Bank: ₹500.00\nTotal: ₹900.00"))
    assert (trimmed.answer, trimmed.corrected, trimmed.withheld) == ("Bank: ₹500.00", True, False)
    assert not _eval_dialogue(ro, call, text("Bank: ₹500.00")).corrected


def test_the_eval_marks_a_withheld_answer_and_never_passes_it(ro: Any) -> None:
    replies = (tool_call("goals"), text(INVENTED), text(INVENTED))
    assert _eval_dialogue(ro, *replies).withheld
    handler, _ = scripted(*replies)
    client = httpx.Client(base_url=URL, transport=httpx.MockTransport(handler))
    ctx = me.build_context(client, ro, TODAY, runs=1)
    attempt = me.ask_tools(ctx, MODEL, me.Question("q", "Goals?", False, "goals"))
    assert (attempt.right_tool, attempt.passed, attempt.fidelity) == (True, False, 0.0)


TWO_BALANCES = "Bank has ₹500.00. Cash has ₹200.00."


@pytest.fixture
def two_accounts(env: ApiEnv) -> None:
    env.account("Bank", opening_balance_minor=50_000, opening_date="2026-01-01")
    env.account("Cash", opening_balance_minor=20_000, opening_date="2026-01-01")


@pytest.mark.usefixtures("two_accounts")
def test_a_slip_in_a_difference_is_put_right_without_a_retry(ro: Any) -> None:
    slip = text("Bank has ₹500.00 and Cash ₹200.00, a difference of ₹300.90.")
    handler, bodies = scripted(tool_call("accounts_and_balances"), slip)
    assert run(provider_for(handler), ro).answer.endswith("a difference of ₹300.00.")
    assert len(bodies) == 2


@pytest.mark.usefixtures("two_accounts")
def test_a_wrong_comparison_is_left_out_only_after_the_retry_repeats_it(ro: Any) -> None:
    wrong = text("Bank has ₹500.00. Balances rose by ₹99,999.00. Cash has ₹200.00.")
    handler, bodies = scripted(tool_call("accounts_and_balances"), wrong, wrong)
    answer = run(provider_for(handler), ro, question="Balances?").answer
    assert answer == f"{TWO_BALANCES} I left out a figure that I could not confirm."
    assert len(bodies) == 3
    handler, _ = scripted(tool_call("accounts_and_balances"), wrong, text(TWO_BALANCES))
    assert run(provider_for(handler), ro, question="Balances?").answer == TWO_BALANCES


@pytest.mark.usefixtures("two_accounts")
def test_a_retry_that_names_no_amount_is_not_accepted(ro: Any) -> None:
    replies = (tool_call("accounts_and_balances"), text(INVENTED), text("You have plenty of money."))
    handler, _ = scripted(*replies)
    assert run(provider_for(handler), ro).answer == tool_agent.UNCONFIRMED_ANSWER


def test_a_question_that_lists_a_category_is_sent_with_its_id(env: ApiEnv, ro: Any) -> None:
    category_id = env.category("Rent")
    handler, bodies = scripted(text("There are none."))
    run(provider_for(handler), ro, question="rent list in Sep 2025")
    assert bodies[0]["messages"][-1]["content"].endswith(f"list_transactions with category_id {category_id})")


def test_app_and_eval_send_the_same_requests_including_date_hints(ro: Any) -> None:
    question = "last 3 months ka total?"
    history = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello."}]
    replies = (tool_call("goals"), text(INVENTED), text("You have no goals."))
    app_handler, app_bodies = scripted(*replies)
    run(provider_for(app_handler), ro, question=question, history=history)
    eval_handler, eval_bodies = scripted(*replies)
    client = httpx.Client(base_url=URL, transport=httpx.MockTransport(eval_handler))
    ctx = me.build_context(client, ro, TODAY, runs=1)
    dialogue = me.run_dialogue(ctx, MODEL, me.Question("q", question, False, ""), history=history)
    assert [body["messages"] for body in app_bodies] == [body["messages"] for body in eval_bodies]
    assert [body.get("tools") for body in app_bodies] == [body.get("tools") for body in eval_bodies]
    assert [body["options"] for body in app_bodies] == [body["options"] for body in eval_bodies]
    assert app_bodies[0]["messages"][-1]["content"].endswith("= 2026-08-01 to 2026-10-31)")
    assert dialogue.corrected


def test_a_figure_from_an_earlier_turn_may_be_repeated(ro: Any) -> None:
    history = [{"role": "assistant", "content": "Food was ₹500.00."}]
    handler, bodies = scripted(text("As I said, ₹500.00."))
    assert run(provider_for(handler), ro, history=history).answer == "As I said, ₹500.00."
    assert len(bodies) == 1


def cut_list(env: ApiEnv) -> dict[str, Any]:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    for amount in (300_000, 120_000, 50_000):
        env.expense(account, env.category("Food"), amount, "2026-11-05")
    return text("Food:\n- ₹3,000.00\n- ₹1,200.00\n- ₹500.00\n- ₹1,6")


@pytest.mark.parametrize("done_reason", ["length", "stop"])
def test_only_an_answer_the_model_had_no_room_to_finish_is_shortened(
    env: ApiEnv, ro: Any, done_reason: str
) -> None:
    queue = [tool_call("list_transactions"), cut_list(env), text("")]
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        reason = done_reason if len(bodies) == 2 else "stop"
        return httpx.Response(200, json={"message": queue.pop(0), "done_reason": reason})

    answer = run(provider_for(handler), ro).answer
    if done_reason == "length":
        assert answer.endswith("- ₹500.00\n\nMy answer was cut short here, so something may be missing.")
        assert len(bodies) == 2
    else:
        assert answer == tool_agent.UNCONFIRMED_ANSWER


@pytest.mark.parametrize("retry_reason", ["length", "stop"])
def test_a_cut_off_answer_that_cannot_be_shortened_is_asked_for_again(
    env: ApiEnv, ro: Any, retry_reason: str
) -> None:
    cut_list(env)
    queue = [
        tool_call("list_transactions"),
        text("You spent ₹3,000 on food and ₹500"),
        text("You spent ₹3,000."),
    ]
    reasons = ["stop", "length", retry_reason]
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": queue.pop(0), "done_reason": reasons.pop(0)})

    answer = run(provider_for(handler), ro).answer
    assert "too long" in bodies[2]["messages"][-1]["content"]
    assert answer == ("You spent ₹3,000." if retry_reason == "stop" else tool_agent.UNCONFIRMED_ANSWER)


def test_the_cut_off_mark_is_not_sent_back_to_the_model(ro: Any) -> None:
    queue = [text(INVENTED), text("You have no goals.")]
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": queue.pop(0), "done_reason": "length"})

    run(provider_for(handler), ro)
    assert bodies[1]["messages"][-2] == text(INVENTED)


def test_a_shop_from_the_ledger_is_named_in_the_hint(ro: Any) -> None:
    name = ro.execute("SELECT canonical_name FROM merchants WHERE canonical_name = 'Swiggy'").fetchone()[0]
    handler, bodies = scripted(text("Nothing yet."))
    run(provider_for(handler), ro, f"How much did I pay {name}?")
    assert bodies[0]["messages"][-1]["content"].endswith(f"(Total paid to {name}: spending_by_merchant)")
