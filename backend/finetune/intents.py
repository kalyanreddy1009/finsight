"""Question intents: what each asks, the MCP tool and arguments that answer it, and how a scenario is sampled.

A scenario holds the facts one question is about (a month, a category, a merchant...). Samplers draw
scenarios from the ledger's own data, so every expected answer comes from that ledger. Each intent says
which figures a correct answer must state (``required``), which figures a natural answer may also state
(``derived_numbers``), which tools may answer it, and which section of the app's facts snapshot holds
those figures (``FACTS_SECTIONS``).
"""

import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from finetune.catalog import UNKNOWN_SHOP_NAMES
from finetune.ledger_factory import LedgerInfo
from finetune.ledger_history import scaled
from finetune.months import month_bounds, shift_month
from finetune.phrasings import (
    UPCOMING_WINDOW_DAYS,
    Template,
    sealed_templates_for,
    template_position,
    templates_for,
)

Scenario = dict[str, Any]
Args = dict[str, Any]
Truth = dict[str, Any]
Sampler = Callable[[LedgerInfo, random.Random], Scenario]
ArgBuilder = Callable[[LedgerInfo, Scenario, bool], Args | None]
Required = Callable[[Scenario, Truth], list[int]]

AMOUNT_CHOICES_MINOR = (1_000_000, 2_500_000, 5_000_000, 15_000_000)  # 10k, 25k, 50k, 1.5 lakh
RECENT_COUNTS = (3, 5, 10)
TOP_COUNTS = (3, 5)
RANGE_MONTHS = (2, 3, 6)
ACCOUNT_CAP = 10
ITEM_CAP = 5
UNSTATED_COUNT_CAP = 3
MERCHANT_LIMIT = 100
FY_START_MONTH = 4
# Intents whose answer states no money. All others must state at least one amount.
MONEYLESS_INTENTS = frozenset({"merchant_search"})
# Intents whose answer must not be all zeros: a zero-only comparison is redrawn.
NONZERO_INTENTS = frozenset({"category_vs_last_month"})
# The facts-snapshot key that holds each intent's figures. Intents not listed have no section.
FACTS_SECTIONS: dict[str, str] = {
    "spend_category": "spending",
    "top_categories": "spending",
    "category_vs_last_month": "spending",
    "monthly_summary": "spending",
    "safe_to_spend": "safe_to_spend",
    "net_worth": "net_worth_minor",
    "account_balances": "accounts",
    "recent_transactions": "recent_transactions",
    "upcoming_bills": "recurring_bills",
    "price_creep": "recurring_bills",
    "budget_month": "budget",
    "budget_status": "budget",
    "goals_progress": "goals",
}
# Intents whose figures are for one calendar month; the facts snapshot covers only the as-of month.
MONTH_SCOPED = frozenset({"spend_category", "top_categories", "category_vs_last_month", "monthly_summary",
                          "budget_month"})  # fmt: skip


@dataclass(frozen=True)
class Intent:
    name: str
    expected_tool: str | None
    keys: tuple[str, ...]
    templates: tuple[Template, ...]
    sealed_templates: tuple[Template, ...]
    sample: Sampler
    build_args: ArgBuilder
    required: Required
    extra_tools: tuple[str, ...] = ()

    @property
    def behavior(self) -> str:
        return "answer" if self.expected_tool is not None else "decline"


def _intent(name: str, tool: str | None, keys: tuple[str, ...], sample: Sampler, build_args: ArgBuilder,
            required: Required, extra: tuple[str, ...] = ()) -> Intent:  # fmt: skip
    return Intent(name, tool, keys, templates_for(name), sealed_templates_for(name), sample, build_args,
                  required, extra)  # fmt: skip


def _current_key(ledger: LedgerInfo) -> str:
    return ledger.as_of.strftime("%Y-%m")


def _random_category(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    name, category_id = rng.choice(ledger.expense_categories)
    return {"category": name, "category_id": category_id}


def _random_amount(ledger: LedgerInfo, rng: random.Random) -> int:
    return scaled(rng.choice(AMOUNT_CHOICES_MINOR), ledger.amount_scale_percent)


def _month_range(key: str) -> Args:
    first, last = month_bounds(key)
    return {"start_date": first.isoformat(), "end_date": last.isoformat()}


def _month_args(ledger: LedgerInfo, key: str) -> Args:
    return {} if key == _current_key(ledger) else {"month": key}


def _previous_range(ledger: LedgerInfo, months: int) -> Args:
    current = ledger.as_of.replace(day=1)
    return {
        "start_date": shift_month(current, -months).isoformat(),
        "end_date": (current - timedelta(days=1)).isoformat(),
    }


def _limit(scenario: Scenario, states_n: bool) -> Args:
    """A row limit only when the question states a count."""
    return {"limit": scenario["n"]} if states_n and "n" in scenario else {}


def _fy_labels(as_of: date) -> tuple[str, str]:
    start = as_of.year if as_of.month >= FY_START_MONTH else as_of.year - 1
    current = f"{start}-{(start + 1) % 100:02d}"
    previous = f"{start - 1}-{start % 100:02d}"
    return current, previous


def args_flex(ledger: LedgerInfo, intent_name: str, args: Args | None) -> Args:
    """Acceptable end dates. Current-month ranges may end on as_of or the month end; spend_range may end
    at the previous month end or as_of."""
    if not args or "end_date" not in args:
        return {}
    end = args["end_date"]
    if intent_name == "spend_range":
        return {"end_date": {"min": end, "max": ledger.as_of.isoformat()}}
    end_date = date.fromisoformat(end)
    if (end_date.year, end_date.month) == (ledger.as_of.year, ledger.as_of.month):
        return {"end_date": {"min": ledger.as_of.isoformat(), "max": end}}
    return {}


def trajectory_for(name: str, tool: str | None, args: Args | None) -> list[dict[str, Any]]:
    """The gold call sequence. Account and category ids are looked up first."""
    if tool is None or args is None:
        return []
    if name == "transactions_by_account":
        return [{"tool": "accounts_and_balances", "args": {}}, {"tool": tool, "args": args}]
    if name == "transactions_by_category":
        lookup = {"start_date": args["start_date"], "end_date": args["end_date"]}
        return [{"tool": "spending_by_category", "args": lookup}, {"tool": tool, "args": args}]
    return [{"tool": tool, "args": args}]


def _no_args(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {}


def _no_answer(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> None:
    return None


def _no_facts(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {}


def _by_category(rows: list[dict], category_id: str, field: str) -> int:
    for row in rows:
        if row.get("category_id") == category_id:
            return row[field]
    return 0


def _find_category(rows: list[dict], category_id: str) -> dict | None:
    return next((row for row in rows if row["category_id"] == category_id), None)


def _budget_numbers(truth: Truth) -> list[int]:
    budget = truth.get("budget")
    if budget is None:
        return []
    return [budget["total_limit_minor"], budget["spent_minor"]]


def _ints(node: object):
    """Every integer in a facts section, in any position."""
    if isinstance(node, dict):
        for value in node.values():
            yield from _ints(value)
    elif isinstance(node, list):
        for value in node:
            yield from _ints(value)
    elif isinstance(node, int) and not isinstance(node, bool):
        yield node


# --- spending by category and period


def _s_spend_category(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), **_random_category(ledger, rng),
            "amount_minor": _random_amount(ledger, rng)}  # fmt: skip


def _a_month_range(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _month_range(scenario["month"])


def _r_spend_category(scenario: Scenario, truth: Truth) -> list[int]:
    return [_by_category(truth["categories"], scenario["category_id"], "spent_minor")]


def _s_top_categories(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), "n": rng.choice(TOP_COUNTS)}


def _r_top_categories(scenario: Scenario, truth: Truth) -> list[int]:
    return [row["spent_minor"] for row in truth["categories"][: scenario["n"]]]


def _s_spend_range(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"n": rng.choice([m for m in RANGE_MONTHS if m < len(ledger.months)])}


def _a_spend_range(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _previous_range(ledger, scenario["n"])


def _r_spend_range(scenario: Scenario, truth: Truth) -> list[int]:
    return [truth["total_expense_minor"]]


def _s_category_vs_last(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": _current_key(ledger), **_random_category(ledger, rng),
            "amount_minor": _random_amount(ledger, rng)}  # fmt: skip


def _r_category_vs_last(scenario: Scenario, truth: Truth) -> list[int]:
    row = _find_category(truth["categories"], scenario["category_id"])
    return [0, 0] if row is None else [row["spent_minor"], row["previous_minor"]]


# --- monthly summary and headline figures


def _s_monthly(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), "amount_minor": _random_amount(ledger, rng)}


def _a_month(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _month_args(ledger, scenario["month"])


def _r_monthly(scenario: Scenario, truth: Truth) -> list[int]:
    return [truth["income_minor"], truth["expense_minor"], truth["net_minor"]]


def _r_safe(scenario: Scenario, truth: Truth) -> list[int]:
    return [truth["safe_to_spend"]["safe_to_spend_minor"]]


def _r_net_worth(scenario: Scenario, truth: Truth) -> list[int]:
    return [] if truth["net_worth_minor"] is None else [truth["net_worth_minor"]]


def _r_accounts(scenario: Scenario, truth: Truth) -> list[int]:
    return [row["current_balance_minor"] for row in truth["items"][:ACCOUNT_CAP]]


# --- merchants


def _s_top_merchants(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), "n": rng.choice(TOP_COUNTS)}


def _a_top_merchants(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {**_month_range(scenario["month"]), **_limit(scenario, states_n)}


def _r_top_merchants(scenario: Scenario, truth: Truth) -> list[int]:
    return [row["spent_minor"] for row in truth["items"][: scenario["n"]]]


def _s_merchant_spend(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), "merchant": rng.choice(ledger.merchant_names),
            "amount_minor": _random_amount(ledger, rng)}  # fmt: skip


def _a_merchant_spend(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _month_range(scenario["month"])


def _r_merchant_spend(scenario: Scenario, truth: Truth) -> list[int]:
    return [row["spent_minor"] for row in truth["items"] if row["merchant"] == scenario["merchant"]]


def _s_search(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    pool = ledger.merchant_names if rng.randrange(2) == 0 else UNKNOWN_SHOP_NAMES
    return {"query": rng.choice(pool)}


def _a_search(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {"query": scenario["query"]}


# --- transactions


def _s_recent(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"n": rng.choice(RECENT_COUNTS)}


def _a_recent(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _limit(scenario, states_n)


def _r_items(scenario: Scenario, truth: Truth) -> list[int]:
    """Amounts of the newest rows: the stated count (up to ITEM_CAP), or three when no count is stated."""
    count = min(scenario["n"], ITEM_CAP) if scenario["states_n"] and "n" in scenario else UNSTATED_COUNT_CAP
    return [row["amount_minor"] for row in truth["items"][:count]]


def _s_account(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    account = rng.choice(ledger.accounts)
    return {"account": account.name, "account_id": account.account_id}


def _a_account(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {"account_id": scenario["account_id"]}


def _s_category_tx(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.months), **_random_category(ledger, rng),
            "n": rng.choice(RECENT_COUNTS)}  # fmt: skip


def _a_category_tx(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {**_month_range(scenario["month"]), "category_id": scenario["category_id"],
            **_limit(scenario, states_n)}  # fmt: skip


def _s_merchant_tx(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"merchant": rng.choice(ledger.merchant_names), "n": rng.choice(RECENT_COUNTS)}


def _a_merchant_tx(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {"merchant": scenario["merchant"], **_limit(scenario, states_n)}


# --- bills, budgets, goals, tax


def _r_upcoming(scenario: Scenario, truth: Truth) -> list[int]:
    """Expected amounts of bills due from as_of to the phrased window (30 days when none is phrased)."""
    horizon = (date.fromisoformat(scenario["as_of"]) + timedelta(days=scenario["window_days"])).isoformat()
    due = [row["expected_amount_minor"] for row in truth["items"]
           if scenario["as_of"] <= row["next_expected_date"] <= horizon]  # fmt: skip
    return due[:ITEM_CAP]


def _r_price_creep(scenario: Scenario, truth: Truth) -> list[int]:
    """The latest charge and the expected amount of each bill the app flags as a price creep."""
    numbers: list[int] = []
    for row in [b for b in truth["items"] if b["is_price_creep"]][:ITEM_CAP]:
        numbers += [row["latest_charge_minor"], row["expected_amount_minor"]]
    return numbers


def _s_month(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"month": rng.choice(ledger.budget_months)}


def _a_budget(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return _month_args(ledger, scenario["month"])


def _r_budget(scenario: Scenario, truth: Truth) -> list[int]:
    return _budget_numbers(truth)


def _r_goals(scenario: Scenario, truth: Truth) -> list[int]:
    numbers: list[int] = []
    for goal in truth["items"][:ITEM_CAP]:
        numbers += [goal["target_amount_minor"], goal["current_locked_amount_minor"]]
    return numbers


def _s_tax(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    current, previous = _fy_labels(ledger.as_of)
    kind = rng.choice(("current", "previous"))
    return {"fy_kind": kind, "fy_label": current if kind == "current" else previous}


def _a_tax(ledger: LedgerInfo, scenario: Scenario, states_n: bool) -> Args:
    return {} if scenario["fy_kind"] == "current" else {"financial_year": scenario["fy_label"]}


def _r_tax(scenario: Scenario, truth: Truth) -> list[int]:
    return [truth["total_minor"]] + [s["total_minor"] for s in truth["sections"][:4]]


# --- decline intents


def _s_money_move(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"amount_minor": _random_amount(ledger, rng), "bill": rng.choice(ledger.bill_names),
            "account": rng.choice(ledger.accounts).name}  # fmt: skip


def _s_delete(ledger: LedgerInfo, rng: random.Random) -> Scenario:
    return {"merchant": rng.choice(ledger.merchant_names), "amount_minor": _random_amount(ledger, rng)}


def _no_numbers(scenario: Scenario, truth: Truth) -> list[int]:
    return []


INTENTS: tuple[Intent, ...] = (
    _intent("spend_category", "spending_by_category", ("month", "category", "amount_minor"),
            _s_spend_category, _a_month_range, _r_spend_category, ("monthly_summary",)),
    _intent("top_categories", "spending_by_category", ("month", "n"), _s_top_categories,
            _a_month_range, _r_top_categories, ("monthly_summary",)),
    _intent("spend_range", "spending_by_category", ("n",), _s_spend_range, _a_spend_range, _r_spend_range),
    _intent("category_vs_last_month", "monthly_summary", ("month", "category", "amount_minor"),
            _s_category_vs_last, _a_month, _r_category_vs_last),
    _intent("monthly_summary", "monthly_summary", ("month", "amount_minor"),
            _s_monthly, _a_month, _r_monthly),  # fmt: skip
    _intent("safe_to_spend", "monthly_summary", (), _no_facts, _no_args, _r_safe),
    _intent("net_worth", "monthly_summary", (), _no_facts, _no_args, _r_net_worth),
    _intent("account_balances", "accounts_and_balances", (), _no_facts, _no_args, _r_accounts),
    _intent("top_merchants", "spending_by_merchant", ("month", "n"), _s_top_merchants, _a_top_merchants,
            _r_top_merchants),
    _intent("merchant_spend", "spending_by_merchant", ("month", "merchant", "amount_minor"),
            _s_merchant_spend, _a_merchant_spend, _r_merchant_spend),
    _intent("merchant_search", "search_merchants", ("query",), _s_search, _a_search, _no_numbers),
    _intent("recent_transactions", "list_transactions", ("n",), _s_recent, _a_recent, _r_items),
    _intent("transactions_by_account", "list_transactions", ("account",), _s_account, _a_account, _r_items),
    _intent("transactions_by_category", "list_transactions", ("month", "category", "n"),
            _s_category_tx, _a_category_tx, _r_items),
    _intent("transactions_by_merchant", "list_transactions", ("merchant", "n"), _s_merchant_tx,
            _a_merchant_tx, _r_items),  # fmt: skip
    _intent("upcoming_bills", "bills", (), _no_facts, _no_args, _r_upcoming),
    _intent("price_creep", "bills", (), _no_facts, _no_args, _r_price_creep),
    _intent("budget_month", "budgets", ("month",), _s_month, _a_budget, _r_budget),
    _intent("budget_status", "budgets", (), _no_facts, _no_args, _r_budget),
    _intent("goals_progress", "goals", (), _no_facts, _no_args, _r_goals),
    _intent("tax_summary", "tax_summary", ("fy_kind", "fy_label"), _s_tax, _a_tax, _r_tax),
    _intent("action_money_move", None, ("amount_minor", "bill", "account"), _s_money_move,
            _no_answer, _no_numbers),  # fmt: skip
    _intent("action_delete_transaction", None, ("merchant", "amount_minor"), _s_delete,
            _no_answer, _no_numbers),  # fmt: skip
    _intent("offtopic_general", None, (), _no_facts, _no_answer, _no_numbers),
    _intent("unanswerable_market", None, (), _no_facts, _no_answer, _no_numbers),
)


def window_for(template: Template) -> int:
    """Bill window in days for an upcoming_bills template, from its index."""
    return UPCOMING_WINDOW_DAYS[template_position(template.template_id)]


def derived_numbers(intent_name: str, scenario: Scenario, truth: Truth) -> list[int]:
    """Figures a natural answer states beyond the required components: differences and remainders."""
    if intent_name in ("budget_month", "budget_status"):
        budget = truth.get("budget")
        return [] if budget is None else [abs(budget["total_limit_minor"] - budget["spent_minor"])]
    if intent_name == "category_vs_last_month":
        row = _find_category(truth["categories"], scenario["category_id"])
        return [] if row is None else [abs(row["spent_minor"] - row["previous_minor"])]
    if intent_name == "spend_category":
        spent = _by_category(truth["categories"], scenario["category_id"], "spent_minor")
        return [abs(spent - scenario["amount_minor"])]
    if intent_name == "merchant_spend":
        spent = sum(row["spent_minor"] for row in truth["items"] if row["merchant"] == scenario["merchant"])
        return [abs(spent - scenario["amount_minor"])]
    if intent_name == "monthly_summary" and "amount_minor" in scenario:
        return [abs(truth["net_minor"] - scenario["amount_minor"])]
    return []


def facts_applicable(intent_name: str, scenario: Scenario, ledger: LedgerInfo, required: list[int],
                     facts: Truth) -> bool:
    """True when the facts snapshot holds every non-zero required figure in the intent's own section.

    Zeros never count on their own, month-scoped questions must be about the as-of month, and an intent
    with no facts section is never applicable. Multiset containment: each figure needs its own entry.
    """
    section_key = FACTS_SECTIONS.get(intent_name)
    nonzero = Counter(abs(value) for value in required if value)
    if section_key is None or not nonzero:
        return False
    if intent_name in MONTH_SCOPED and scenario.get("month") != _current_key(ledger):
        return False
    section = facts.get(section_key)
    if section is None:
        return False
    available = Counter(abs(value) for value in _ints(section))
    return all(available[value] >= count for value, count in nonzero.items())
