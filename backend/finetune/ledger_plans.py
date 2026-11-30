"""Plans written through the plan services: recurring bills with their monthly charges, budgets and goals."""

from dataclasses import dataclass
from datetime import date, timedelta

from app.finance import plan_queries as plan
from finetune.catalog import BILLS, EXPENSE_CATEGORIES, GOAL_NAMES, Profile, render_descriptor
from finetune.ledger_history import Book, primary_role, scaled, schedule_expense
from finetune.months import month_bounds, month_key

DUE_DAYS = (2, 25)
BUDGET_MONTHS = 3
BUDGET_SKIP_PERCENT = 25
BUDGET_CATEGORIES = 3
BUDGET_OVER_PERCENT = 70
BUDGET_UNDER_PERCENT = 140
BUDGET_MIN_LIMIT_MINOR = 100_000
ALERT_THRESHOLD_PCT = 80
GOAL_COUNT = (1, 3)
PERCENT = 100


@dataclass(frozen=True)
class Rule:
    """A recurring bill as set up: its merchant, where it is paid from, and its monthly charge."""

    rule_id: str
    merchant_id: str
    name: str
    category: str
    role: str
    amount_minor: int
    creep_pct: int
    day: int
    descriptors: tuple[str, ...]


def create_rules(book: Book, profile: Profile) -> list[Rule]:
    """Create the household's recurring bills through the plan service, with a due date soon after as_of."""
    rules = []
    knobs = book.knobs
    for bill in BILLS:
        if not knobs.all_bills and bill.name not in profile.bills:
            continue
        role = "card" if bill.pay_by_card and "card" in book.roles else primary_role(book)
        due = book.as_of + timedelta(days=book.rng.randint(*DUE_DAYS))
        amount = scaled(bill.rupees * 100, knobs.scale_percent)
        creep_pct = bill.creep_pct + knobs.creep_bonus_points if bill.creep_pct else 0
        rule_id = plan.create_recurring(
            book.conn,
            bill.name,
            {
                "category_id": book.categories[bill.category],
                "account_id": book.roles[role],
                "expected_amount_minor": amount,
                "frequency": "MONTHLY",
                "next_expected_date": due,
                "is_mandatory": 1,
            },
        )
        merchant_id = book.conn.execute(
            "SELECT merchant_id FROM recurring_rules WHERE id = ?", (rule_id,)
        ).fetchone()[0]
        rules.append(
            Rule(rule_id, merchant_id, bill.name, bill.category, role, amount,
                 creep_pct, due.day, bill.descriptors)  # fmt: skip
        )
    return rules


def _charge(rule: Rule, key: str, creep_months: tuple[str, ...]) -> int:
    if rule.creep_pct and key in creep_months:
        return rule.amount_minor * (PERCENT + rule.creep_pct) // PERCENT
    return rule.amount_minor


def post_recurring_month(book: Book, rules: list[Rule], first: date, creep_months: tuple[str, ...]) -> None:
    """Schedule each bill's charge for the month, if its day has come by as_of."""
    key = month_key(first)
    last = month_bounds(key)[1]
    for rule in rules:
        tx_date = first.replace(day=min(rule.day, last.day))
        if tx_date > book.as_of:
            continue
        schedule_expense(
            book,
            role=rule.role,
            tx_date=tx_date,
            raw=render_descriptor(book.rng.choice(rule.descriptors), book.rng),
            amount_minor=_charge(rule, key, creep_months),
            category=rule.category,
            key=f"bill:{rule.rule_id}:{key}",
            merchant_id=rule.merchant_id,
        )


def _budget_rows(book: Book, key: str) -> list[dict]:
    names = sorted(
        (name for name, _ in EXPENSE_CATEGORIES),
        key=lambda name: (-book.spend.get((key, name), 0), name),
    )
    over = book.rng.randrange(2) == 0
    percent = BUDGET_OVER_PERCENT if over else BUDGET_UNDER_PERCENT
    return [
        {
            "category_id": book.categories[name],
            "limit_minor": max(BUDGET_MIN_LIMIT_MINOR, book.spend.get((key, name), 0) * percent // PERCENT),
            "alert_threshold_pct": ALERT_THRESHOLD_PCT,
        }
        for name in names[:BUDGET_CATEGORIES]
    ]


def create_budgets(book: Book, months: tuple[str, ...]) -> tuple[str, ...]:
    """Budgets for the latest months, some over and some under spend. The current month always has one."""
    current = months[-1]
    made = []
    for key in months[-BUDGET_MONTHS:]:
        skipped = book.rng.randrange(100) < BUDGET_SKIP_PERCENT
        if skipped and key != current:
            continue
        rows = _budget_rows(book, key)
        plan.replace_budget(book.conn, key, f"{key} budget", sum(r["limit_minor"] for r in rows), rows)
        made.append(key)
    return tuple(made)


def create_goals(book: Book) -> tuple[str, ...]:
    """One to three savings goals linked to the savings account."""
    names = book.rng.sample(GOAL_NAMES, book.rng.randint(*GOAL_COUNT))
    for priority, name in enumerate(names, start=1):
        percent = book.knobs.scale_percent
        target = scaled(book.rng.randint(50_000, 2_000_000) * 100, percent)
        plan.create_goal(
            book.conn,
            {
                "name": name,
                "linked_account_id": book.roles["savings"],
                "target_amount_minor": target,
                "current_locked_amount_minor": target * book.rng.randint(0, 5) // PERCENT,
                "monthly_contribution_minor": scaled(book.rng.randint(2_000, 40_000) * 100, percent),
                "target_date": book.as_of + timedelta(days=book.rng.randint(180, 1000)),
                "priority": priority,
            },
        )
    return tuple(names)
