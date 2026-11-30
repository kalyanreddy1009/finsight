"""Builds one synthetic FinSight ledger: a new SQLite database, migrated and seeded as the app does,
then populated through the ledger and plan services only.

Determinism: randomness comes from seeded random.Random instances. Random UUIDs are replaced by a seeded
generator while the build runs, and the wall-clock audit columns are pinned to the as-of date. The as-of
date is derived from the seed, so one seed and profile always give the same ledger facts.
"""

import random
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from app.database.migrate import apply_migrations
from app.database.seed import seed_merchant_library, seed_system_accounts
from app.database.session import connect, transaction
from app.finance import chart
from app.finance.queries import OpeningBalance, create_account_with_opening
from app.ingestion.rule_categorizer import load_merchants
from finetune import ledger_history as history
from finetune import ledger_plans as plans
from finetune.catalog import EXPENSE_CATEGORIES, INCOME_CATEGORIES, PROFILES, SEALED_PROFILES, Profile
from finetune.ledger_history import AccountRef, LedgerKnobs, scaled
from finetune.months import month_key, parse_key, shift_month

AS_OF_EARLIEST = date(2025, 1, 1)
AS_OF_SPAN_DAYS = 540
OPENING_RUPEES = (100_000, 300_000)
CREDIT_LIMIT_MINOR = 20_000_000
CREEP_MONTHS = 2
PINNED_TABLES = (
    "accounts", "categories", "transactions", "financial_goals", "recurring_rules", "budgets",
    "budget_categories", "merchants",
)  # fmt: skip
PINNED_COLUMNS = ("created_at", "updated_at")


@dataclass(frozen=True)
class LedgerInfo:
    """What the question samplers need to know about one built ledger."""

    path: Path
    seed: int
    profile: str
    as_of: date
    months: tuple[str, ...]  # YYYY-MM keys, oldest first, ending with the as-of month
    accounts: tuple[AccountRef, ...]
    expense_categories: tuple[tuple[str, str], ...]  # (name, category id)
    merchant_names: tuple[str, ...]  # merchants with posted spend, by canonical name
    bill_names: tuple[str, ...]
    budget_months: tuple[str, ...]
    goal_names: tuple[str, ...]
    amount_scale_percent: int  # the ledger's money scale; 100 means the catalogue amounts as they are


@contextmanager
def _seeded_uuids(rng: random.Random) -> Iterator[None]:
    """Replace uuid4 with a seeded generator for the duration of a build, then restore it."""
    original = uuid.uuid4

    def seeded() -> uuid.UUID:
        return uuid.UUID(int=rng.getrandbits(128), version=4)

    uuid.uuid4 = seeded
    try:
        yield
    finally:
        uuid.uuid4 = original


def _profile(name: str) -> Profile:
    known = {**PROFILES, **SEALED_PROFILES}
    if name not in known:
        raise ValueError(f"Unknown profile {name!r}; choose from {', '.join(known)}.")
    return known[name]


def _check_seed(seed: int) -> None:
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be a non-negative integer.")


def history_months(as_of: date, count: int) -> tuple[str, ...]:
    current = as_of.replace(day=1)
    return tuple(month_key(shift_month(current, offset)) for offset in range(-(count - 1), 1))


def build_ledger(
    path: Path | str, seed: int, profile: str, knobs: LedgerKnobs | None = None
) -> LedgerInfo:
    """Create a new ledger database at ``path`` for ``seed`` and the named household ``profile``.

    ``knobs`` are the variant's settings for this ledger; None gives the base dataset."""
    spec = _profile(profile)
    knobs = knobs or LedgerKnobs()
    _check_seed(seed)
    target = Path(path)
    if target.exists():
        raise FileExistsError("The ledger database already exists; choose a new path.")
    with _seeded_uuids(random.Random(f"uuid:{seed}")):
        conn = connect(target, None)
        try:
            apply_migrations(conn)
            seed_system_accounts(conn)
            seed_merchant_library(conn)
            return _populate(conn, target, seed, spec, random.Random(f"ledger:{seed}"), knobs)
        finally:
            conn.close()


def _populate(
    conn: sqlite3.Connection, path: Path, seed: int, spec: Profile, rng: random.Random, knobs: LedgerKnobs
) -> LedgerInfo:
    if knobs.as_of_choices:
        as_of = rng.choice(knobs.as_of_choices)
    else:
        as_of = AS_OF_EARLIEST + timedelta(days=rng.randint(0, AS_OF_SPAN_DAYS))
    months = history_months(as_of, rng.randint(*spec.months))
    empty_month = months[len(months) // 2] if knobs.empty_category else None
    with transaction(conn):
        book = history.Book(conn=conn, rng=rng, as_of=as_of, knobs=knobs, empty_month=empty_month)
        _open_accounts(book, spec, parse_key(months[0]))
        _create_categories(book)
        rules = plans.create_rules(book, spec)
        book.index = load_merchants(conn)
        for key in months:
            first = parse_key(key)
            local = history.post_month_flows(book, spec, first)
            plans.post_recurring_month(book, rules, first, months[-CREEP_MONTHS:])
            history.schedule_reversal(book, local)
            history.flush_month(book, key)
            history.schedule_card_bill(book, key)
        history.flush_remaining(book)
        budget_months = plans.create_budgets(book, months)
        goal_names = plans.create_goals(book)
        _pin_timestamps(conn, as_of)
    return _info(conn, path, seed, spec, as_of, months, book, rules, budget_months, goal_names)


def _add_account(book: history.Book, role: str, name: str, account_class: str, subtype: str,
                 opening: OpeningBalance | None = None, **fields) -> None:  # fmt: skip
    record = create_account_with_opening(
        book.conn, opening, name=name, account_class=account_class, account_subtype=subtype, **fields
    )
    book.roles[role] = record["id"]
    book.account_names[role] = name


def _open_accounts(book: history.Book, spec: Profile, start: date) -> None:
    percent = book.knobs.scale_percent
    opening_minor = scaled(book.rng.randint(*OPENING_RUPEES) * 100, percent)
    opening = OpeningBalance(opening_minor, start - timedelta(days=1))
    _add_account(book, "savings", "HDFC Savings", "ASSET", "BANK_SAVINGS", opening, institution="HDFC Bank")
    if spec.income in ("salary", "dual_salary"):
        _add_account(book, "salary", "SBI Salary Account", "ASSET", "BANK_CURRENT", institution="SBI")
    if spec.income == "dual_salary":
        _add_account(book, "salary2", "Axis Salary Account", "ASSET", "BANK_CURRENT", institution="Axis Bank")
    if spec.has_card:
        _add_account(
            book, "card", "ICICI Credit Card", "LIABILITY", "CREDIT_CARD", institution="ICICI Bank",
            is_liquid=False, credit_limit_minor=scaled(CREDIT_LIMIT_MINOR, percent), billing_day=1,
            due_day=20,
        )  # fmt: skip
    if spec.has_cash:
        _add_account(book, "cash", "Cash Wallet", "ASSET", "CASH")


def _create_categories(book: history.Book) -> None:
    for name, tax_section in EXPENSE_CATEGORIES:
        category_id, _ = chart.create_category(
            book.conn, name=name, category_type="EXPENSE", default_tax_section=tax_section
        )
        book.categories[name] = category_id
    for name in INCOME_CATEGORIES:
        category_id, _ = chart.create_category(book.conn, name=name, category_type="INCOME")
        book.categories[name] = category_id


def _pin_timestamps(conn: sqlite3.Connection, as_of: date) -> None:
    """Set wall-clock audit columns to the as-of date so exported figures are reproducible."""
    stamp = f"{as_of.isoformat()}T00:00:00.000Z"
    for table in PINNED_TABLES:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        for column in PINNED_COLUMNS:
            if column in columns:
                conn.execute(f"UPDATE {table} SET {column} = ?", (stamp,))


def _info(
    conn: sqlite3.Connection,
    path: Path,
    seed: int,
    spec: Profile,
    as_of: date,
    months: tuple[str, ...],
    book: history.Book,
    rules: list[plans.Rule],
    budget_months: tuple[str, ...],
    goal_names: tuple[str, ...],
) -> LedgerInfo:
    rows = conn.execute(
        "SELECT DISTINCT m.canonical_name AS name FROM transactions t "
        "JOIN merchants m ON m.id = t.merchant_id ORDER BY m.canonical_name"
    ).fetchall()
    return LedgerInfo(
        path=path,
        seed=seed,
        profile=spec.name,
        as_of=as_of,
        months=months,
        accounts=tuple(AccountRef(role, book.roles[role], book.account_names[role]) for role in book.roles),
        expense_categories=tuple((name, book.categories[name]) for name, _ in EXPENSE_CATEGORIES),
        merchant_names=tuple(row["name"] for row in rows),
        bill_names=tuple(rule.name for rule in rules),
        budget_months=budget_months,
        goal_names=goal_names,
        amount_scale_percent=book.knobs.scale_percent,
    )
