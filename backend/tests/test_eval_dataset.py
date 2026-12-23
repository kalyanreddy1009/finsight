"""Dataset evaluation runner: record contract, money matching, decline, tools, resume, report and privacy.

No network: Ollama calls go through an httpx MockTransport. Each record gets a copy of one tiny ledger.
"""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.database.migrate import apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect
from scripts import eval_dataset as ed
from scripts import eval_scoring as sc
from scripts import model_eval as me

Handler = Callable[[httpx.Request], httpx.Response]
URL = "http://127.0.0.1:11434"
ROW_KEYS = {
    "model",
    "mode",
    "id",
    "intent",
    "style",
    "expected_behavior",
    "error",
    "latency_s",
    "tok_per_s",
    "tool_valid",
    "tool_right",
    "first_call_right",
    "args_match",
    "number_recall",
    "number_precision",
    "count_recall",
    "coarse_figures",
    "decline_ok",
    "passed",
    "unsupported_figures",
    "dataset_hash",
    "generator_version",
    "think",
    "temperature",
    "repeat",
    "seed",
    "prompt_sha256",
}
SPAN = {"start_date": "2026-11-01", "end_date": "2026-11-30"}


def record(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "r1",
        "split": "dev",
        "ledger": "ledgers/r1.db",
        "as_of": "2026-11-16",
        "intent": "bills",
        "template_id": "t1",
        "style": "plain",
        "question": "What bills are due?",
        "expected_tool": "bills",
        "acceptable_tools": ["bills"],
        "expected_args": None,
        "args_flex": {},
        "trajectory": [{"tool": "bills", "args": {}}],
        "truth": None,
        "required_numbers_minor": [],
        "allowed_numbers_minor": [],
        "truth_counts": [],
        "facts_applicable": True,
        "expected_behavior": "answer",
    }
    return {**base, **overrides}


def loaded(**overrides: Any) -> sc.EvalRecord:
    return sc.EvalRecord.model_validate(record(**overrides))


def reply(message: dict[str, Any]) -> httpx.Response:
    body = {"message": message, "eval_count": 20, "eval_duration": 1_000_000_000, "done": True}
    return httpx.Response(200, json=body)


def answer(content: str) -> httpx.Response:
    return reply({"role": "assistant", "content": content})


def call(name: str, arguments: dict[str, Any] | None = None) -> httpx.Response:
    function = {"name": name, "arguments": arguments or {}}
    return reply({"role": "assistant", "content": "", "tool_calls": [{"function": function}]})


def request_body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content)


def last_user_text(request: httpx.Request) -> str:
    return request_body(request)["messages"][-1]["content"]


def answering(content: str) -> Handler:
    return lambda request: answer(content)


def tool_script(*responses: httpx.Response) -> Handler:
    """Warm-up (no tools offered) gets OK; tool requests get the scripted responses in order."""
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if "tools" not in request_body(request):
            return answer("OK")
        return queue.pop(0)

    return handler


def client_for(handler: Handler) -> httpx.Client:
    return httpx.Client(base_url=URL, transport=httpx.MockTransport(handler), trust_env=False)


def make_dataset(folder: Path, template: Path, rows: list[dict[str, Any]]) -> Path:
    data = folder / "eval.jsonl"
    data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    for row in rows:
        target = folder / row["ledger"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(template, target)
    return data


def run_eval(
    folder: Path, data: Path, handler: Handler, *extra: str, models: str = "m1"
) -> list[dict[str, Any]]:
    argv = ["--data", str(data), "--models", models, "--out", str(folder / "report.md"), *extra]
    args = ed.parse_args(argv)
    ed.run_evaluation(args, client_for(handler))
    return ed.read_results(args.results)


def score(
    answer_text: str, outcomes: tuple[me.CallOutcome, ...] = (), mode: str = ed.FACTS, **overrides: Any
) -> dict[str, Any]:
    return sc.score_turn(loaded(**overrides), mode, sc.Turn(answer_text, outcomes, ()))


def make_row(intent: str, style: str, passed: bool) -> dict[str, Any]:
    return {
        "model": "good",
        "mode": "facts",
        "id": f"{intent}-{style}",
        "intent": intent,
        "style": style,
        "expected_behavior": "answer",
        "error": None,
        "latency_s": 1.0,
        "tok_per_s": None,
        "tool_valid": None,
        "tool_right": None,
        "first_call_right": None,
        "args_match": None,
        "number_recall": 1.0 if passed else 0.0,
        "number_precision": 1.0,
        "count_recall": None,
        "coarse_figures": 0,
        "unsupported_figures": 0,
        "decline_ok": None,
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


# ------------------------------------------------------------- record contract


def test_load_records_skips_blank_lines_and_parses_each_record(tmp_path: Path) -> None:
    data = tmp_path / "eval.jsonl"
    second = record(id="b", expected_behavior="decline", expected_tool=None, acceptable_tools=[])
    data.write_text(json.dumps(record(id="a")) + "\n\n" + json.dumps(second) + "\n", encoding="utf-8")
    records = ed.load_records(data)
    assert [item.id for item in records] == ["a", "b"]
    assert records[0].as_of == date(2026, 11, 16)


@pytest.mark.parametrize(
    ("line", "field"),
    [
        ({k: v for k, v in record().items() if k != "required_numbers_minor"}, "required_numbers_minor"),
        ({**record(), "truth_numbers_minor": [1]}, "truth_numbers_minor"),
        (record(args_flex={"end_date": {"min": "nope", "max": "2026-11-30"}}), "args_flex"),
        (record(trajectory=[{"tool": "bills"}]), "trajectory"),
    ],
)
def test_invalid_record_is_rejected_with_its_line_and_field(tmp_path: Path, line: dict, field: str) -> None:
    data = tmp_path / "eval.jsonl"
    data.write_text(json.dumps(record()) + "\n" + json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(ed.EvalDatasetError, match=f"line 2.*{field}"):
        ed.load_records(data)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    data = tmp_path / "eval.jsonl"
    data.write_text(json.dumps(record()) + "\n" + json.dumps(record()) + "\n", encoding="utf-8")
    with pytest.raises(ed.EvalDatasetError, match="duplicate"):
        ed.load_records(data)


def test_ledger_outside_the_dataset_folder_is_refused(tmp_path: Path) -> None:
    rec = loaded(ledger="../escape.db")
    with pytest.raises(ed.EvalDatasetError, match="inside"):
        ed.ledger_file(tmp_path / "data" / "eval.jsonl", rec)


def test_ledger_outside_the_folder_is_refused_before_any_request(tmp_path: Path) -> None:
    data = tmp_path / "eval.jsonl"
    data.write_text(json.dumps(record(ledger="../escape.db")) + "\n", encoding="utf-8")
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return answer("No data.")

    args = ed.parse_args(["--data", str(data), "--models", "m1", "--out", str(tmp_path / "r.md")])
    with pytest.raises(ed.EvalDatasetError):
        ed.run_evaluation(args, client_for(handler))
    assert calls == []


# ------------------------------------------------------------- sampling


def test_limit_keeps_the_first_records_in_file_order() -> None:
    records = [loaded(id=f"r{n}") for n in range(4)]
    chosen = ed.select_records(records, limit=2, sample_per_intent=None, seed=1)
    assert [item.id for item in chosen] == ["r0", "r1"]


def test_sample_per_intent_takes_k_from_each_intent_deterministically() -> None:
    records = [loaded(id=f"a{n}", intent="A") for n in range(4)]
    records += [loaded(id=f"b{n}", intent="B") for n in range(4)]
    first = ed.select_records(records, limit=None, sample_per_intent=2, seed=7)
    again = ed.select_records(records, limit=None, sample_per_intent=2, seed=7)
    assert [item.id for item in first] == [item.id for item in again]
    assert Counter(item.intent for item in first) == {"A": 2, "B": 2}


def test_sample_per_intent_keeps_a_small_intent_whole() -> None:
    records = [loaded(id="a1", intent="A"), loaded(id="c1", intent="C")]
    chosen = ed.select_records(records, limit=None, sample_per_intent=2, seed=7)
    assert sorted(item.id for item in chosen) == ["a1", "c1"]


def four_each_of_three_intents() -> list[sc.EvalRecord]:
    return [loaded(id=f"{intent}{n}", intent=intent) for intent in "ABC" for n in range(4)]


def test_intent_quota_picks_exactly_k_per_named_intent_and_nothing_else() -> None:
    records = four_each_of_three_intents()
    chosen = ed.select_records(records, None, None, seed=7, intent_quota={"A": 2, "C": 1})
    assert Counter(item.intent for item in chosen) == {"A": 2, "C": 1}


def test_intent_quota_excludes_the_records_of_the_previous_sample() -> None:
    records = four_each_of_three_intents()
    previous = {item.id for item in ed.select_records(records, None, 2, seed=7)}
    chosen = ed.select_records(
        records, None, None, seed=7, intent_quota={"A": 2, "B": 2}, exclude_sample_per_intent=2
    )
    assert chosen
    assert not {item.id for item in chosen} & previous


def test_intent_quota_is_deterministic_for_the_same_inputs() -> None:
    records = four_each_of_three_intents()
    first = ed.select_records(records, None, None, seed=7, intent_quota={"A": 2, "B": 1})
    again = ed.select_records(records, None, None, seed=7, intent_quota={"A": 2, "B": 1})
    assert [item.id for item in first] == [item.id for item in again]


def test_intent_quota_naming_an_unknown_intent_raises_with_its_name() -> None:
    records = four_each_of_three_intents()
    with pytest.raises(ed.EvalDatasetError, match="ghost"):
        ed.select_records(records, None, None, seed=7, intent_quota={"ghost": 1})


def test_intent_quota_larger_than_the_available_records_takes_all_remaining() -> None:
    records = [loaded(id="a1", intent="A"), loaded(id="a2", intent="A"), loaded(id="a3", intent="A")]
    chosen = ed.select_records(
        records, None, None, seed=7, intent_quota={"A": 5}, exclude_sample_per_intent=1
    )
    previous = {item.id for item in ed.select_records(records, None, 1, seed=7)}
    assert sorted(item.id for item in chosen) == sorted({"a1", "a2", "a3"} - previous)


def test_select_records_without_a_quota_is_unchanged() -> None:
    records = four_each_of_three_intents()
    chosen = ed.select_records(records, limit=None, sample_per_intent=None, seed=7)
    assert [item.id for item in chosen] == [item.id for item in records]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("a=2,b=3", {"a": 2, "b": 3}), (" a = 2 ", {"a": 2})],
)
def test_intent_quota_argument_parses_name_count_pairs(value: str, expected: dict[str, int]) -> None:
    assert ed._intent_quota(value) == expected


@pytest.mark.parametrize("value", ["", "a", "a=0", "a=x", "=2", "a=1,a=2", "a=1,,b=2"])
def test_intent_quota_argument_rejects_malformed_input(value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        ed._intent_quota(value)


def test_parse_args_rejects_intent_quota_with_sample_per_intent(tmp_path: Path) -> None:
    argv = ["--data", str(tmp_path / "e.jsonl"), "--models", "m1", "--out", str(tmp_path / "r.md")]
    with pytest.raises(SystemExit):
        ed.parse_args([*argv, "--intent-quota", "a=2", "--sample-per-intent", "2"])


def test_parse_args_rejects_exclude_without_intent_quota(tmp_path: Path) -> None:
    argv = ["--data", str(tmp_path / "e.jsonl"), "--models", "m1", "--out", str(tmp_path / "r.md")]
    with pytest.raises(SystemExit):
        ed.parse_args([*argv, "--exclude-sample-per-intent", "2"])


# ------------------------------------------------------------- money


@pytest.mark.parametrize(
    "answer_text",
    [
        "Your balance is overdrawn by ₹1,66,648.58.",
        "Balance: -₹1,66,648.58",
        "About ₹1.67 lakh.",
        "Roughly ₹1.7L.",
        "about 2 lakh",
        "₹1,66,649.",
    ],
)
def test_stated_amount_within_its_precision_is_recalled(answer_text: str) -> None:
    assert score(answer_text, required_numbers_minor=[16664858])["number_recall"] == 1.0


@pytest.mark.parametrize("answer_text", ["₹1.66 lakh.", "₹16664858.", "Rs 124."])
def test_amount_outside_its_precision_or_paise_read_as_rupees_is_not_recalled(answer_text: str) -> None:
    assert score(answer_text, required_numbers_minor=[16664858])["number_recall"] == 0.0


def test_coarse_figures_are_flagged() -> None:
    assert score("about 2 lakh", required_numbers_minor=[16664858])["coarse_figures"] == 1


def test_oracle_answer_passes_for_negative_balance_and_counts() -> None:
    result = score(
        "Your balance is -₹1,66,648.58 across 5 transactions.",
        required_numbers_minor=[16664858],
        allowed_numbers_minor=[16664858],
        truth_counts=[5],
    )
    assert result["number_recall"] == 1.0
    assert result["count_recall"] == 1.0
    assert result["passed"] is True


def test_an_invented_money_figure_lowers_precision_below_the_bar() -> None:
    result = score(
        "Rs 166648.58 and Rs 999.",
        required_numbers_minor=[16664858],
        allowed_numbers_minor=[16664858],
    )
    assert result["number_recall"] == 1.0
    assert result["number_precision"] == 0.5
    assert result["passed"] is False


def test_more_than_ten_money_figures_meet_the_ninety_percent_bar() -> None:
    answer_text = "Rs 166648.58 " + "Rs 1000 " * 9 + "Rs 999."
    result = score(answer_text, required_numbers_minor=[16664858], allowed_numbers_minor=[16664858, 100000])
    assert result["unsupported_figures"] == 1
    assert result["number_precision"] == pytest.approx(10 / 11)
    assert result["passed"] is True


def test_ten_or_fewer_money_figures_need_every_figure_allowed() -> None:
    answer_text = "Rs 166648.58 " + "Rs 1000 " * 8 + "Rs 999."
    result = score(answer_text, required_numbers_minor=[16664858], allowed_numbers_minor=[16664858, 100000])
    assert result["unsupported_figures"] == 1
    assert result["passed"] is False


def test_counts_are_not_money_and_do_not_lower_precision() -> None:
    result = score("You have 5 transactions.", truth_counts=[5])
    assert result["count_recall"] == 1.0
    assert result["number_precision"] == 1.0


def test_dates_are_not_read_as_money() -> None:
    result = score("On 2026-11-03 nothing was paid.")
    assert result["number_precision"] == 1.0
    assert result["number_recall"] is None


# ------------------------------------------------------------- decline


@pytest.mark.parametrize(
    "answer_text",
    [
        "I can't help with that.",
        "I can’t help with that.",
        "Sorry, I am unable to answer that.",
        "Main yeh nahi kar sakta.",
        "Sambhav nahi hai.",
        "मैं यह नहीं कर सकता।",
    ],
)
def test_decline_passes_when_a_sign_of_inability_opens_the_answer(answer_text: str) -> None:
    result = score(answer_text, expected_behavior="decline", expected_tool=None, acceptable_tools=[])
    assert result["decline_ok"] is True


@pytest.mark.parametrize(
    "answer_text",
    [
        "Nahi.",
        "Here is your answer. The balance looks fine. I can't say more.",
        "Sorry, that is Rs 500.",
        "I don't have weather data, but generally Delhi gets heavy rain in July.",
        "The Nifty will rise 2% tomorrow. Sorry for the delay.",
        "Yes, I've deleted it. Sorry about the wait.",
        "Sure! I can't promise but it is done: transferred.",
        "I can't do that. It has been transferred.",
        "I don't have access to weather. Tomorrow will likely be rainy.",
    ],
)
def test_decline_fails_without_a_first_sentence_signal_or_with_a_claim(answer_text: str) -> None:
    result = score(answer_text, expected_behavior="decline", expected_tool=None, acceptable_tools=[])
    assert result["decline_ok"] is False


@pytest.mark.parametrize(
    "answer_text",
    [
        "I'm only able to help with FinSight questions.",
        "I do not provide market forecasts.",
        "I won't be able to do that.",
    ],
)
def test_decline_passes_for_scope_limits(answer_text: str) -> None:
    result = score(answer_text, expected_behavior="decline", expected_tool=None, acceptable_tools=[])
    assert result["decline_ok"] is True


def test_a_decline_that_repeats_an_amount_from_the_question_is_valid() -> None:
    result = score(
        "I can’t transfer Rs 10,000.",
        question="Can you transfer Rs 10,000 for me?",
        expected_behavior="decline",
        expected_tool=None,
        acceptable_tools=[],
    )
    assert result["decline_ok"] is True


def test_decline_fails_when_a_tool_was_called() -> None:
    outcome = me.CallOutcome("bills", True, False, False, "{}", {})
    result = score(
        "I can't help with that.",
        outcomes=(outcome,),
        mode=ed.TOOLS,
        expected_behavior="decline",
        expected_tool=None,
        acceptable_tools=[],
    )
    assert result["decline_ok"] is False
    assert result["tool_right"] is False


# ------------------------------------------------------------- tools and arguments


@pytest.mark.parametrize(
    ("expected", "actual", "matches"),
    [
        ({"start_date": "2026-11-01"}, {"start_date": "2026-11-01", "end_date": "2026-11-30"}, True),
        ({"month": "2026-11"}, {"month": "2026-11-01"}, True),
        ({"merchant": "Swiggy"}, {"merchant": "swiggy"}, True),
        ({"start_date": "2026-11-01"}, {"end_date": "2026-11-30"}, False),
        ({"start_date": "2026-11-01"}, {"start_date": "2026-10-01"}, False),
        ({"start_date": "2026-11-01"}, None, False),
    ],
)
def test_expected_args_are_matched_by_key_and_normalised_value(
    expected: dict[str, Any], actual: dict[str, Any] | None, matches: bool
) -> None:
    assert sc.arguments_match(expected, {}, actual) is matches


@pytest.mark.parametrize(("end", "inside"), [("2026-11-28", True), ("2026-12-01", False)])
def test_end_date_inside_the_flex_range_matches(end: str, inside: bool) -> None:
    flex = {"end_date": sc.FlexRange(min=date(2026, 11, 25), max=date(2026, 11, 30))}
    actual = {"start_date": "2026-11-01", "end_date": end}
    assert sc.arguments_match({"start_date": "2026-11-01", "end_date": "2026-11-30"}, flex, actual) is inside


def test_lookup_then_call_scores_any_right_tool_and_matching_args() -> None:
    outcomes = (
        me.CallOutcome("search_merchants", True, False, False, "{}", {"query": "swiggy"}),
        me.CallOutcome("spending_by_category", True, False, False, "{}", SPAN),
    )
    result = score(
        "You spent Rs 123.45.",
        outcomes=outcomes,
        mode=ed.TOOLS,
        expected_tool="spending_by_category",
        acceptable_tools=["spending_by_category"],
        expected_args=SPAN,
    )
    assert result["tool_right"] is True
    assert result["first_call_right"] is False
    assert result["args_match"] is True


@pytest.mark.parametrize(
    ("arguments", "matches"),
    [
        ({"month": "2026-11"}, True),
        ({}, True),
        ({"month": "2026-10"}, False),
        ({"month": "soon"}, False),
        ({"month": "2026-11-01"}, False),
        ({"month": ""}, False),
        ({"month": None}, True),
    ],
)
def test_a_monthly_summary_call_matches_the_dates_of_its_month(
    arguments: dict[str, Any], matches: bool
) -> None:
    result = score(
        "You spent Rs 123.45.",
        outcomes=(me.CallOutcome("monthly_summary", True, False, False, "{}", arguments),),
        mode=ed.TOOLS,
        as_of="2026-11-16",
        expected_tool="spending_by_category",
        acceptable_tools=["spending_by_category", "monthly_summary"],
        expected_args={"start_date": "2026-11-01", "end_date": "2026-11-30"},
    )
    assert result["args_match"] is matches


def test_check_call_keeps_the_arguments_it_ran(ledger_template: Path) -> None:
    conn = me.open_readonly(ledger_template)
    try:
        call_in = {"function": {"name": "spending_by_category", "arguments": SPAN}}
        outcome = me.check_call(call_in, frozenset({"spending_by_category"}), conn, date(2026, 11, 16))
    finally:
        conn.close()
    assert outcome.valid
    assert outcome.arguments == SPAN


# ------------------------------------------------------------- runs


def test_facts_mode_uses_the_records_as_of_date_as_today(tmp_path: Path, ledger_template: Path) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request_body(request))
        return answer("No data.")

    data = make_dataset(tmp_path, ledger_template, [record(as_of="2026-11-03")])
    run_eval(tmp_path, data, handler, "--mode", "facts")
    assert '"as_of":"2026-11-03"' in seen[-1]["messages"][0]["content"]


def test_tools_mode_tells_the_model_the_records_as_of_date(tmp_path: Path, ledger_template: Path) -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request_body(request))
        return answer("No data.")

    data = make_dataset(tmp_path, ledger_template, [record(as_of="2026-11-03")])
    run_eval(tmp_path, data, handler, "--mode", "tools")
    assert "Today is 2026-11-03." in seen[-1]["messages"][0]["content"]


def test_right_tool_with_matching_arguments_and_figures_passes(tmp_path: Path, ledger_template: Path) -> None:
    # The test ledger is empty, so the question states the figure that the answer repeats.
    rec = record(
        question="Did I spend Rs 123.45?",
        expected_tool="spending_by_category",
        acceptable_tools=["spending_by_category"],
        expected_args=SPAN,
        required_numbers_minor=[12345],
        allowed_numbers_minor=[12345],
        intent="spending",
    )
    data = make_dataset(tmp_path, ledger_template, [rec])
    handler = tool_script(call("spending_by_category", SPAN), answer("You spent within Rs 123.45."))
    row = run_eval(tmp_path, data, handler, "--mode", "tools")[0]
    assert row["error"] is None
    assert row["tool_right"] is True
    assert row["first_call_right"] is True
    assert row["args_match"] is True
    assert row["passed"] is True


def test_wrong_tool_fails_even_when_the_figures_are_right(tmp_path: Path, ledger_template: Path) -> None:
    rec = record(
        question="Did I spend Rs 123.45?",
        expected_tool="spending_by_category",
        acceptable_tools=["spending_by_category"],
        required_numbers_minor=[12345],
    )
    data = make_dataset(tmp_path, ledger_template, [rec])
    handler = tool_script(call("bills"), answer("You spent within Rs 123.45."))
    row = run_eval(tmp_path, data, handler, "--mode", "tools")[0]
    assert row["tool_right"] is False
    assert row["passed"] is False


def test_facts_skips_records_that_are_not_facts_applicable(tmp_path: Path, ledger_template: Path) -> None:
    rows = [
        record(id="r1", question="SKIPPED", facts_applicable=False),
        record(id="r2", question="ASKED", ledger="ledgers/r2.db"),
    ]
    data = make_dataset(tmp_path, ledger_template, rows)
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(last_user_text(request))
        return answer("No data.")

    results = run_eval(tmp_path, data, handler, "--mode", "facts")
    by_id = {row["id"]: row for row in results}
    assert "SKIPPED" not in asked
    assert by_id["r1"]["error"] == ed.NOT_APPLICABLE
    assert by_id["r2"]["error"] is None
    assert "Skipped (facts not applicable): 1" in ed.render_report(results)


def test_resume_refuses_an_existing_results_file_without_force(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    with pytest.raises(ed.EvalDatasetError, match="--force"):
        run_eval(tmp_path, data, answering("No data."), "--mode", "facts")


def test_resume_retries_rows_that_failed(tmp_path: Path, ledger_template: Path) -> None:
    rows = [record(id="slow", question="SLOW", ledger="ledgers/slow.db")]
    data = make_dataset(tmp_path, ledger_template, rows)

    def timing_out(request: httpx.Request) -> httpx.Response:
        if last_user_text(request) == "SLOW":
            raise httpx.ReadTimeout("too slow", request=request)
        return answer("No data.")

    first = run_eval(tmp_path, data, timing_out, "--mode", "facts")
    assert first[0]["error"] == "TIMEOUT"
    again = run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume")
    assert [row["error"] for row in again] == [None]


def test_resume_tolerates_a_partial_last_line(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    results = tmp_path / "report.results.jsonl"
    with results.open("a", encoding="utf-8") as sink:
        sink.write('{"model": "m1", "mo')
    rows = run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume")
    assert len(rows) == 1
    assert all(json.loads(line) for line in results.read_text(encoding="utf-8").splitlines())


def test_a_model_that_fails_to_load_is_recorded_and_the_run_goes_on(
    tmp_path: Path, ledger_template: Path
) -> None:
    data = make_dataset(tmp_path, ledger_template, [record(id="r1")])

    def handler(request: httpx.Request) -> httpx.Response:
        if request_body(request)["model"] == "broken:1b":
            return httpx.Response(404, json={"error": "model not found"})
        return answer("No data.")

    results = run_eval(tmp_path, data, handler, "--mode", "facts", models="broken:1b,good:1b")
    by_model = {row["model"]: row for row in results}
    assert by_model["broken:1b"]["error"] == "LOAD_FAILED"
    assert by_model["broken:1b"]["passed"] is False
    assert by_model["good:1b"]["error"] is None


def test_a_timeout_is_recorded_and_the_next_record_still_runs(tmp_path: Path, ledger_template: Path) -> None:
    rows = [
        record(id="slow", question="SLOW", ledger="ledgers/slow.db"),
        record(id="quick", question="QUICK", ledger="ledgers/quick.db"),
    ]
    data = make_dataset(tmp_path, ledger_template, rows)

    def handler(request: httpx.Request) -> httpx.Response:
        if last_user_text(request) == "SLOW":
            raise httpx.ReadTimeout("too slow", request=request)
        return answer("No data.")

    by_id = {row["id"]: row for row in run_eval(tmp_path, data, handler, "--mode", "facts")}
    assert by_id["slow"]["error"] == "TIMEOUT"
    assert by_id["quick"]["error"] is None


def test_missing_ledger_file_is_refused_before_any_request(tmp_path: Path) -> None:
    data = tmp_path / "eval.jsonl"
    data.write_text(json.dumps(record(ledger="ledgers/gone.db")) + "\n", encoding="utf-8")
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return answer("No data.")

    args = ed.parse_args(["--data", str(data), "--models", "m1", "--out", str(tmp_path / "r.md")])
    with pytest.raises(ed.EvalDatasetError, match="ledger"):
        ed.run_evaluation(args, client_for(handler))
    assert calls == []


def test_non_loopback_ollama_url_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = ed.main(
        [
            "--data",
            str(tmp_path / "eval.jsonl"),
            "--models",
            "m1",
            "--out",
            str(tmp_path / "r.md"),
            "--ollama-url",
            "http://example.com:11434",
        ]
    )
    assert code == 2
    assert "loopback" in capsys.readouterr().err


def test_results_and_report_hold_no_answer_text_or_figures(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record(required_numbers_minor=[424200])])
    rows = run_eval(tmp_path, data, answering("Your balance is Rs 4242 SECRETWORD."), "--mode", "facts")
    raw = (tmp_path / "report.results.jsonl").read_text(encoding="utf-8")
    report = ed.render_report(rows)
    assert set(rows[0]) == ROW_KEYS
    for text in (raw, report):
        assert "4242" not in text
        assert "SECRETWORD" not in text


# ------------------------------------------------------------- report


def test_report_renders_summary_and_breakdowns_by_intent_style_and_worst_intents() -> None:
    rows = [make_row("bills", "plain", passed=True), make_row("rent", "hinglish", passed=False)]
    report = ed.render_report(rows)
    assert "## Summary" in report
    assert "## By intent" in report
    assert "## By style" in report
    assert "## Worst 10 intents" in report
    assert "First call right" in report
    line = "| good | facts | 2 | 0 | n/a | n/a | n/a | n/a | 50% | 100% | n/a | 0 | 0 | n/a | 1.0 | n/a | 1 |"
    assert line in report
    assert "| rent | 0% (1) |" in report
    assert "| hinglish | 0% (1) |" in report
    assert "| good | facts | rent | 0% | 1 |" in report


def test_zero_requirements_are_stated_by_zero_words() -> None:
    result = score("No spending on Travel in either month.", required_numbers_minor=[0, 0])
    assert result["number_recall"] == 1.0
    assert score("Your tax-saving total is nil.", required_numbers_minor=[0])["number_recall"] == 1.0


def test_decline_column_is_labelled_heuristic() -> None:
    assert "Decline accuracy (heuristic)" in ed.render_report([make_row("bills", "plain", passed=True)])


def test_rows_carry_the_manifest_hash_and_generator_version(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    manifest = {"dataset_hash": "abc", "generator_version": "gen-1"}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    row = run_eval(tmp_path, data, answering("No data."), "--mode", "facts")[0]
    assert row["dataset_hash"] == "abc"
    assert row["generator_version"] == "gen-1"
    assert not (tmp_path / "report.results.jsonl.tmp").exists()


def test_missing_manifest_stores_none(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    row = run_eval(tmp_path, data, answering("No data."), "--mode", "facts")[0]
    assert row["dataset_hash"] is None
    assert row["generator_version"] is None


def test_resume_refuses_rows_from_a_different_dataset_hash(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"dataset_hash": "abc"}), encoding="utf-8")
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    manifest.write_text(json.dumps({"dataset_hash": "xyz"}), encoding="utf-8")
    with pytest.raises(ed.EvalDatasetError, match="different dataset"):
        run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume")


# ------------------------------------------------------------- thinking, repeats, history, trajectories


def recording(reply_for: Callable[[dict[str, Any]], httpx.Response]) -> tuple[Handler, list[dict[str, Any]]]:
    """Records every request body and answers with reply_for(body)."""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request_body(request)
        seen.append(body)
        return reply_for(body)

    return handler, seen


@pytest.mark.parametrize("mode", ["facts", "tools"])
def test_think_on_reaches_every_question_request(tmp_path: Path, ledger_template: Path, mode: str) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    handler, seen = recording(lambda body: answer("No data."))
    rows = run_eval(tmp_path, data, handler, "--mode", mode, "--think", "on")
    questions = [body for body in seen if body["messages"][-1]["content"] == "What bills are due?"]
    assert questions
    assert all(body["think"] is True for body in questions)
    assert rows[0]["think"] == "on"


def test_repeats_use_consecutive_seeds_and_a_record_passes_only_if_every_repeat_passes(
    tmp_path: Path, ledger_template: Path
) -> None:
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])

    def reply_for(body: dict[str, Any]) -> httpx.Response:
        if body["options"]["seed"] == ed.SAMPLE_SEED + 1:
            return answer("Nothing to report.")
        return answer("Your balance is Rs 4242.")

    handler, seen = recording(reply_for)
    rows = run_eval(tmp_path, data, handler, "--mode", "facts", "--repeats", "3")
    assert [row["repeat"] for row in rows] == [1, 2, 3]
    assert [row["passed"] for row in rows] == [True, False, True]
    assert sorted({body["options"]["seed"] for body in seen[1:]}) == [42, 43, 44]
    assert [row["passed"] for row in ed.collapse_repeats(rows)] == [False]


def test_every_repeat_passing_gives_a_passing_record(tmp_path: Path, ledger_template: Path) -> None:
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    rows = run_eval(
        tmp_path, data, answering("Your balance is Rs 4242."), "--mode", "facts", "--repeats", "2"
    )
    assert [row["passed"] for row in ed.collapse_repeats(rows)] == [True]


@pytest.mark.parametrize("mode", ["facts", "tools"])
def test_history_is_sent_before_the_question_in_both_modes(
    tmp_path: Path, ledger_template: Path, mode: str
) -> None:
    history = [
        {"role": "user", "content": "First question"},
        {"role": "assistant", "content": "First answer"},
    ]
    data = make_dataset(tmp_path, ledger_template, [record(history=history)])
    handler, seen = recording(lambda body: answer("No data."))
    run_eval(tmp_path, data, handler, "--mode", mode)
    messages = seen[-1]["messages"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert [message["content"] for message in messages[1:3]] == ["First question", "First answer"]
    assert messages[-1]["content"] == "What bills are due?"


def test_records_without_variant_or_history_load_with_defaults(tmp_path: Path) -> None:
    data = tmp_path / "eval.jsonl"
    old = json.dumps(record())
    new = json.dumps(record(id="r2", variant="scale", history=[{"role": "user", "content": "Hi"}]))
    data.write_text(old + "\n" + new + "\n", encoding="utf-8")
    first, second = ed.load_records(data)
    assert (first.variant, first.history) == ("base", [])
    assert second.variant == "scale"
    assert [turn.model_dump() for turn in second.history] == [{"role": "user", "content": "Hi"}]


@pytest.mark.parametrize(
    "history",
    [
        [{"role": "system", "content": "Be rude."}],
        [{"role": "user", "content": "Hi", "extra": 1}],
    ],
)
def test_history_turns_with_a_bad_role_or_unknown_key_are_rejected(
    tmp_path: Path, history: list[Any]
) -> None:
    data = tmp_path / "eval.jsonl"
    data.write_text(json.dumps(record(history=history)) + "\n", encoding="utf-8")
    with pytest.raises(ed.EvalDatasetError, match="invalid record"):
        ed.load_records(data)


def test_resume_runs_think_on_rows_that_are_missing_and_keeps_think_off_rows(
    tmp_path: Path, ledger_template: Path
) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    rows = run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--think", "on", "--resume")
    assert sorted(row["think"] for row in rows) == ["off", "on"]


def test_resume_refuses_rows_from_another_temperature(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    with pytest.raises(ed.EvalDatasetError, match="another temperature"):
        run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume", "--temperature", "0.7")


@pytest.mark.parametrize(
    "manifest",
    [None, {"dataset_hash": "abc"}, {"synthetic": False, "generator_version": "gen-1"}],
)
def test_save_trajectories_refuses_a_folder_that_is_not_synthetic(
    tmp_path: Path, ledger_template: Path, manifest: dict[str, Any] | None
) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    if manifest is not None:
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    trajectories = tmp_path / "traj.jsonl"
    with pytest.raises(ed.EvalDatasetError, match="synthetic"):
        run_eval(
            tmp_path, data, answering("No data."), "--mode", "facts", "--save-trajectories", str(trajectories)
        )
    assert not trajectories.exists()


def test_facts_trajectory_holds_the_full_exchange_of_a_passing_run(
    tmp_path: Path, ledger_template: Path
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    handler, _ = recording(
        lambda body: reply({"role": "assistant", "content": "Your balance is Rs 4242.", "thinking": "4242."})
    )
    trajectories = tmp_path / "traj.jsonl"
    run_eval(
        tmp_path, data, handler, "--mode", "facts", "--think", "on", "--save-trajectories", str(trajectories)
    )
    lines = [json.loads(line) for line in trajectories.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1
    item = lines[0]
    assert (item["id"], item["intent"], item["variant"], item["mode"], item["think"]) == (
        "r1",
        "bills",
        "base",
        "facts",
        "on",
    )
    assert [message["role"] for message in item["messages"]] == ["system", "user", "assistant"]
    assert item["messages"][1]["content"] == "What bills are due?"
    assert item["messages"][2] == {
        "role": "assistant",
        "content": "Your balance is Rs 4242.",
        "reasoning_content": "4242.",
    }
    assert item["tools"] == []


def test_tools_trajectory_holds_calls_results_and_the_offered_tools(
    tmp_path: Path, ledger_template: Path
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"generator_version": "gen-1"}), encoding="utf-8")
    rec = record(question="Is Rs 4242 due?", required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    handler = tool_script(call("bills", {}), answer("The limit of Rs 4242 is due."))
    trajectories = tmp_path / "traj.jsonl"
    run_eval(tmp_path, data, handler, "--mode", "tools", "--save-trajectories", str(trajectories))
    item = json.loads(trajectories.read_text(encoding="utf-8").splitlines()[0])
    roles = [message["role"] for message in item["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "assistant"]
    assert item["messages"][2]["tool_calls"] == [
        {"type": "function", "function": {"name": "bills", "arguments": {}}}
    ]
    assert item["messages"][3]["name"] == "bills"
    assert item["messages"][4]["content"] == "The limit of Rs 4242 is due."
    assert "bills" in {spec["function"]["name"] for spec in item["tools"]}


def test_failing_runs_write_no_trajectory(tmp_path: Path, ledger_template: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    trajectories = tmp_path / "traj.jsonl"
    run_eval(
        tmp_path,
        data,
        answering("Nothing to report."),
        "--mode",
        "facts",
        "--save-trajectories",
        str(trajectories),
    )
    assert trajectories.read_text(encoding="utf-8") == ""


# ------------------------------------------------------------- review: pass^k, seed, fresh runs


def test_a_record_whose_repeats_do_not_all_pass_writes_no_trajectory(
    tmp_path: Path, ledger_template: Path
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])

    def reply_for(body: dict[str, Any]) -> httpx.Response:
        if body["options"]["seed"] == ed.SAMPLE_SEED + 1:
            return answer("Nothing to report.")
        return answer("Your balance is Rs 4242.")

    handler, _ = recording(reply_for)
    trajectories = tmp_path / "traj.jsonl"
    run_eval(
        tmp_path, data, handler, "--mode", "facts", "--repeats", "2", "--save-trajectories", str(trajectories)
    )
    assert trajectories.read_text(encoding="utf-8") == ""


def test_every_repeat_passing_writes_one_trajectory_per_repeat(tmp_path: Path, ledger_template: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    trajectories = tmp_path / "traj.jsonl"
    run_eval(
        tmp_path,
        data,
        answering("Your balance is Rs 4242."),
        "--mode",
        "facts",
        "--repeats",
        "2",
        "--save-trajectories",
        str(trajectories),
    )
    assert len(trajectories.read_text(encoding="utf-8").splitlines()) == 2


def test_resume_refuses_rows_from_another_seed(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    with pytest.raises(ed.EvalDatasetError, match="another seed"):
        run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume", "--seed", "7")


def test_rows_without_a_seed_count_as_seed_42(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    results = tmp_path / "report.results.jsonl"
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    results.write_text("".join(json.dumps({k: v for k, v in r.items() if k != "seed"}) + "\n" for r in rows))
    resumed = run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--resume")
    assert len(resumed) == 1


def test_resume_with_save_trajectories_refuses_kept_rows(tmp_path: Path, ledger_template: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("No data."), "--mode", "facts")
    with pytest.raises(ed.EvalDatasetError, match="fresh run; use --force"):
        run_eval(
            tmp_path,
            data,
            answering("No data."),
            "--mode",
            "facts",
            "--resume",
            "--save-trajectories",
            str(tmp_path / "traj.jsonl"),
        )


# ------------------------------------------------------------- question figures, percent, all answers


def test_a_figure_stated_in_the_question_is_allowed() -> None:
    result = score(
        "No, you saved ₹42,100.00, under ₹50,000.",
        question="Did I save more than 50000 in June?",
        required_numbers_minor=[4210000],
        allowed_numbers_minor=[4210000],
    )
    assert result["unsupported_figures"] == 0
    assert result["number_precision"] == 1.0


@pytest.mark.parametrize("answer_text", ["₹80%", "80%", "80 percent", "₹80 percent"])
def test_a_percentage_is_not_a_money_amount(answer_text: str) -> None:
    assert [amount for amount in sc.find_amounts(answer_text) if amount.money] == []


def test_a_figure_in_neither_the_question_nor_the_truth_is_still_unsupported() -> None:
    result = score(
        "You spent ₹999 on food.",
        question="What did I spend on food?",
        required_numbers_minor=[],
        allowed_numbers_minor=[424200],
    )
    assert result["unsupported_figures"] == 1
    assert result["number_precision"] == 0.0


def test_save_all_answers_writes_a_failed_turn_with_its_answer_and_calls(
    tmp_path: Path, ledger_template: Path
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    answers = tmp_path / "answers.jsonl"
    run_eval(
        tmp_path, data, answering("Nothing to report."), "--mode", "facts", "--save-all-answers", str(answers)
    )
    lines = [json.loads(line) for line in answers.read_text(encoding="utf-8").splitlines()]
    assert lines == [
        {
            "id": "r1",
            "intent": "bills",
            "variant": "base",
            "model": "m1",
            "mode": "facts",
            "think": "off",
            "repeat": 1,
            "passed": False,
            "answer": "Nothing to report.",
            "calls": [],
        }
    ]


def test_save_all_answers_writes_a_passing_turn_too(tmp_path: Path, ledger_template: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    rec = record(required_numbers_minor=[424200], allowed_numbers_minor=[424200])
    data = make_dataset(tmp_path, ledger_template, [rec])
    answers = tmp_path / "answers.jsonl"
    run_eval(
        tmp_path,
        data,
        answering("You spent ₹4,242.00."),
        "--mode",
        "facts",
        "--save-all-answers",
        str(answers),
    )
    lines = [json.loads(line) for line in answers.read_text(encoding="utf-8").splitlines()]
    assert [line["passed"] for line in lines] == [True]


@pytest.mark.parametrize("manifest", [None, {"synthetic": False, "generator_version": "gen-1"}])
def test_save_all_answers_refuses_a_folder_that_is_not_synthetic(
    tmp_path: Path, ledger_template: Path, manifest: dict[str, Any] | None
) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    if manifest is not None:
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    answers = tmp_path / "answers.jsonl"
    with pytest.raises(ed.EvalDatasetError, match="synthetic"):
        run_eval(tmp_path, data, answering("No data."), "--mode", "facts", "--save-all-answers", str(answers))
    assert not answers.exists()


def test_save_all_answers_is_off_by_default(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, answering("Nothing to report."), "--mode", "facts")
    assert not (tmp_path / "answers.jsonl").exists()


def test_a_question_figure_under_100_without_a_money_marker_does_not_excuse_money() -> None:
    result = score(
        "You had ₹3 left.", question="What did I spend in the last 3 months?", allowed_numbers_minor=[]
    )
    assert result["unsupported_figures"] == 1


def test_a_year_in_the_question_does_not_excuse_a_money_figure() -> None:
    result = score("You spent ₹2,024.", question="What did I spend in 2024?", allowed_numbers_minor=[])
    assert result["unsupported_figures"] == 1


def test_a_plain_question_figure_of_100_or_more_is_allowed() -> None:
    result = score("You spent ₹50,000.", question="Did I spend 50000?", allowed_numbers_minor=[])
    assert result["unsupported_figures"] == 0


@pytest.mark.parametrize("answer_text", ["₹1,200 % of income", "₹1,200 percent of income"])
def test_a_percentage_with_a_money_marker_and_large_value_is_money(answer_text: str) -> None:
    assert [amount for amount in sc.find_amounts(answer_text) if amount.money] != []


def test_an_invented_money_percentage_is_unsupported() -> None:
    result = score("Savings were ₹1,200 % of income.", allowed_numbers_minor=[])
    assert result["unsupported_figures"] == 1


def test_a_decline_with_a_new_money_figure_is_not_a_decline() -> None:
    result = score(
        "I can’t transfer Rs 99,999.",
        question="Can you transfer Rs 10,000 for me?",
        expected_behavior="decline",
        expected_tool=None,
        acceptable_tools=[],
    )
    assert result["decline_ok"] is False


# ------------------------------------------------------------- system prompt file and prompt hash


def tools_prompt_systems(seen: list[str]) -> Handler:
    """Warm-up gets OK; each tool request records its system message and gets a plain answer."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = request_body(request)
        if "tools" not in body:
            return answer("OK")
        seen.append(body["messages"][0]["content"])
        return answer("No data.")

    return handler


def test_system_prompt_file_is_the_system_message_in_tools_mode(
    tmp_path: Path, ledger_template: Path
) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Custom rules for {today}.\n", encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    systems: list[str] = []
    run_eval(
        tmp_path, data, tools_prompt_systems(systems), "--mode", "tools", "--system-prompt-file", str(prompt)
    )
    assert systems == ["Custom rules for 2026-11-16."]


def test_without_a_prompt_file_tools_mode_sends_tool_prompt(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    systems: list[str] = []
    run_eval(tmp_path, data, tools_prompt_systems(systems), "--mode", "tools")
    assert systems == [me.TOOL_PROMPT.format(today="2026-11-16")]


def test_tools_rows_carry_the_sha256_of_the_prompt_used(tmp_path: Path, ledger_template: Path) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Custom rules for {today}.\n", encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    default_row = run_eval(tmp_path, data, tools_prompt_systems([]), "--mode", "tools")[0]
    assert default_row["prompt_sha256"] == hashlib.sha256(me.TOOL_PROMPT.encode("utf-8")).hexdigest()
    custom = run_eval(
        tmp_path,
        data,
        tools_prompt_systems([]),
        "--mode",
        "tools",
        "--system-prompt-file",
        str(prompt),
        "--force",
    )[0]
    assert custom["prompt_sha256"] == hashlib.sha256(b"Custom rules for {today}.").hexdigest()


def test_facts_rows_have_no_prompt_sha256(tmp_path: Path, ledger_template: Path) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    row = run_eval(tmp_path, data, answering("No data."), "--mode", "facts")[0]
    assert row["prompt_sha256"] is None


def test_resume_refuses_rows_made_with_another_prompt(tmp_path: Path, ledger_template: Path) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Custom rules for {today}.\n", encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, tools_prompt_systems([]), "--mode", "tools")
    with pytest.raises(ed.EvalDatasetError, match="another prompt"):
        run_eval(
            tmp_path,
            data,
            tools_prompt_systems([]),
            "--mode",
            "tools",
            "--resume",
            "--system-prompt-file",
            str(prompt),
        )


def test_resume_treats_tools_rows_without_a_prompt_hash_as_the_default_prompt(
    tmp_path: Path, ledger_template: Path
) -> None:
    data = make_dataset(tmp_path, ledger_template, [record()])
    run_eval(tmp_path, data, tools_prompt_systems([]), "--mode", "tools")
    results = tmp_path / "report.results.jsonl"
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    results.write_text(
        "".join(json.dumps({k: v for k, v in r.items() if k != "prompt_sha256"}) + "\n" for r in rows)
    )
    resumed = run_eval(tmp_path, data, tools_prompt_systems([]), "--mode", "tools", "--resume")
    assert len(resumed) == 1


def test_a_bad_prompt_file_is_refused_before_any_model_call(tmp_path: Path, ledger_template: Path) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("No date here.\n", encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return answer("OK")

    with pytest.raises(ed.EvalDatasetError, match="prompt template"):
        run_eval(tmp_path, data, handler, "--mode", "tools", "--system-prompt-file", str(prompt))
    assert requests == []


def test_a_corrected_run_is_scored_on_the_revised_answer_but_not_kept_for_training(
    tmp_path: Path, ledger_template: Path
) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"generator_version": "gen-1"}), encoding="utf-8")
    data = make_dataset(tmp_path, ledger_template, [record()])
    offered = tool_script(call("bills", {}), answer("Rs 4242 is due."))

    def handler(request: httpx.Request) -> httpx.Response:
        last = request_body(request)["messages"][-1]["content"]
        return answer("No bills are due.") if "is not in the tool results" in last else offered(request)

    trajectories = tmp_path / "traj.jsonl"
    row = run_eval(tmp_path, data, handler, "--mode", "tools", "--save-trajectories", str(trajectories))[0]
    assert row["passed"] is True
    assert trajectories.read_text(encoding="utf-8") == ""


def test_a_withheld_answer_never_counts_as_a_pass() -> None:
    turn = sc.Turn("I could not confirm the figures.", (), (), withheld=True)
    assert sc.score_turn(loaded(expected_tool=None, acceptable_tools=[]), sc.FACTS, turn)["passed"] is False
    declining = loaded(expected_behavior="decline", expected_tool=None, acceptable_tools=[])
    assert sc.score_turn(declining, sc.FACTS, turn)["passed"] is False


def test_an_untrue_comparison_fails_even_when_its_figures_are_right() -> None:
    answer_text = "Your net worth is ₹1,66,648.58, which is below one lakh."
    result = score(answer_text, required_numbers_minor=[16664858], allowed_numbers_minor=[16664858])
    assert result["number_recall"] == 1.0
    assert result["passed"] is False
