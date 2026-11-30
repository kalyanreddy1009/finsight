"""Posts a synthetic household's history through LedgerService, in date order.

Each month's operations are scheduled with their dates and flushed in date order, so every asset
account's running balance is checked as it moves. An asset debit that would overdraw the account falls
back to the credit card. Every write goes through the service; statement descriptors are normalised
with the app's IndianBankingNormalizer and matched to merchants with its rule categoriser.
"""

import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.finance.ledger_service import LedgerService
from app.finance.queries import journal_entry_id_of
from app.ingestion.normalizer import IndianBankingNormalizer, NormalizedTransactionCandidate, RawParsedRow
from app.ingestion.rule_categorizer import MerchantIndex, categorize
from finetune.catalog import SHOPS, Profile, Shop, render_descriptor
from finetune.months import month_bounds, month_key, parse_key, shift_month

ASSET_ROLES = ("savings", "salary", "salary2", "cash")
SALARY_ROLES = ("salary", "salary2")
CARD_SHARE_PERCENT = 60
CASH_SHARE_PERCENT = 70
REFUND_SHARE_PERCENT = 12
SALARY_SWEEP_PERCENT = 40
SALARY_DAYS = 3
CASH_WITHDRAWAL_RUPEES = (2000, 6000)
CARD_BILL_DAY = 5
REFUND_DAYS = (3, 10)
REFUND_CATEGORY = "Shopping"
FREELANCE_PAID_PERCENT = 85
MONTHLY_TRANSFER_INCOME = ("allowance", "pension")
PERCENT = 100
Action = Callable[[], None]


@dataclass(frozen=True)
class LedgerKnobs:
    """Settings a variant may change for one ledger. The defaults give the base dataset."""

    scale_percent: int = PERCENT  # applied to every money amount in the ledger
    refund_share_percent: int = REFUND_SHARE_PERCENT
    reversals_per_month: int = 1
    empty_category: str | None = None  # no discretionary spend in this category in one month
    all_bills: bool = False  # every catalogue bill is active, not only the profile's
    creep_bonus_points: int = 0  # added to each bill's price rise, where it has one
    shops: tuple[Shop, ...] = SHOPS
    as_of_choices: tuple[date, ...] | None = None  # when set, as_of is drawn from these


def scaled(minor: int, percent: int) -> int:
    """An amount in paise scaled by a whole percentage, rounded down. 100 percent is the identity."""
    return minor * percent // PERCENT


@dataclass(frozen=True)
class AccountRef:
    """A user account in a built ledger: its role in the history, its id and its display name."""

    role: str
    account_id: str
    name: str


@dataclass
class Posted:
    """A discretionary expense, from scheduling to posting. ``tx_id`` is set once it is posted."""

    role: str
    tx_date: date
    amount_minor: int
    category: str
    raw: str
    local: bool
    tx_id: str | None = None


@dataclass
class Book:
    """Posting state for one synthetic ledger."""

    conn: sqlite3.Connection
    rng: random.Random
    as_of: date
    roles: dict[str, str] = field(default_factory=dict)  # account role -> account id
    account_names: dict[str, str] = field(default_factory=dict)  # account role -> display name
    categories: dict[str, str] = field(default_factory=dict)  # category name -> category id
    index: MerchantIndex | None = None
    spend: dict[tuple[str, str], int] = field(default_factory=dict)  # (YYYY-MM, category) -> paise
    card_spend: dict[str, int] = field(default_factory=dict)  # YYYY-MM -> paise charged to the card
    pending: dict[str, list[tuple[date, int, Action]]] = field(default_factory=dict)
    sequence: int = 0
    match_cache: dict[tuple[str, str | None], str | None] = field(default_factory=dict)
    knobs: LedgerKnobs = field(default_factory=LedgerKnobs)
    empty_month: str | None = None  # the month whose discretionary spend skips knobs.empty_category

    @property
    def service(self) -> LedgerService:
        return LedgerService(self.conn)


def primary_role(book: Book) -> str:
    """The account day-to-day spending and bills are paid from."""
    return "salary" if "salary" in book.roles else "savings"


def random_day(rng: random.Random, first: date, last: date) -> date:
    return first.replace(day=rng.randint(1, last.day))


def normalize(raw: str, account_id: str, tx_date: date, amount_minor: int, direction: str):
    """The app's normalised view of one raw narration: clean description, VPA, UTR and fingerprint."""
    row = RawParsedRow(
        row_index=0,
        page_number=1,
        tx_date=tx_date,
        raw_description=raw,
        debit_minor=amount_minor if direction == "DEBIT" else 0,
        credit_minor=amount_minor if direction == "CREDIT" else 0,
        stated_running_balance_minor=None,
    )
    result = IndianBankingNormalizer.normalize_and_verify_rows(account_id, 0, 0, [row])
    return result.candidates[0]


# ------------------------------------------------------------------ scheduling


def schedule(book: Book, tx_date: date, action: Action) -> None:
    """Queue an operation under its month; it runs when that month is flushed, in date order."""
    book.sequence += 1
    book.pending.setdefault(month_key(tx_date), []).append((tx_date, book.sequence, action))


def flush_month(book: Book, key: str) -> None:
    for _, _, action in sorted(book.pending.pop(key, []), key=lambda op: (op[0], op[1])):
        action()


def flush_remaining(book: Book) -> None:
    for key in sorted(book.pending):
        flush_month(book, key)


def _affordable(book: Book, role: str, amount_minor: int) -> bool:
    return book.service.account_balance(book.roles[role]) >= amount_minor


def _funded_role(book: Book, role: str, amount_minor: int) -> str | None:
    """The role to debit: the asset account if it can pay, else the card, else nothing."""
    if role not in ASSET_ROLES or _affordable(book, role, amount_minor):
        return role
    return "card" if "card" in book.roles else None


def _tally(book: Book, month: str, category: str, role: str, delta: int) -> None:
    book.spend[(month, category)] = book.spend.get((month, category), 0) + delta
    if role == "card":
        book.card_spend[month] = book.card_spend.get(month, 0) + delta


# ----------------------------------------------------------------- expenses


def _match_merchant(book: Book, candidate: NormalizedTransactionCandidate) -> str | None:
    if book.index is None:
        raise RuntimeError("The merchant index must be loaded before posting expenses.")
    key = (candidate.clean_description, candidate.extracted_vpa)
    if key not in book.match_cache:
        match = categorize(
            book.conn,
            clean_description=candidate.clean_description,
            extracted_vpa=candidate.extracted_vpa,
            direction=candidate.direction,
            merchants=book.index,
        )
        book.match_cache[key] = match.merchant_id
    return book.match_cache[key]


def _post_expense(book: Book, posted: Posted, key: str, merchant_id: str | None) -> None:
    role = _funded_role(book, posted.role, posted.amount_minor)
    if role is None:
        return
    account_id = book.roles[role]
    candidate = normalize(posted.raw, account_id, posted.tx_date, posted.amount_minor, "DEBIT")
    merchant = merchant_id if merchant_id is not None else _match_merchant(book, candidate)
    posted.tx_id = book.service.record_expense(
        source_account_id=account_id,
        category_id=book.categories[posted.category],
        amount_minor=posted.amount_minor,
        tx_date=posted.tx_date,
        idempotency_key=key,
        description=posted.raw,
        clean_description=candidate.clean_description,
        merchant_id=merchant,
        dedup_fingerprint=candidate.dedup_fingerprint,
        external_reference=candidate.external_utr,
    )
    posted.role = role
    _tally(book, month_key(posted.tx_date), posted.category, role, posted.amount_minor)


def schedule_expense(book: Book, *, role: str, tx_date: date, raw: str, amount_minor: int,
                     category: str, key: str, merchant_id: str | None = None,
                     local: bool = False) -> Posted:  # fmt: skip
    """Queue an expense; the merchant is matched at posting unless ``merchant_id`` is given."""
    posted = Posted(role, tx_date, amount_minor, category, raw, local)
    schedule(book, tx_date, lambda: _post_expense(book, posted, key, merchant_id))
    return posted


def _post_refund(book: Book, original: Posted, tx_date: date, amount_minor: int) -> None:
    if original.tx_id is None:
        return
    raw = f"REFUND {original.raw}"
    candidate = normalize(raw, book.roles["card"], tx_date, amount_minor, "CREDIT")
    book.service.record_refund(
        dest_account_id=book.roles["card"],
        original_transaction_id=original.tx_id,
        amount_minor=amount_minor,
        tx_date=tx_date,
        idempotency_key=f"refund:{original.tx_id}",
        description=raw,
        clean_description=candidate.clean_description,
    )
    _tally(book, month_key(tx_date), original.category, "card", -amount_minor)


def _maybe_refund(book: Book, posted: Posted) -> None:
    """Some card purchases in the shopping category are refunded, in full or in part, a few days later."""
    if posted.role != "card" or posted.category != REFUND_CATEGORY:
        return
    if book.rng.randrange(100) >= book.knobs.refund_share_percent:
        return
    tx_date = posted.tx_date + timedelta(days=book.rng.randint(*REFUND_DAYS))
    if tx_date > book.as_of:
        return
    full = book.rng.randrange(2) == 1
    amount = posted.amount_minor if full else posted.amount_minor // 2
    schedule(book, tx_date, lambda: _post_refund(book, posted, tx_date, amount))


def schedule_reversal(book: Book, candidates: list[Posted]) -> None:
    """Reverse the month's local expenses, dated on the same day as each original (one by default)."""
    if not candidates:
        return
    count = min(book.knobs.reversals_per_month, len(candidates))
    originals = [book.rng.choice(candidates)] if count == 1 else book.rng.sample(candidates, count)
    for original in originals:
        _schedule_reversal_of(book, original)


def _schedule_reversal_of(book: Book, original: Posted) -> None:
    def reverse() -> None:
        if original.tx_id is None or original.role == "card":
            return
        book.service.reverse_entry(
            journal_entry_id=journal_entry_id_of(book.conn, original.tx_id),
            entry_date=original.tx_date,
            idempotency_key=f"reversal:{original.tx_id}",
        )
        _tally(book, month_key(original.tx_date), original.category, original.role, -original.amount_minor)

    schedule(book, original.tx_date, reverse)


# ------------------------------------------------------------ income, transfers


def schedule_income(book: Book, *, role: str, tx_date: date, raw: str, amount_minor: int,
                    category: str, key: str) -> None:
    def post() -> None:
        account_id = book.roles[role]
        candidate = normalize(raw, account_id, tx_date, amount_minor, "CREDIT")
        book.service.record_income(
            dest_account_id=account_id,
            category_id=book.categories[category],
            amount_minor=amount_minor,
            tx_date=tx_date,
            idempotency_key=key,
            description=raw,
            clean_description=candidate.clean_description,
            dedup_fingerprint=candidate.dedup_fingerprint,
            external_reference=candidate.external_utr,
        )

    schedule(book, tx_date, post)


def schedule_transfer(book: Book, *, source: str, dest: str, tx_date: date, raw: str,
                      amount_minor: int, key: str) -> None:
    """Queue a transfer; an asset source that cannot cover it is left unpaid."""

    def post() -> None:
        if source in ASSET_ROLES and not _affordable(book, source, amount_minor):
            return
        book.service.record_transfer(
            from_account_id=book.roles[source],
            to_account_id=book.roles[dest],
            amount_minor=amount_minor,
            tx_date=tx_date,
            idempotency_key=key,
            description=raw,
            clean_description=raw,
        )

    schedule(book, tx_date, post)


def schedule_card_bill(book: Book, key: str) -> None:
    """Schedule a card settlement on the fifth of the next month, when the card's balance is known."""
    if "card" not in book.roles:
        return
    paid_on = shift_month(parse_key(key), 1).replace(day=CARD_BILL_DAY)
    if paid_on > book.as_of:
        return
    schedule(book, paid_on, lambda: _settle_card(book, paid_on, key))


def _settle_card(book: Book, paid_on: date, key: str) -> None:
    """Pay the card's balance from savings first, then the primary account, as far as each can cover it."""
    owed = -book.service.account_balance(book.roles["card"])
    for role in dict.fromkeys(("savings", primary_role(book))):
        if owed <= 0:
            break
        pay = min(owed, book.service.account_balance(book.roles[role]))
        if pay <= 0:
            continue
        book.service.record_transfer(
            from_account_id=book.roles[role],
            to_account_id=book.roles["card"],
            amount_minor=pay,
            tx_date=paid_on,
            idempotency_key=f"cardbill:{key}:{role}",
            description="CARD PAYMENT ICICI BANK",
            clean_description="CARD PAYMENT ICICI BANK",
        )
        owed -= pay


# -------------------------------------------------------------- month generation


def _post_salary(book: Book, profile: Profile, key: str, first: date, last: date) -> None:
    salary_roles = SALARY_ROLES if profile.income == "dual_salary" else SALARY_ROLES[:1]
    for role in salary_roles:
        tag = "" if role == SALARY_ROLES[0] else f"{role}:"
        tx_date = first.replace(day=book.rng.randint(1, min(SALARY_DAYS, last.day)))
        amount = scaled(book.rng.randint(*profile.income_rupees) * 100, book.knobs.scale_percent)
        schedule_income(
            book, role=role, tx_date=tx_date, raw=f"NEFT CR-{profile.payer}-SALARY",
            amount_minor=amount, category="Salary", key=f"salary:{tag}{key}",
        )  # fmt: skip
        schedule_transfer(
            book, source=role, dest="savings", tx_date=tx_date, raw="TRF TO SAVINGS",
            amount_minor=amount * SALARY_SWEEP_PERCENT // 100, key=f"sweep:{tag}{key}",
        )  # fmt: skip


def _post_income(book: Book, profile: Profile, key: str, first: date, last: date) -> None:
    rng = book.rng
    percent = book.knobs.scale_percent
    if profile.income in ("salary", "dual_salary"):
        _post_salary(book, profile, key, first, last)
    elif profile.income in MONTHLY_TRANSFER_INCOME:
        schedule_income(
            book, role="savings", tx_date=random_day(rng, first, last),
            raw=f"NEFT CR {profile.payer}",
            amount_minor=scaled(rng.randint(*profile.income_rupees) * 100, percent),
            category="Other income", key=f"allowance:{key}",
        )  # fmt: skip
    elif rng.randrange(100) < FREELANCE_PAID_PERCENT:
        schedule_income(
            book, role="savings", tx_date=random_day(rng, first, last),
            raw=f"NEFT CR-{profile.payer}-INVOICE {key}",
            amount_minor=scaled(rng.randint(*profile.income_rupees) * 100, percent),
            category="Freelance income", key=f"invoice:{key}",
        )  # fmt: skip


def _eligible_shops(book: Book, key: str) -> tuple[Shop, ...]:
    """The shops a month can spend at: all of the knobs' shops, less the empty category in its empty month."""
    shops = book.knobs.shops
    if key != book.empty_month or book.knobs.empty_category is None:
        return shops
    return tuple(shop for shop in shops if shop.category != book.knobs.empty_category)


def _choose_shop(rng: random.Random, shops: tuple[Shop, ...]) -> Shop:
    return rng.choices(shops, weights=[shop.weight for shop in shops])[0]


def _pick_role(book: Book, shop: Shop) -> str:
    rng = book.rng
    if shop.card_friendly and "card" in book.roles and rng.randrange(100) < CARD_SHARE_PERCENT:
        return "card"
    if not shop.in_library and "cash" in book.roles and rng.randrange(100) < CASH_SHARE_PERCENT:
        return "cash"
    return primary_role(book)


def _post_discretionary(book: Book, profile: Profile, key: str, first: date, last: date) -> list[Posted]:
    local: list[Posted] = []
    shops = _eligible_shops(book, key)
    for number in range(book.rng.randint(*profile.expenses)):
        shop = _choose_shop(book.rng, shops)
        posted = schedule_expense(
            book,
            role=_pick_role(book, shop),
            tx_date=random_day(book.rng, first, last),
            raw=render_descriptor(book.rng.choice(shop.descriptors), book.rng),
            amount_minor=scaled(
                book.rng.randint(shop.min_rupees * 100, shop.max_rupees * 100), book.knobs.scale_percent
            ),
            category=shop.category,
            key=f"exp:{key}:{number:03d}",
            local=not shop.in_library,
        )  # fmt: skip
        _maybe_refund(book, posted)
        if posted.local:
            local.append(posted)
    return local


def _post_cash_withdrawal(book: Book, key: str, first: date, last: date) -> None:
    if "cash" not in book.roles:
        return
    schedule_transfer(
        book,
        source="savings",
        dest="cash",
        tx_date=random_day(book.rng, first, last),
        raw="ATM CASH WDL",
        amount_minor=scaled(book.rng.randint(*CASH_WITHDRAWAL_RUPEES) * 100, book.knobs.scale_percent),
        key=f"atm:{key}",
    )


def post_month_flows(book: Book, profile: Profile, first: date) -> list[Posted]:
    """Schedule one month's income, discretionary spend and cash withdrawals; return its local expenses."""
    key = month_key(first)
    last = min(month_bounds(key)[1], book.as_of)
    _post_income(book, profile, key, first, last)
    local = _post_discretionary(book, profile, key, first, last)
    _post_cash_withdrawal(book, key, first, last)
    return local
