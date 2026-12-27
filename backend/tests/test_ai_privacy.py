"""Categories marked "Keep private from AI" must not reach the chat assistant, the insight or MCP.

The ledger holds a private spending and a private income category next to ordinary data. Payloads are
compared before the flag is set, while it is set and after it is cleared again.
"""

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai import assistant, tool_agent
from app.ai.zero_spend import with_zero_rows
from app.api.v1 import ai as ai_routes
from app.finance import ai_privacy
from app.finance.ledger_service import LedgerService
from app.mcp import server, tools
from tests.api_helpers import API, ApiEnv, build_env, key
from tests.test_mcp_tools import insert_merchant, set_merchant
from tests.test_tool_agent import provider_for, run, scripted, text, tool_call

TODAY = date(2026, 11, 12)
RANGES = [("2026-10-01", "2026-10-31"), ("2026-11-01", "2026-11-30"), ("2026-01-01", "2026-12-31")]
PRIVATE_WORDS = [
    "Therapy",
    "Counselling",
    "Dr Rao",
    "Mindspace",
    "anxiety",
    "Panic",
    "Asha Confidant",
    "Listener fee",
]


@dataclass
class Ledger:
    account: str
    therapy: str
    counselling: str
    food: str
    private_ids: list[str] = field(default_factory=list)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path)
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def ro(env: ApiEnv) -> Iterator[sqlite3.Connection]:
    conn = server.open_readonly(Path(env.settings.db_path))
    yield conn
    conn.close()


def patch_tx(env: ApiEnv, transaction_id: str, body: dict[str, Any], version: int = 1) -> None:
    response = env.client.patch(
        f"{API}/transactions/{transaction_id}", json=body, headers={"If-Match": str(version)}
    )
    assert response.status_code == 200, response.text


def set_private(env: ApiEnv, ledger: Ledger, value: bool) -> None:
    for category_id in (ledger.therapy, ledger.counselling):
        response = env.client.patch(f"{API}/categories/{category_id}", json={"is_sensitive_private": value})
        assert response.status_code == 200, response.text


def _private_activity(env: ApiEnv, ledger: Ledger) -> None:
    account, therapy = ledger.account, ledger.therapy
    first = env.expense(account, therapy, 400_000, "2026-10-05", description="anxiety session")
    second = env.expense(account, therapy, 500_000, "2026-11-03", description="Panic follow-up")
    refund = env.transaction(
        {
            "kind": "refund",
            "account_id": account,
            "original_transaction_id": second["id"],
            "amount_minor": 20_000,
            "transaction_date": "2026-11-04",
        }
    )
    reversed_one = env.expense(account, therapy, 70_000, "2026-11-05", description="anxiety duplicate")
    response = env.client.post(f"{API}/transactions/{reversed_one['id']}/reverse", headers=key())
    assert response.status_code == 201, response.text
    uncategorized = env.sql(
        "SELECT id FROM categories WHERE is_system_category = 1 AND name = 'Uncategorized'"
    )[0]["id"]
    corrected = env.expense(account, uncategorized, 90_000, "2026-11-06", description="anxiety workbook")
    patch_tx(env, corrected["id"], {"category_id": therapy})
    patch_tx(
        env,
        first["id"],
        {"splits": [{"counterparty_name": "Asha Confidant", "owed_amount_minor": 100_000}]},
    )
    income = env.transaction(
        {
            "kind": "income",
            "account_id": account,
            "category_id": ledger.counselling,
            "amount_minor": 800_000,
            "transaction_date": "2026-11-02",
            "description": "Listener fee",
        }
    )
    for item in (first, second, corrected):
        set_merchant(env, item["id"], "Dr Rao Clinic")
    with env.db() as conn:
        split = conn.execute("SELECT id FROM reimbursable_splits").fetchone()["id"]
        settled = [
            LedgerService(conn).settle_split(
                split_id=split,
                bank_account_id=account,
                amount_minor=40_000,
                tx_date=date(2026, 11, day),
                idempotency_key=f"settle-{day}",
            )
            for day in (7, 8)
        ]
    ledger.private_ids += [first["id"], second["id"], refund["id"], reversed_one["id"]]
    ledger.private_ids += [corrected["id"], income["id"], *settled]


def _plans(env: ApiEnv, ledger: Ledger) -> None:
    lines = [
        {"category_id": ledger.food, "limit_minor": 100_000, "alert_threshold_pct": 80},
        {"category_id": ledger.therapy, "limit_minor": 100_000, "alert_threshold_pct": 80},
    ]
    body = {"name": "Plan", "total_limit_minor": 3_000_000, "categories": lines}
    assert env.client.put(f"{API}/budgets/2026-11", json=body).status_code == 200
    for merchant, category, due in (
        ("Mindspace Retreat", ledger.therapy, "2026-11-14"),
        # Added under Food, but every payment to this merchant is private.
        ("Dr Rao Clinic", ledger.food, "2026-11-13"),
        ("Landlord", ledger.food, "2026-11-15"),
    ):
        env.post(
            "/recurring",
            {
                "merchant_name": merchant,
                "category_id": category,
                "expected_amount_minor": 250_000,
                "frequency": "MONTHLY",
                "next_expected_date": due,
            },
        )


def seed(env: ApiEnv) -> Ledger:
    account = env.account("Bank", opening_balance_minor=10_000_000, opening_date="2026-01-01")
    ledger = Ledger(
        account,
        env.category("Therapy"),
        env.category("Counselling", "INCOME"),
        env.category("Food"),
    )
    env.expense(account, ledger.food, 100_000, "2026-10-10", description="Oct groceries")
    food = env.expense(account, ledger.food, 300_000, "2026-11-05", description="Grocery run")
    set_merchant(env, food["id"], "Big Basket")
    _private_activity(env, ledger)
    _plans(env, ledger)
    with env.db() as conn:
        found = conn.execute(
            "SELECT id FROM merchants WHERE canonical_name IN ('Dr Rao Clinic', 'Mindspace Retreat')"
        )
        ledger.private_ids += [row["id"] for row in found]
    ledger.private_ids += [ledger.therapy, ledger.counselling]
    return ledger


def every_payload(conn: sqlite3.Connection, ledger: Ledger) -> list[Any]:
    """Every MCP tool with every useful filter, plus the insight facts."""
    found: list[Any] = [tools.accounts_and_balances(conn), tools.goals(conn), tools.bills(conn, TODAY)]
    found += [tools.monthly_summary(conn, month, TODAY) for month in (None, "2026-10", "2026-11")]
    found += [tools.budgets(conn, month, TODAY) for month in (None, "2026-10")]
    found.append(tools.tax_summary(conn, None, TODAY))
    filters: list[dict[str, Any]] = [
        {},
        {"limit": 2, "offset": 1},
        {"account_id": ledger.account},
        {"category_id": ledger.therapy},
        {"category_id": ledger.counselling},
        {"merchant": "Rao"},
        {"text": "anxiety"},
        {"text": "Reversal"},
        {"text": "Reimbursement"},
    ]
    filters += [{"start_date": first, "end_date": last} for first, last in RANGES]
    found += [tools.list_transactions(conn, **chosen) for chosen in filters]
    for first, last in RANGES:
        found.append(tools.spending_by_category(conn, first, last))
        found += [tools.spending_by_merchant(conn, first, last, limit) for limit in (1, 20)]
    found += [tools.search_merchants(conn, query) for query in ("a", "Rao", "Mindspace")]
    found.append(assistant.build_facts(conn, TODAY))
    return found


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def assert_nothing_private(dumped: str, ledger: Ledger) -> None:
    lowered = dumped.casefold()
    for word in [*PRIVATE_WORDS, *ledger.private_ids]:
        assert word.casefold() not in lowered, word


def chat_transcript(conn: sqlite3.Connection, ledger: Ledger) -> str:
    calls = [
        tool_call("list_transactions", {"limit": 50}),
        tool_call("monthly_summary"),
        tool_call("spending_by_merchant", {"start_date": "2026-11-01", "end_date": "2026-11-30"}),
    ]
    handler, seen = scripted(*calls, text("Here is the answer."))
    run(provider_for(handler), conn, "What did I spend this month?")
    return dump(seen)


def test_nothing_private_reaches_any_tool_the_insight_or_the_chat(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    before = dump(every_payload(ro, ledger))
    assert all(word in before for word in ("Therapy", "Dr Rao Clinic", "Mindspace", "anxiety"))

    set_private(env, ledger, True)

    assert_nothing_private(dump(every_payload(ro, ledger)), ledger)
    assert_nothing_private(chat_transcript(ro, ledger), ledger)


def test_no_private_category_and_toggling_off_leave_payloads_identical(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    before = dump(every_payload(ro, ledger))
    chat_before = chat_transcript(ro, ledger)
    assert "private_note" not in before

    set_private(env, ledger, True)
    set_private(env, ledger, False)

    assert dump(every_payload(ro, ledger)) == before
    assert chat_transcript(ro, ledger) == chat_before


def test_totals_are_unchanged_and_private_spend_is_one_combined_row(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    month = ("2026-11-01", "2026-11-30")
    plain = tools.spending_by_category(ro, *month)
    plain_summary = tools.monthly_summary(ro, None, TODAY)
    plain_budget = tools.budgets(ro, None, TODAY)["budget"]

    set_private(env, ledger, True)
    hidden = tools.spending_by_category(ro, *month)
    summary = tools.monthly_summary(ro, None, TODAY)
    merchants = tools.spending_by_merchant(ro, *month)
    budget = tools.budgets(ro, None, TODAY)["budget"]

    therapy = next(c for c in plain["categories"] if c["category_id"] == ledger.therapy)
    private = next(c for c in hidden["categories"] if c["name"] == "Private")
    assert private["category_id"] is None
    assert private["spent_minor"] == therapy["spent_minor"]
    assert private["share_bp"] == therapy["share_bp"]
    assert hidden["total_expense_minor"] == plain["total_expense_minor"]
    assert sum(c["spent_minor"] for c in hidden["categories"]) == plain["total_expense_minor"]
    for name in ("income_minor", "expense_minor", "net_minor", "safe_to_spend", "net_worth_minor"):
        assert summary[name] == plain_summary[name], name
    assert merchants["total_expense_minor"] == plain["total_expense_minor"]
    assert sum(item["spent_minor"] for item in merchants["items"]) == plain["total_expense_minor"]
    combined = next(item for item in merchants["items"] if item["merchant"] == "Private")
    assert combined == {"merchant_id": None, "merchant": "Private", "spent_minor": therapy["spent_minor"]}
    assert budget["spent_minor"] == plain_budget["spent_minor"]
    assert [c["category_id"] for c in budget["categories"]] == [ledger.food]


def test_every_listing_result_carries_the_note_even_when_it_hid_nothing(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    set_private(env, ledger, True)
    empty = ("2025-01-01", "2025-01-31")
    results = [
        tools.monthly_summary(ro, "2025-01", TODAY),
        tools.list_transactions(ro, text="no such text"),
        tools.spending_by_category(ro, *empty),
        tools.spending_by_merchant(ro, *empty),
        tools.bills(ro, TODAY),
        tools.budgets(ro, "2025-01", TODAY),
        tools.search_merchants(ro, "zzz"),
    ]
    assert [r["private_note"] for r in results] == [ai_privacy.PRIVATE_NOTE] * len(results)


def test_listing_total_leaves_private_transactions_out(env: ApiEnv, ro: sqlite3.Connection) -> None:
    ledger = seed(env)
    everything = tools.list_transactions(ro, limit=200)["total"]
    set_private(env, ledger, True)

    listed = tools.list_transactions(ro, limit=200)

    with env.db() as conn:
        marks = [r[0] for r in conn.execute(ai_privacy.PRIVATE_TX_IDS_SQL)]
    assert listed["total"] == len(listed["items"]) == everything - len(set(marks))
    assert set(marks) >= set(ledger.private_ids) - {ledger.therapy, ledger.counselling} - {
        row["id"] for row in env.sql("SELECT id FROM merchants")
    }


def test_no_account_is_a_category_ledger_account(env: ApiEnv, ro: sqlite3.Connection) -> None:
    seed(env)
    ledger_ids = {r["ledger_account_id"] for r in env.sql("SELECT ledger_account_id FROM categories")}
    listed = {a["id"] for a in tools.accounts_and_balances(ro)["items"]}
    assert listed and not listed & ledger_ids


def test_the_owner_screens_still_show_everything(env: ApiEnv) -> None:
    ledger = seed(env)
    paths = ("/insights/summary", "/dashboard/summary", "/transactions", "/budgets/2026-11")

    def read() -> list[Any]:
        return [env.client.get(f"{API}{path}").json()["data"] for path in paths]

    before = read()
    set_private(env, ledger, True)
    after = read()

    assert after == before
    assert "Therapy" in dump(after) and "anxiety session" in dump(after)


def test_a_merchant_with_a_private_default_category_is_hidden_from_search(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    with env.db() as conn:
        merchant = insert_merchant(conn, "Quiet Corner")
        conn.execute("UPDATE merchants SET default_category_id = ? WHERE id = ?", (ledger.therapy, merchant))
    assert tools.search_merchants(ro, "Quiet")["items"]
    set_private(env, ledger, True)
    assert tools.search_merchants(ro, "Quiet")["items"] == []
    assert tools.search_merchants(ro, "Big")["items"][0]["name"] == "Big Basket"


def test_no_zero_row_is_added_for_a_private_category(env: ApiEnv, ro: sqlite3.Connection) -> None:
    ledger = seed(env)
    payload = {"start_date": "2026-09-01", "end_date": "2026-09-30", "categories": []}
    question = "How much on Therapy?"
    assert with_zero_rows("spending_by_category", payload, question, ro, TODAY)["categories"]
    set_private(env, ledger, True)
    assert with_zero_rows("spending_by_category", payload, question, ro, TODAY) == payload


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (
            "How much did I spend on therapy?",
            "Therapy is marked private, so I can't see it. You can look it up yourself in Transactions.",
        ),
        (
            "What did I pay Dr Rao Clinic?",
            "Dr Rao Clinic is in a category you marked private, so I can't see it. "
            "You can look it up yourself in Transactions.",
        ),
    ],
)
def test_naming_something_private_answers_without_asking_the_model(
    env: ApiEnv, ro: sqlite3.Connection, question: str, answer: str
) -> None:
    ledger = seed(env)
    set_private(env, ledger, True)
    handler, seen = scripted()

    result = run(provider_for(handler), ro, question)

    assert result == tool_agent.ToolAnswer(answer, ())
    assert seen == []


def test_the_chat_endpoint_audits_the_early_answer_as_completed(env: ApiEnv) -> None:
    ledger = seed(env)
    set_private(env, ledger, True)
    handler, seen = scripted()
    env.app.dependency_overrides[ai_routes.get_ollama_provider] = lambda: provider_for(handler)

    response = env.client.post(f"{API}/ai/chat", json={"question": "Therapy total?"}, headers=key())

    assert response.status_code == 200, response.text
    assert response.json()["data"]["answer"].startswith("Therapy is marked private")
    assert response.json()["data"]["tools_used"] == []
    assert seen == []
    assert [r["status"] for r in env.sql("SELECT status FROM ai_requests")] == ["COMPLETED"]


def test_a_name_shared_with_a_private_category_is_private(env: ApiEnv, ro: sqlite3.Connection) -> None:
    ledger = seed(env)
    env.category("therapy", "INCOME")
    set_private(env, ledger, True)
    handler, seen = scripted()
    answer = run(provider_for(handler), ro, "Show THERAPY").answer
    assert "is marked private" in answer and seen == []


def test_merged_private_row_takes_its_place_by_amount() -> None:
    rows = [
        {"category_id": "a", "name": "A", "spent_minor": 50, "share_bp": 5000},
        {"category_id": "p", "name": "P", "spent_minor": 30, "share_bp": 3000},
        {"category_id": "q", "name": "Q", "spent_minor": 30, "share_bp": 3000},
    ]
    merged = ai_privacy.merge_private_categories(rows, {"p", "q"}, 110)
    assert [(r["name"], r["spent_minor"], r["share_bp"]) for r in merged] == [
        ("Private", 60, 5454),
        ("A", 50, 5000),
    ]
    assert rows[1]["name"] == "P"


@pytest.mark.parametrize("hidden", [True, False])
def test_earlier_turns_that_name_something_private_are_not_sent(
    env: ApiEnv, ro: sqlite3.Connection, hidden: bool
) -> None:
    set_private(env, seed(env), hidden)
    history = [
        {"role": "user", "content": "Where did my money go?"},
        {"role": "assistant", "content": "Mostly Therapy, then food."},
        {"role": "user", "content": "Show my food"},
        {"role": "assistant", "content": "One grocery run."},
    ]

    steps = tool_agent.tool_dialogue(ro, TODAY, "And the month before?", tool_agent.tool_specs(), history)
    sent = dump(next(steps).messages)

    assert ("Therapy" in sent) is not hidden
    assert ("Where did my money go?" in sent) is not hidden
    assert "Show my food" in sent


def test_repayments_of_an_open_split_stay_visible(env: ApiEnv, ro: sqlite3.Connection) -> None:
    ledger = seed(env)
    lunch = env.expense(ledger.account, ledger.food, 90_000, "2026-11-09", description="Team lunch")
    patch_tx(env, lunch["id"], {"splits": [{"counterparty_name": "Ravi", "owed_amount_minor": 30_000}]})
    with env.db() as conn:
        split = conn.execute("SELECT id FROM reimbursable_splits WHERE counterparty_name = 'Ravi'").fetchone()
        LedgerService(conn).settle_split(
            split_id=split["id"],
            bank_account_id=ledger.account,
            amount_minor=30_000,
            tx_date=date(2026, 11, 10),
            idempotency_key="settle-ravi",
        )
    set_private(env, ledger, True)
    assert "Reimbursement from Ravi" in dump(tools.list_transactions(ro, limit=200))


def test_a_shop_used_openly_is_shown_even_if_its_default_category_is_private(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    ledger = seed(env)
    with env.db() as conn:
        conn.execute(
            "UPDATE merchants SET default_category_id = ? WHERE canonical_name = 'Big Basket'",
            (ledger.therapy,),
        )
    set_private(env, ledger, True)
    assert tools.search_merchants(ro, "Big")["items"]
    assert tool_agent._private_answer("How much did I pay Big Basket?", tool_agent._names(ro)) is None


@pytest.mark.parametrize(
    ("question", "blocked"),
    [
        ("How much did I spend on Personal?", True),
        ("How much on personal last month?", True),
        ("Show my Personal transactions", True),
        ("How much went to Personal?", True),
        ("How much on Personal for March?", True),
        ("Personal ka kharcha kitna?", True),
        ("What is left on my personal loan?", False),
        ("Did I pay for personal training?", False),
    ],
)
def test_a_private_category_with_an_everyday_name(
    env: ApiEnv, ro: sqlite3.Connection, question: str, blocked: bool
) -> None:
    env.client.patch(
        f"{API}/categories/{env.category('Personal')}", json={"is_sensitive_private": True}
    ).raise_for_status()
    assert (tool_agent._private_answer(question, tool_agent._names(ro)) is not None) is blocked


@pytest.mark.parametrize("hidden", [False, True])
def test_a_silent_model_after_empty_listings_says_what_was_searched(
    env: ApiEnv, ro: sqlite3.Connection, hidden: bool
) -> None:
    set_private(env, seed(env), hidden)
    january = {"start_date": "2020-01-01", "end_date": "2020-01-25"}
    handler, _ = scripted(
        tool_call("list_transactions", january), tool_call("accounts_and_balances", {}), text("")
    )
    answer = run(provider_for(handler), ro, "List my transactions on 25 January 2020").answer
    expected = "I found no transactions from 1 January 2020 to 25 January 2020."
    assert answer == (f"{expected} {tool_agent.PRIVATE_LEFT_OUT}" if hidden else expected)


def test_an_empty_search_names_its_words_and_single_day(env: ApiEnv, ro: sqlite3.Connection) -> None:
    seed(env)
    day = {"start_date": "2020-01-25", "end_date": "2020-01-25", "text": "umbrella"}
    handler, _ = scripted(tool_call("list_transactions", day), text(""))
    answer = run(provider_for(handler), ro, "Did I buy an umbrella on 25 January 2020?").answer
    assert answer == 'I found no transactions matching "umbrella" on 25 January 2020.'


DECEMBER = ("2026-12-01", "2026-12-31")
THE_20TH = ("2026-12-20", "2026-12-20")


@pytest.mark.parametrize(
    ("words", "dates", "repeats"),
    [
        ("December 2026", DECEMBER, True),
        ("2026-12", DECEMBER, True),
        ("20 Dec", THE_20TH, True),
        ("Dec 20th, 2026", THE_20TH, True),
        ("2026-12-20", THE_20TH, True),
        ("20 Dec", DECEMBER, False),
        ("November 2026", DECEMBER, False),
        ("December 2025", DECEMBER, False),
        ("December", DECEMBER, False),
        ("December 2026", ("2026-11-01", "2026-12-31"), False),
        ("Decathlon", DECEMBER, False),
        ("2026", DECEMBER, False),
        ("2026-99", DECEMBER, False),
        (5, DECEMBER, False),
    ],
)
def test_only_a_text_that_repeats_the_date_filter_counts_as_a_date(
    words: Any, dates: tuple[str, str], repeats: bool
) -> None:
    arguments = {"text": words, "start_date": dates[0], "end_date": dates[1]}
    assert tool_agent._repeats_the_dates(arguments) is repeats


def test_a_month_used_as_search_text_does_not_hide_its_transactions(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    seed(env)
    newest = tool_agent.run_tool("list_transactions", {}, ro, date(2026, 12, 27))["items"][0]
    day = date.fromisoformat(newest["date"])
    dates = {"start_date": day.isoformat(), "end_date": day.isoformat()}
    text = {"text": f"{day.day} {day:%B %Y}"}
    everything = tool_agent.run_tool("list_transactions", dates, ro, day)
    assert everything["total"] > 0
    assert (
        tool_agent.run_tool("list_transactions", {**dates, **text}, ro, day)["total"] == everything["total"]
    )


@pytest.mark.parametrize("key", ["category_id", "account_id"])
def test_a_made_up_filter_is_not_reported_as_nothing_found(
    env: ApiEnv, ro: sqlite3.Connection, key: str
) -> None:
    seed(env)
    handler, _ = scripted(tool_call("list_transactions", {key: "food"}), text(""))
    with pytest.raises(tool_agent.OllamaError):
        run(provider_for(handler), ro, "List my food transactions")


def test_a_silent_model_after_a_listing_with_rows_is_still_an_error(
    env: ApiEnv, ro: sqlite3.Connection
) -> None:
    seed(env)
    handler, _ = scripted(tool_call("list_transactions", {}), text(""))
    with pytest.raises(tool_agent.OllamaError):
        run(provider_for(handler), ro, "List my transactions")


def test_a_longer_open_name_is_not_mistaken_for_a_private_one(env: ApiEnv, ro: sqlite3.Connection) -> None:
    env.category("House rent")
    env.client.patch(
        f"{API}/categories/{env.category('Rent')}", json={"is_sensitive_private": True}
    ).raise_for_status()
    names = tool_agent._names(ro)
    assert tool_agent._private_answer("Show house rent spending", names) is None
    assert tool_agent._private_answer("Show rent spending", names) is not None
