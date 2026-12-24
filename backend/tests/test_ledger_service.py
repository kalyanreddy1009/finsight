import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pytest

from app.database import seed
from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect, transaction
from app.finance import chart, ledger_service
from app.finance.ledger_service import (
    MAX_AMOUNT_MINOR,
    IdempotencyConflictError,
    LedgerService,
    SplitShareSpec,
)
from app.mcp.tools import _MERCHANT_TOTALS_SQL

DAY = date(2026, 11, 12)
TABLES = ("journal_entries", "journal_lines", "transactions", "reimbursable_splits")


@dataclass(frozen=True)
class World:
    svc: LedgerService
    conn: sqlite3.Connection
    bank_a: str
    bank_b: str
    card: str
    dining: str
    dining_ledger: str
    salary: str
    salary_ledger: str


@pytest.fixture
def world(conn: sqlite3.Connection) -> World:
    bank_a = chart.create_account(conn, name="Bank A", account_class="ASSET", account_subtype="BANK_SAVINGS")
    bank_b = chart.create_account(conn, name="Bank B", account_class="ASSET", account_subtype="BANK_CURRENT")
    card = chart.create_account(
        conn, name="Card", account_class="LIABILITY", account_subtype="CREDIT_CARD", credit_limit_minor=10**7
    )
    dining, dining_ledger = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    salary, salary_ledger = chart.create_category(conn, name="Salary", category_type="INCOME")
    return World(
        LedgerService(conn), conn, bank_a, bank_b, card, dining, dining_ledger, salary, salary_ledger
    )


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}  # noqa: S608


def line_map(conn: sqlite3.Connection, tx_id: str) -> dict[str, int]:
    rows = conn.execute(
        "SELECT l.account_id, l.signed_amount_minor FROM journal_lines l "
        "JOIN transactions t ON t.journal_entry_id = l.journal_entry_id WHERE t.id = ?",
        (tx_id,),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def entry_id(conn: sqlite3.Connection, tx_id: str) -> str:
    return conn.execute("SELECT journal_entry_id FROM transactions WHERE id = ?", (tx_id,)).fetchone()[0]


def class_total(conn: sqlite3.Connection, account_class: str) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(current_balance_minor), 0) FROM accounts WHERE account_class = ?",
        (account_class,),
    ).fetchone()[0]


def expense(w: World, key: str, amount: int = 50000, account: str | None = None, **kw) -> str:
    return w.svc.record_expense(
        source_account_id=account or w.bank_a,
        category_id=w.dining,
        amount_minor=amount,
        tx_date=DAY,
        idempotency_key=key,
        **kw,
    )


def split_expense(w: World, key: str = "split") -> tuple[str, list[str]]:
    specs = [SplitShareSpec("Asha", "asha@upi", 40000), SplitShareSpec("Ravi", None, 40000)]
    tx = expense(w, key, 120000, splits=specs)
    ids = [r[0] for r in w.conn.execute("SELECT id FROM reimbursable_splits ORDER BY counterparty_name")]
    return tx, ids


def settle(w: World, split_id: str, amount: int, key: str) -> str:
    return w.svc.settle_split(
        split_id=split_id, bank_account_id=w.bank_a, amount_minor=amount, tx_date=DAY, idempotency_key=key
    )


# ------------------------------------------------------------- posting matrix


def test_standard_bank_expense(world: World) -> None:
    tx = expense(world, "e1", 50000)
    assert line_map(world.conn, tx) == {world.bank_a: -50000, world.dining_ledger: 50000}
    assert world.svc.account_balance(world.bank_a) == -50000
    assert class_total(world.conn, "EXPENSE") == 50000
    assert world.svc.verify_integrity().is_clean


def test_credit_card_purchase(world: World) -> None:
    tx = expense(world, "e1", 200000, account=world.card)
    assert line_map(world.conn, tx) == {world.card: -200000, world.dining_ledger: 200000}
    assert world.svc.account_balance(world.card) == -200000
    assert class_total(world.conn, "EXPENSE") == 200000


def test_card_bill_payment_leaves_expense_unchanged(world: World) -> None:
    expense(world, "e1", 200000, account=world.card)
    tx = world.svc.record_transfer(
        from_account_id=world.bank_a, to_account_id=world.card, amount_minor=200000, tx_date=DAY,
        idempotency_key="pay",
    )  # fmt: skip
    assert line_map(world.conn, tx) == {world.card: 200000, world.bank_a: -200000}
    assert world.svc.account_balance(world.card) == 0
    assert class_total(world.conn, "EXPENSE") == 200000
    assert class_total(world.conn, "INCOME") == 0
    row = world.conn.execute(
        "SELECT t.transaction_type, e.entry_type FROM transactions t "
        "JOIN journal_entries e ON e.id = t.journal_entry_id WHERE t.id = ?",
        (tx,),
    ).fetchone()
    assert tuple(row) == ("CARD_SETTLEMENT", "CARD_SETTLEMENT")


def test_own_account_transfer(world: World) -> None:
    tx = world.svc.record_transfer(
        from_account_id=world.bank_a, to_account_id=world.bank_b, amount_minor=1000000, tx_date=DAY,
        idempotency_key="t1",
    )  # fmt: skip
    assert line_map(world.conn, tx) == {world.bank_b: 1000000, world.bank_a: -1000000}
    assert class_total(world.conn, "EXPENSE") == 0
    assert class_total(world.conn, "INCOME") == 0
    row = world.conn.execute(
        "SELECT t.transaction_type, e.entry_type FROM transactions t "
        "JOIN journal_entries e ON e.id = t.journal_entry_id WHERE t.id = ?",
        (tx,),
    ).fetchone()
    assert tuple(row) == ("TRANSFER", "INTERNAL_TRANSFER")


def test_merchant_refund_offsets_expense(world: World) -> None:
    original = expense(world, "e1", 50000)
    tx = world.svc.record_refund(
        dest_account_id=world.bank_a, original_transaction_id=original, amount_minor=50000,
        tx_date=DAY, idempotency_key="r1",
    )  # fmt: skip
    assert line_map(world.conn, tx) == {world.bank_a: 50000, world.dining_ledger: -50000}
    assert class_total(world.conn, "EXPENSE") == 0
    linked = world.conn.execute(
        "SELECT linked_transaction_id FROM transactions WHERE id = ?", (tx,)
    ).fetchone()
    assert linked[0] == original


def test_refund_to_card_reduces_liability(world: World) -> None:
    original = expense(world, "e1", 30000, account=world.card)
    world.svc.record_refund(
        dest_account_id=world.card, original_transaction_id=original, amount_minor=10000,
        tx_date=DAY, idempotency_key="r1",
    )  # fmt: skip
    assert world.svc.account_balance(world.card) == -20000
    assert class_total(world.conn, "EXPENSE") == 20000


def test_group_split_three_ways(world: World) -> None:
    tx, split_ids = split_expense(world)
    assert line_map(world.conn, tx) == {
        world.bank_a: -120000,
        world.dining_ledger: 40000,
        seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID: 80000,
    }
    assert class_total(world.conn, "EXPENSE") == 40000
    row = world.conn.execute(
        "SELECT amount_minor, user_share_minor FROM transactions WHERE id = ?", (tx,)
    ).fetchone()
    assert tuple(row) == (120000, 40000)
    assert len(split_ids) == 2
    entry_type = world.conn.execute(
        "SELECT entry_type FROM journal_entries WHERE id = ?", (entry_id(world.conn, tx),)
    ).fetchone()[0]
    assert entry_type == "SPLIT_EXPENSE"
    statuses = {r[0] for r in world.conn.execute("SELECT status FROM reimbursable_splits")}
    assert statuses == {"OPEN"}


def test_friend_repayment_settles_receivable(world: World) -> None:
    _, split_ids = split_expense(world)
    tx = settle(world, split_ids[0], 40000, "s1")
    assert line_map(world.conn, tx) == {world.bank_a: 40000, seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID: -40000}
    assert class_total(world.conn, "EXPENSE") == 40000
    assert class_total(world.conn, "INCOME") == 0
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 40000
    entry_type = world.conn.execute(
        "SELECT entry_type FROM journal_entries WHERE id = ?", (entry_id(world.conn, tx),)
    ).fetchone()[0]
    assert entry_type == "REIMBURSEMENT_SETTLEMENT"


def test_income_credits_income_account(world: World) -> None:
    tx = world.svc.record_income(
        dest_account_id=world.bank_a, category_id=world.salary, amount_minor=900000, tx_date=DAY,
        idempotency_key="i1",
    )  # fmt: skip
    assert line_map(world.conn, tx) == {world.bank_a: 900000, world.salary_ledger: -900000}
    assert class_total(world.conn, "INCOME") == -900000


def test_opening_balances_signed(world: World) -> None:
    world.svc.record_opening_balance(
        account_id=world.bank_a, amount_minor=500000, entry_date=DAY, idempotency_key="o1"
    )
    world.svc.record_opening_balance(
        account_id=world.card, amount_minor=-120000, entry_date=DAY, idempotency_key="o2"
    )
    assert world.svc.account_balance(world.bank_a) == 500000
    assert world.svc.account_balance(world.card) == -120000
    assert world.svc.account_balance(seed.OPENING_EQUITY_ACCOUNT_ID) == -380000
    assert world.svc.verify_integrity().is_clean


def test_split_equal_to_total_has_no_expense_line(world: World) -> None:
    tx = expense(world, "e1", 1000, splits=[SplitShareSpec("Asha", None, 1000)])
    assert line_map(world.conn, tx) == {world.bank_a: -1000, seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID: 1000}
    user_share = world.conn.execute(
        "SELECT user_share_minor FROM transactions WHERE id = ?", (tx,)
    ).fetchone()
    assert user_share[0] == 0


def test_provisional_flags(world: World) -> None:
    tx = expense(world, "e1", is_provisional=True)
    status = world.conn.execute("SELECT review_status FROM transactions WHERE id = ?", (tx,)).fetchone()[0]
    flag = world.conn.execute(
        "SELECT is_provisional FROM journal_entries WHERE id = ?", (entry_id(world.conn, tx),)
    ).fetchone()[0]
    assert (status, flag) == ("PROVISIONAL", 1)
    normal = expense(world, "e2")
    assert (
        world.conn.execute("SELECT review_status FROM transactions WHERE id = ?", (normal,)).fetchone()[0]
        == "USER_APPROVED"
    )


# ----------------------------------------------------------------- idempotency


def test_idempotent_replay_of_every_method(world: World) -> None:
    w = world
    base = expense(w, "base", 100000)
    _, split_ids = split_expense(w, "base-split")
    calls = {
        "opening": lambda: w.svc.record_opening_balance(
            account_id=w.bank_b, amount_minor=777, entry_date=DAY, idempotency_key="k-open"
        ),
        "expense": lambda: expense(w, "k-exp", 4000),
        "expense_split": lambda: expense(w, "k-exp-split", 4000, splits=[SplitShareSpec("A", None, 1000)]),
        "income": lambda: w.svc.record_income(
            dest_account_id=w.bank_a, category_id=w.salary, amount_minor=5000, tx_date=DAY,
            idempotency_key="k-inc",
        ),
        "transfer": lambda: w.svc.record_transfer(
            from_account_id=w.bank_a, to_account_id=w.bank_b, amount_minor=300, tx_date=DAY,
            idempotency_key="k-tr",
        ),
        "refund": lambda: w.svc.record_refund(
            dest_account_id=w.bank_a, original_transaction_id=base, amount_minor=100000,
            tx_date=DAY, idempotency_key="k-ref",
        ),
        "settle": lambda: settle(w, split_ids[0], 40000, "k-set"),
        "reverse": lambda: w.svc.reverse_entry(
            journal_entry_id=entry_id(w.conn, expense(w, "k-to-reverse", 10)), entry_date=DAY,
            idempotency_key="k-rev",
        ),
    }  # fmt: skip
    for name, call in calls.items():
        first = call()
        before = counts(w.conn)
        balances = [
            tuple(r) for r in w.conn.execute("SELECT id, current_balance_minor FROM accounts ORDER BY id")
        ]
        assert call() == first, name
        assert counts(w.conn) == before, name
        after = [
            tuple(r) for r in w.conn.execute("SELECT id, current_balance_minor FROM accounts ORDER BY id")
        ]
        assert after == balances, name
    assert w.svc.verify_integrity().is_clean


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize("bad", [1.5, 100.0, True, "100", None])
def test_non_int_amounts_raise_type_error(world: World, bad: object) -> None:
    with pytest.raises(TypeError):
        expense(world, "e", bad)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        world.svc.record_opening_balance(
            account_id=world.bank_a,
            amount_minor=bad,
            entry_date=DAY,
            idempotency_key="o",  # type: ignore[arg-type]
        )
    assert counts(world.conn) == dict.fromkeys(TABLES, 0)


@pytest.mark.parametrize("bad", [0, -1])
def test_non_positive_amounts_raise_value_error(world: World, bad: int) -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        expense(world, "e", bad)
    with pytest.raises(ValueError):
        world.svc.record_income(
            dest_account_id=world.bank_a, category_id=world.salary, amount_minor=bad, tx_date=DAY,
            idempotency_key="i",
        )  # fmt: skip
    with pytest.raises(ValueError):
        world.svc.record_transfer(
            from_account_id=world.bank_a, to_account_id=world.bank_b, amount_minor=bad, tx_date=DAY,
            idempotency_key="t",
        )  # fmt: skip


def test_opening_balance_zero_rejected(world: World) -> None:
    with pytest.raises(ValueError, match="non-zero"):
        world.svc.record_opening_balance(
            account_id=world.bank_a, amount_minor=0, entry_date=DAY, idempotency_key="o"
        )


def test_split_validation(world: World) -> None:
    with pytest.raises(ValueError, match="cannot exceed"):
        expense(world, "e", 1000, splits=[SplitShareSpec("A", None, 600), SplitShareSpec("B", None, 401)])
    with pytest.raises(TypeError):
        expense(world, "e", 1000, splits=[SplitShareSpec("A", None, 1.5)])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        expense(world, "e", 1000, splits=[SplitShareSpec("A", None, 0)])
    assert counts(world.conn) == dict.fromkeys(TABLES, 0)


def test_transfer_same_account_rejected(world: World) -> None:
    with pytest.raises(ValueError, match="same account"):
        world.svc.record_transfer(
            from_account_id=world.bank_a, to_account_id=world.bank_a, amount_minor=1, tx_date=DAY,
            idempotency_key="t",
        )  # fmt: skip


def test_unknown_or_wrong_accounts_and_categories(world: World) -> None:
    with pytest.raises(ValueError, match="Unknown account"):
        expense(world, "e", account="nope")
    with pytest.raises(ValueError, match="cannot be used"):
        expense(world, "e", account=world.dining_ledger)
    with pytest.raises(ValueError, match="Category must be of type"):
        world.svc.record_expense(
            source_account_id=world.bank_a, category_id=world.salary, amount_minor=1, tx_date=DAY,
            idempotency_key="e",
        )  # fmt: skip
    with pytest.raises(ValueError, match="Unknown category"):
        world.svc.record_income(
            dest_account_id=world.bank_a, category_id="nope", amount_minor=1, tx_date=DAY,
            idempotency_key="i",
        )  # fmt: skip
    assert counts(world.conn) == dict.fromkeys(TABLES, 0)


def test_refund_limits(world: World) -> None:
    original = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=1200, tx_date=DAY,
        idempotency_key="e", splits=[SplitShareSpec("A", None, 800)],
    )  # fmt: skip

    def refund(amount: int, key: str) -> str:
        return world.svc.record_refund(
            dest_account_id=world.bank_a,
            original_transaction_id=original,
            amount_minor=amount,
            tx_date=DAY,
            idempotency_key=key,
        )

    with pytest.raises(ValueError, match="Refund exceeds"):
        refund(401, "r1")  # user share is 400
    refund(300, "r2")
    with pytest.raises(ValueError, match="Refund exceeds"):
        refund(101, "r3")  # cumulative
    refund(100, "r4")
    with pytest.raises(ValueError, match="Unknown original"):
        world.svc.record_refund(
            dest_account_id=world.bank_a, original_transaction_id="nope", amount_minor=1, tx_date=DAY,
            idempotency_key="r5",
        )  # fmt: skip


def test_refund_of_non_expense_rejected(world: World) -> None:
    transfer = world.svc.record_transfer(
        from_account_id=world.bank_a, to_account_id=world.bank_b, amount_minor=10, tx_date=DAY,
        idempotency_key="t",
    )  # fmt: skip
    with pytest.raises(ValueError, match="not a refundable expense"):
        world.svc.record_refund(
            dest_account_id=world.bank_a, original_transaction_id=transfer, amount_minor=1, tx_date=DAY,
            idempotency_key="r",
        )  # fmt: skip


def test_empty_idempotency_key_rejected(world: World) -> None:
    with pytest.raises(ValueError, match="idempotency_key"):
        expense(world, "")


# ------------------------------------------------------------------ atomicity


def test_failure_after_lines_leaves_no_rows(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    expense(world, "seed", 1000)
    before = counts(world.conn)
    balances = [
        tuple(r) for r in world.conn.execute("SELECT id, current_balance_minor FROM accounts ORDER BY id")
    ]

    def boom(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("forced")

    monkeypatch.setattr(LedgerService, "_insert_transaction", boom)
    with pytest.raises(RuntimeError):
        expense(world, "k", 5000, splits=[SplitShareSpec("A", None, 100)])
    monkeypatch.undo()
    assert counts(world.conn) == before
    after = [
        tuple(r) for r in world.conn.execute("SELECT id, current_balance_minor FROM accounts ORDER BY id")
    ]
    assert after == balances
    assert not world.conn.in_transaction
    assert expense(world, "k", 5000)  # key was not consumed by the failed attempt


def test_failure_in_split_insert_rolls_back_everything(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(LedgerService, "_insert_splits", boom)
    with pytest.raises(RuntimeError):
        expense(world, "k", 5000, splits=[SplitShareSpec("A", None, 100)])
    monkeypatch.undo()
    assert counts(world.conn) == dict.fromkeys(TABLES, 0)
    assert world.svc.account_balance(world.bank_a) == 0
    assert (
        world.conn.execute(
            "SELECT current_balance_minor FROM accounts WHERE id = ?", (world.bank_a,)
        ).fetchone()[0]
        == 0
    )


def test_failure_in_settlement_rolls_back(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _, split_ids = split_expense(world)
    before = counts(world.conn)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(LedgerService, "_apply_settlement", boom)
    with pytest.raises(RuntimeError):
        settle(world, split_ids[0], 100, "s")
    monkeypatch.undo()
    assert counts(world.conn) == before
    assert world.svc.verify_integrity().is_clean


# ---------------------------------------------------------- split settlement


def test_partial_then_full_settlement(world: World) -> None:
    _, split_ids = split_expense(world)
    first = settle(world, split_ids[0], 15000, "s1")
    row = world.conn.execute(
        "SELECT settled_amount_minor, status, settlement_transaction_id "
        "FROM reimbursable_splits WHERE id = ?",
        (split_ids[0],),
    ).fetchone()
    assert tuple(row) == (15000, "PARTIAL", first)
    with pytest.raises(ValueError, match="exceeds"):
        settle(world, split_ids[0], 25001, "s-over")
    second = settle(world, split_ids[0], 25000, "s2")
    row = world.conn.execute(
        "SELECT settled_amount_minor, status, settlement_transaction_id "
        "FROM reimbursable_splits WHERE id = ?",
        (split_ids[0],),
    ).fetchone()
    assert tuple(row) == (40000, "SETTLED", second)
    with pytest.raises(ValueError, match="not open"):
        settle(world, split_ids[0], 1, "s3")
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 40000
    assert world.svc.verify_integrity().is_clean


def test_settle_unknown_split(world: World) -> None:
    with pytest.raises(ValueError, match="Unknown split"):
        settle(world, "nope", 1, "s")


# -------------------------------------------------------------------- reversal


def test_reversal_restores_balances(world: World) -> None:
    tx, _ = split_expense(world)
    snapshot_before = {
        r[0]: r[1] for r in world.conn.execute("SELECT id, current_balance_minor FROM accounts")
    }
    assert snapshot_before[world.bank_a] == -120000
    rev = world.svc.reverse_entry(
        journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="rev"
    )
    balances = {r[0]: r[1] for r in world.conn.execute("SELECT id, current_balance_minor FROM accounts")}
    assert all(v == 0 for v in balances.values())
    original = world.conn.execute("SELECT review_status FROM transactions WHERE id = ?", (tx,)).fetchone()[0]
    assert original == "SUPERSEDED"
    row = world.conn.execute(
        "SELECT entry_type, reverses_journal_entry_id FROM journal_entries WHERE id = ?",
        (entry_id(world.conn, rev),),
    ).fetchone()
    assert tuple(row) == ("REVERSAL", entry_id(world.conn, tx))
    assert {r[0] for r in world.conn.execute("SELECT status FROM reimbursable_splits")} == {"WRITTEN_OFF"}
    assert world.svc.verify_integrity().is_clean


def test_reversal_rejections(world: World) -> None:
    tx = expense(world, "e")
    entry = entry_id(world.conn, tx)
    rev = world.svc.reverse_entry(journal_entry_id=entry, entry_date=DAY, idempotency_key="rev1")
    with pytest.raises(ValueError, match="already been reversed"):
        world.svc.reverse_entry(journal_entry_id=entry, entry_date=DAY, idempotency_key="rev2")
    with pytest.raises(ValueError, match="cannot be reversed"):
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, rev), entry_date=DAY, idempotency_key="rev3"
        )
    with pytest.raises(ValueError, match="Unknown"):
        world.svc.reverse_entry(journal_entry_id="nope", entry_date=DAY, idempotency_key="rev4")


def test_reversal_blocked_by_refund_or_settlement(world: World) -> None:
    tx = expense(world, "e", 1000)
    refund = world.svc.record_refund(
        dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=100, tx_date=DAY,
        idempotency_key="r",
    )  # fmt: skip
    with pytest.raises(ValueError, match="refunds"):
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="x1"
        )
    world.svc.reverse_entry(
        journal_entry_id=entry_id(world.conn, refund), entry_date=DAY, idempotency_key="x2"
    )
    world.svc.reverse_entry(journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="x3")

    split_tx, split_ids = split_expense(world)
    settle(world, split_ids[0], 5, "s")
    with pytest.raises(ValueError, match="settled"):
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, split_tx), entry_date=DAY, idempotency_key="x4"
        )


def test_reversed_refund_frees_refundable_amount(world: World) -> None:
    tx = expense(world, "e", 1000)
    refund = world.svc.record_refund(
        dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=1000, tx_date=DAY,
        idempotency_key="r1",
    )  # fmt: skip
    world.svc.reverse_entry(
        journal_entry_id=entry_id(world.conn, refund), entry_date=DAY, idempotency_key="x"
    )
    world.svc.record_refund(
        dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=1000, tx_date=DAY,
        idempotency_key="r2",
    )  # fmt: skip
    assert class_total(world.conn, "EXPENSE") == 0


def test_reversed_expense_cannot_be_refunded_or_settled(world: World) -> None:
    tx, split_ids = split_expense(world)
    world.svc.reverse_entry(journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="x")
    with pytest.raises(ValueError, match="not a refundable"):
        world.svc.record_refund(
            dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=1, tx_date=DAY,
            idempotency_key="r",
        )  # fmt: skip
    with pytest.raises(ValueError, match="not open"):
        settle(world, split_ids[0], 1, "s")


# --------------------------------------------------------------------- chart


def test_create_category_makes_backing_ledger_account(world: World) -> None:
    row = world.conn.execute(
        "SELECT a.account_class, a.account_subtype FROM categories c JOIN accounts a "
        "ON a.id = c.ledger_account_id WHERE c.id = ?",
        (world.dining,),
    ).fetchone()
    assert tuple(row) == ("EXPENSE", "SYSTEM_CATEGORY")


def test_create_category_rejects_unbacked_types(world: World) -> None:
    before = world.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    with pytest.raises(ValueError):
        chart.create_category(world.conn, name="X", category_type="TRANSFER")
    assert world.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == before


def test_create_category_failure_leaves_no_orphan_account(world: World) -> None:
    before = world.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        chart.create_category(world.conn, name="X", category_type="EXPENSE", default_tax_section="BOGUS")
    assert world.conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == before


# ------------------------------------------------------- review round 1 additions


def other_category(w: World, name: str = "Travel") -> tuple[str, str]:
    return chart.create_category(w.conn, name=name, category_type="EXPENSE")


def test_income_cannot_be_refunded(world: World) -> None:
    income = world.svc.record_income(
        dest_account_id=world.bank_a,
        category_id=world.salary,
        amount_minor=1000,
        tx_date=DAY,
        idempotency_key="i",
    )
    with pytest.raises(ValueError, match="not a refundable expense"):
        world.svc.record_refund(
            dest_account_id=world.bank_a,
            original_transaction_id=income,
            amount_minor=100,
            tx_date=DAY,
            idempotency_key="r",
        )
    assert class_total(world.conn, "INCOME") == -1000


def test_idempotency_key_reused_with_different_arguments_conflicts(world: World) -> None:
    w = world
    first = expense(w, "k", 100)
    before = counts(w.conn)
    with pytest.raises(IdempotencyConflictError, match="different arguments"):
        expense(w, "k", 99999)
    with pytest.raises(IdempotencyConflictError):
        w.svc.record_income(
            dest_account_id=w.bank_a, category_id=w.salary, amount_minor=5, tx_date=DAY, idempotency_key="k"
        )
    with pytest.raises(IdempotencyConflictError):
        expense(w, "k", 100, account=w.bank_b)
    assert expense(w, "k", 100) == first
    assert counts(w.conn) == before
    assert issubclass(IdempotencyConflictError, ValueError)


def test_idempotency_conflicts_for_every_other_method(world: World) -> None:
    w = world
    open_args = {"account_id": w.bank_a, "entry_date": DAY, "idempotency_key": "o"}
    w.svc.record_opening_balance(amount_minor=500, **open_args)
    with pytest.raises(IdempotencyConflictError):
        w.svc.record_opening_balance(amount_minor=501, **open_args)
    kwargs = {"from_account_id": w.bank_a, "to_account_id": w.bank_b, "tx_date": DAY, "idempotency_key": "t"}
    w.svc.record_transfer(amount_minor=10, **kwargs)
    with pytest.raises(IdempotencyConflictError):
        w.svc.record_transfer(amount_minor=11, **kwargs)
    base = expense(w, "base", 1000)
    refund = {"dest_account_id": w.bank_a, "original_transaction_id": base, "tx_date": DAY}
    w.svc.record_refund(amount_minor=100, idempotency_key="rf", **refund)
    with pytest.raises(IdempotencyConflictError):
        w.svc.record_refund(amount_minor=200, idempotency_key="rf", **refund)
    _, split_ids = split_expense(w)
    settle(w, split_ids[0], 100, "st")
    with pytest.raises(IdempotencyConflictError):
        settle(w, split_ids[0], 200, "st")
    other = entry_id(w.conn, expense(w, "other", 7))
    to_reverse = expense(w, "to-reverse", 9)
    w.svc.reverse_entry(journal_entry_id=entry_id(w.conn, to_reverse), entry_date=DAY, idempotency_key="rv")
    with pytest.raises(IdempotencyConflictError):
        w.svc.reverse_entry(journal_entry_id=other, entry_date=DAY, idempotency_key="rv")
    assert w.svc.verify_integrity().is_clean


def test_recategorize_idempotency_and_conflict(world: World) -> None:
    w = world
    travel, _ = other_category(w)
    tx = expense(w, "e", 1000)
    w.svc.recategorize(tx, travel, "rc")
    before = counts(w.conn)
    assert w.svc.recategorize(tx, travel, "rc") == tx
    assert counts(w.conn) == before
    third, _ = other_category(w, "Fuel")
    with pytest.raises(IdempotencyConflictError):
        w.svc.recategorize(tx, third, "rc")


def test_inactive_account_rejected(world: World) -> None:
    world.conn.execute("UPDATE accounts SET is_active = 0 WHERE id = ?", (world.bank_a,))
    with pytest.raises(ValueError, match="Account is inactive"):
        expense(world, "e")
    with pytest.raises(ValueError, match="Account is inactive"):
        world.svc.record_transfer(
            from_account_id=world.bank_b,
            to_account_id=world.bank_a,
            amount_minor=1,
            tx_date=DAY,
            idempotency_key="t",
        )
    assert counts(world.conn) == dict.fromkeys(TABLES, 0)


def test_replay_still_works_after_account_deactivated(world: World) -> None:
    first = expense(world, "e")
    world.conn.execute("UPDATE accounts SET is_active = 0 WHERE id = ?", (world.bank_a,))
    assert expense(world, "e") == first


def test_amount_upper_bound(world: World) -> None:
    with pytest.raises(ValueError, match="must not exceed"):
        expense(world, "e", MAX_AMOUNT_MINOR + 1)
    with pytest.raises(ValueError, match="must not exceed"):
        world.svc.record_opening_balance(
            account_id=world.bank_a,
            amount_minor=-(MAX_AMOUNT_MINOR + 1),
            entry_date=DAY,
            idempotency_key="o",
        )
    with pytest.raises(ValueError, match="must not exceed"):
        expense(world, "e", 10, splits=[SplitShareSpec("A", None, MAX_AMOUNT_MINOR + 1)])
    for key in ("i1", "i2"):
        world.svc.record_income(
            dest_account_id=world.bank_a,
            category_id=world.salary,
            amount_minor=MAX_AMOUNT_MINOR,
            tx_date=DAY,
            idempotency_key=key,
        )
    assert world.svc.verify_integrity().is_clean


def test_cached_balance_overflow_rolls_back(world: World) -> None:
    world.conn.execute(
        "UPDATE accounts SET current_balance_minor = ? WHERE id = ?", (2**63 - 1 - 5, world.bank_a)
    )
    before = counts(world.conn)
    with pytest.raises(ValueError, match="supported range"):
        world.svc.record_income(
            dest_account_id=world.bank_a,
            category_id=world.salary,
            amount_minor=10,
            tx_date=DAY,
            idempotency_key="i",
        )
    assert counts(world.conn) == before
    ledger_balance = world.conn.execute(
        "SELECT current_balance_minor FROM accounts WHERE id = ?", (world.salary_ledger,)
    ).fetchone()[0]
    assert ledger_balance == 0


def test_reversal_rows_are_both_superseded(world: World) -> None:
    tx = expense(world, "e")
    entry = entry_id(world.conn, tx)
    rev = world.svc.reverse_entry(journal_entry_id=entry, entry_date=DAY, idempotency_key="x")
    rows = world.conn.execute(
        "SELECT review_status FROM transactions WHERE id IN (?, ?)", (tx, rev)
    ).fetchall()
    assert [r[0] for r in rows] == ["SUPERSEDED", "SUPERSEDED"]
    live = world.conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE review_status != 'SUPERSEDED'"
    ).fetchone()[0]
    assert live == 0


def category_balances(w: World) -> dict[str, int]:
    return {
        r[0]: r[1]
        for r in w.conn.execute(
            "SELECT id, current_balance_minor FROM accounts WHERE account_subtype = 'SYSTEM_CATEGORY'"
        )
    }


def test_reverse_after_recategorizing_twice_zeroes_every_category(world: World) -> None:
    travel, _ = other_category(world)
    fuel, _ = other_category(world, "Fuel")
    tx, _ = split_expense(world)
    world.svc.recategorize(tx, travel, "rc1")
    world.svc.recategorize(tx, fuel, "rc2")
    entry = entry_id(world.conn, tx)
    world.svc.reverse_entry(journal_entry_id=entry, entry_date=DAY, idempotency_key="x")
    assert set(category_balances(world).values()) == {0}
    assert world.svc.account_balance(world.bank_a) == 0
    assert world.svc.verify_integrity().is_clean


def test_reverse_after_recategorizing_income(world: World) -> None:
    bonus, _ = chart.create_category(world.conn, name="Bonus", category_type="INCOME")
    tx = world.svc.record_income(
        dest_account_id=world.bank_a,
        category_id=world.salary,
        amount_minor=700,
        tx_date=DAY,
        idempotency_key="i",
    )
    world.svc.recategorize(tx, bonus, "rc")
    world.svc.reverse_entry(journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="x")
    assert set(category_balances(world).values()) == {0}
    assert world.svc.verify_integrity().is_clean


def test_partial_settlement_blocks_reversal(world: World) -> None:
    tx, split_ids = split_expense(world)
    settle(world, split_ids[0], 15000, "s1")
    status = world.conn.execute(
        "SELECT status FROM reimbursable_splits WHERE id = ?", (split_ids[0],)
    ).fetchone()[0]
    assert status == "PARTIAL"
    with pytest.raises(ValueError, match="settled"):
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="x"
        )
    assert world.svc.verify_integrity().is_clean


def test_failure_inside_caller_transaction_leaves_no_draft_or_stale_balance(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("forced")

    monkeypatch.setattr(LedgerService, "_insert_transaction", boom)
    with transaction(world.conn):
        with pytest.raises(RuntimeError):
            expense(world, "k", 5000, splits=[SplitShareSpec("A", None, 100)])
        monkeypatch.undo()
        expense(world, "ok", 300)  # the caller carries on and commits
    drafts = world.conn.execute("SELECT COUNT(*) FROM journal_entries WHERE status = 'DRAFT'").fetchone()[0]
    assert drafts == 0
    assert world.conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] == 1
    assert world.svc.account_balance(world.bank_a) == -300
    assert world.svc.verify_integrity().is_clean


def test_replay_after_recategorize_is_not_a_conflict(world: World) -> None:
    travel, _ = other_category(world)
    tx = expense(world, "e", 1000)
    world.svc.recategorize(tx, travel, "rc")
    before = counts(world.conn)
    assert expense(world, "e", 1000) == tx
    assert counts(world.conn) == before
    other, _ = other_category(world, "Fuel")
    with pytest.raises(IdempotencyConflictError):
        world.svc.record_expense(
            source_account_id=world.bank_a,
            category_id=other,
            amount_minor=1000,
            tx_date=DAY,
            idempotency_key="e",
        )


def test_opening_balance_direction_is_statement_view_and_idempotent(world: World) -> None:
    args = {"entry_date": DAY}
    pos = world.svc.record_opening_balance(
        account_id=world.bank_a, amount_minor=500, idempotency_key="op", **args
    )
    neg = world.svc.record_opening_balance(
        account_id=world.card, amount_minor=-300, idempotency_key="on", **args
    )
    directions = {
        r[0]: r[1]
        for r in world.conn.execute("SELECT id, direction FROM transactions WHERE id IN (?, ?)", (pos, neg))
    }
    assert directions == {pos: "CREDIT", neg: "DEBIT"}
    assert world.svc.account_balance(world.bank_a) == 500
    assert world.svc.account_balance(world.card) == -300
    before = counts(world.conn)
    assert (
        world.svc.record_opening_balance(
            account_id=world.bank_a, amount_minor=500, idempotency_key="op", **args
        )
        == pos
    )
    assert (
        world.svc.record_opening_balance(
            account_id=world.card, amount_minor=-300, idempotency_key="on", **args
        )
        == neg
    )
    assert counts(world.conn) == before
    with pytest.raises(IdempotencyConflictError):
        world.svc.record_opening_balance(
            account_id=world.card, amount_minor=300, idempotency_key="on", **args
        )
    rev = world.svc.reverse_entry(
        journal_entry_id=entry_id(world.conn, pos), entry_date=DAY, idempotency_key="rv"
    )
    assert (
        world.conn.execute("SELECT direction FROM transactions WHERE id = ?", (rev,)).fetchone()[0] == "DEBIT"
    )
    assert world.svc.verify_integrity().is_clean


# ------------------------------------------------------------- split editing


def balances(conn: sqlite3.Connection) -> dict[str, int]:
    return {r[0]: r[1] for r in conn.execute("SELECT id, current_balance_minor FROM accounts")}


def split_rows(conn: sqlite3.Connection, tx_id: str) -> list[tuple[str, int]]:
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT counterparty_name, owed_amount_minor FROM reimbursable_splits "
            "WHERE transaction_id = ? ORDER BY counterparty_name",
            (tx_id,),
        )
    ]


def one_split(name: str, owed: int) -> list[SplitShareSpec]:
    return [SplitShareSpec(name, None, owed)]


def test_replace_splits_adds_splits_to_unsplit_expense(world: World) -> None:
    tx = expense(world, "plain", 100000)
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    assert world.svc.account_balance(world.dining_ledger) == 70000
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 30000
    assert world.svc.account_balance(world.bank_a) == -100000
    assert split_rows(world.conn, tx) == [("Asha", 30000)]
    assert (
        world.conn.execute("SELECT user_share_minor FROM transactions WHERE id = ?", (tx,)).fetchone()[0]
        == 70000
    )
    assert world.svc.verify_integrity().is_clean


def test_replace_splits_changes_split_amount(world: World) -> None:
    tx, _ = split_expense(world)
    world.svc.replace_splits(tx, one_split("Asha", 50000), "edit")
    assert world.svc.account_balance(world.dining_ledger) == 70000
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 50000
    assert split_rows(world.conn, tx) == [("Asha", 50000)]
    assert world.svc.verify_integrity().is_clean


def test_replace_splits_with_empty_list_removes_all_splits(world: World) -> None:
    tx, _ = split_expense(world)
    world.svc.replace_splits(tx, [], "edit")
    assert world.svc.account_balance(world.dining_ledger) == 120000
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 0
    assert split_rows(world.conn, tx) == []
    assert world.svc.verify_integrity().is_clean


def test_replace_splits_equal_to_total_leaves_no_user_share(world: World) -> None:
    tx = expense(world, "plain", 100000)
    world.svc.replace_splits(tx, one_split("Asha", 100000), "edit")
    assert world.svc.account_balance(world.dining_ledger) == 0
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 100000
    assert (
        world.conn.execute("SELECT user_share_minor FROM transactions WHERE id = ?", (tx,)).fetchone()[0] == 0
    )
    assert world.svc.verify_integrity().is_clean


def test_replace_splits_same_total_different_people_posts_no_entry(world: World) -> None:
    tx, _ = split_expense(world)
    before = counts(world.conn)
    world.svc.replace_splits(tx, [SplitShareSpec("Meera", None, 80000)], "edit")
    journal_counts = {k: v for k, v in counts(world.conn).items() if k != "reimbursable_splits"}
    assert journal_counts == {k: v for k, v in before.items() if k != "reimbursable_splits"}
    assert split_rows(world.conn, tx) == [("Meera", 80000)]
    assert world.svc.account_balance(world.dining_ledger) == 40000
    assert world.svc.verify_integrity().is_clean


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("unknown", "Unknown transaction."),
        ("income", "Only expenses can be split."),
        ("transfer", "Only expenses can be split."),
        ("reversed", "A reversed transaction cannot be split."),
        ("refunded", "Reverse the refunds of this transaction first."),
        ("settled", "Someone who has already paid you back cannot be removed."),
        ("over_total", "Reimbursable split sum cannot exceed the total amount."),
        ("unknown_id", "Unknown split."),
        ("other_transaction_id", "Unknown split."),
        ("duplicate_id", "Each split can be listed only once."),
        ("below_settled", "The amount owed cannot be less than what was already paid back."),
    ],
)
def test_replace_splits_rejections_change_nothing(world: World, case: str, message: str) -> None:
    tx, split_ids = split_expense(world)
    splits = one_split("Asha", 10000)
    if case == "unknown":
        tx = "missing"
    elif case == "income":
        tx = world.svc.record_income(
            dest_account_id=world.bank_a, category_id=world.salary, amount_minor=700, tx_date=DAY,
            idempotency_key="inc",
        )  # fmt: skip
    elif case == "transfer":
        tx = world.svc.record_transfer(
            from_account_id=world.bank_a, to_account_id=world.bank_b, amount_minor=700, tx_date=DAY,
            idempotency_key="xfer",
        )  # fmt: skip
    elif case == "reversed":
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="r"
        )
    elif case == "refunded":
        world.svc.record_refund(
            dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=1000, tx_date=DAY,
            idempotency_key="ref",
        )  # fmt: skip
    elif case == "settled":
        settle(world, split_ids[0], 10000, "settle")
    elif case == "over_total":
        splits = one_split("Asha", 120001)
    elif case == "unknown_id":
        splits = [SplitShareSpec("Asha", None, 10000, "missing")]
    elif case == "other_transaction_id":
        other = expense(world, "other", 50000, splits=one_split("Meera", 10000))
        other_split = world.conn.execute(
            "SELECT id FROM reimbursable_splits WHERE transaction_id = ?", (other,)
        ).fetchone()[0]
        splits = [SplitShareSpec("Asha", None, 10000, other_split)]
    elif case == "duplicate_id":
        splits = [SplitShareSpec("Asha", None, 10000, split_ids[0])] * 2
    elif case == "below_settled":
        settle(world, split_ids[0], 15000, "settle")
        splits = [
            SplitShareSpec("Asha", None, 14999, split_ids[0]),
            SplitShareSpec("Ravi", None, 40000, split_ids[1]),
        ]
    before = (
        counts(world.conn),
        balances(world.conn),
        split_rows(world.conn, tx) if case != "unknown" else [],
    )
    with pytest.raises(ValueError, match=message):
        world.svc.replace_splits(tx, splits, "edit")
    after = (
        counts(world.conn),
        balances(world.conn),
        split_rows(world.conn, tx) if case != "unknown" else [],
    )
    assert after == before
    assert world.svc.verify_integrity().is_clean


def test_replace_splits_after_recategorize_uses_new_category(world: World) -> None:
    travel, travel_ledger = other_category(world)
    tx = expense(world, "plain", 100000)
    world.svc.recategorize(tx, travel, "rc")
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    assert world.svc.account_balance(travel_ledger) == 70000
    assert world.svc.account_balance(world.dining_ledger) == 0
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 30000
    assert world.svc.verify_integrity().is_clean


@pytest.mark.parametrize(
    "steps",
    [
        [one_split("Asha", 30000), one_split("Asha", 50000)],
        [one_split("Asha", 30000), []],
        [[], [SplitShareSpec("Asha", None, 30000), SplitShareSpec("Ravi", None, 20000)]],
        [one_split("Asha", 100000)],
    ],
)
def test_reverse_after_split_edits_returns_every_balance_to_start(world: World, steps: list) -> None:
    before = balances(world.conn)
    tx = expense(world, "plain", 100000)
    for number, specs in enumerate(steps):
        world.svc.replace_splits(tx, specs, f"edit{number}")
    world.svc.reverse_entry(journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="rev")
    assert balances(world.conn) == before
    assert world.svc.verify_integrity().is_clean


def test_retrying_original_expense_after_split_edit_returns_same_id(world: World) -> None:
    specs = one_split("Asha", 40000)
    tx = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000, tx_date=DAY,
        idempotency_key="orig", splits=specs,
    )  # fmt: skip
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    before = counts(world.conn)
    replay = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000, tx_date=DAY,
        idempotency_key="orig", splits=specs,
    )  # fmt: skip
    assert replay == tx
    assert counts(world.conn) == before
    assert world.svc.verify_integrity().is_clean


def test_retrying_original_expense_with_different_splits_conflicts_after_edit(world: World) -> None:
    tx = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000, tx_date=DAY,
        idempotency_key="orig", splits=one_split("Asha", 40000),
    )  # fmt: skip
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    with pytest.raises(IdempotencyConflictError):
        world.svc.record_expense(
            source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000, tx_date=DAY,
            idempotency_key="orig", splits=one_split("Asha", 30000),
        )  # fmt: skip


def expense_total(conn: sqlite3.Connection, first: date, last: date) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
        "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
        "WHERE e.status = 'POSTED' AND a.account_class = 'EXPENSE' AND e.entry_date BETWEEN ? AND ?",
        (first.isoformat(), last.isoformat()),
    ).fetchone()[0]


def test_split_edit_posts_adjustment_dated_with_the_expense(world: World) -> None:
    tx = expense(world, "plain", 100000)
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    adjustment_date = world.conn.execute(
        "SELECT entry_date FROM journal_entries WHERE idempotency_key = 'edit'"
    ).fetchone()[0]
    assert adjustment_date == DAY.isoformat()


def test_january_expense_split_in_march_then_reversed_in_january_zeroes_both_months(world: World) -> None:
    january, march = date(2026, 1, 15), date(2026, 3, 10)
    tx = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000,
        tx_date=january, idempotency_key="jan",
    )  # fmt: skip
    world.svc.replace_splits(tx, one_split("Asha", 30000), "march-edit")
    assert expense_total(world.conn, january, january) == 70000
    assert expense_total(world.conn, march, march) == 0
    world.svc.reverse_entry(
        journal_entry_id=entry_id(world.conn, tx), entry_date=january, idempotency_key="rev"
    )
    assert expense_total(world.conn, january, january) == 0
    assert expense_total(world.conn, march, march) == 0
    assert world.svc.verify_integrity().is_clean


def test_split_edit_is_the_adjustment_link_for_merchant_totals(world: World) -> None:
    tx = expense(world, "plain", 100000)
    world.conn.execute(
        "UPDATE transactions SET merchant_id = ? WHERE id = ?",
        (_insert_merchant(world.conn, "Cafe"), tx),
    )
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    rows = world.conn.execute(_MERCHANT_TOTALS_SQL, (DAY.isoformat(), DAY.isoformat(), 10)).fetchall()
    assert [(r["merchant"], r["spent_minor"]) for r in rows] == [("Cafe", 70000)]
    assert world.svc.verify_integrity().is_clean


def _insert_merchant(conn: sqlite3.Connection, name: str) -> str:
    merchant_id = str(uuid.uuid4())
    conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id


def test_migration_0009_keeps_existing_adjustments_unlinked(tmp_path: Path) -> None:
    old_migrations = tmp_path / "old"
    old_migrations.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= "0008":
            shutil.copy(path, old_migrations / path.name)
    conn = connect(tmp_path / "migrated.db")
    apply_migrations(conn, old_migrations)
    seed.seed_system_accounts(conn)
    bank = chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")
    dining, ledger = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    LedgerService(conn).record_expense(
        source_account_id=bank, category_id=dining, amount_minor=100000, tx_date=DAY, idempotency_key="e"
    )
    # An adjustment as the pre-0009 code posted it: a balanced STANDARD entry with no transaction row.
    adjustment = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO journal_entries (id, entry_date, entry_type, idempotency_key) "
        "VALUES (?, ?, 'STANDARD', 'old-adjustment')",
        (adjustment, DAY.isoformat()),
    )
    for account, amount in ((ledger, 30000), (seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID, -30000)):
        conn.execute(
            "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor, memo) "
            "VALUES (?, ?, ?, ?, 'Split changed')",
            (str(uuid.uuid4()), adjustment, account, amount),
        )
        conn.execute(
            "UPDATE accounts SET current_balance_minor = current_balance_minor + ? WHERE id = ?",
            (amount, account),
        )
    conn.execute("UPDATE journal_entries SET status = 'POSTED' WHERE id = ?", (adjustment,))
    conn.commit()

    assert apply_migrations(conn)[0] == "0009_adjustment_link"
    linked = conn.execute(
        "SELECT adjusts_transaction_id FROM journal_entries WHERE id = ?", (adjustment,)
    ).fetchone()[0]
    assert linked is None
    assert LedgerService(conn).verify_integrity().is_clean
    conn.close()


def category_totals_by_month(conn: sqlite3.Connection) -> dict[tuple[str, str], int]:
    return {
        (r[0], r[1]): r[2]
        for r in conn.execute(
            "SELECT substr(e.entry_date, 1, 7), a.name, SUM(l.signed_amount_minor) FROM journal_lines l "
            "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
            "WHERE e.status = 'POSTED' AND a.account_subtype = 'SYSTEM_CATEGORY' "
            "GROUP BY substr(e.entry_date, 1, 7), a.name HAVING SUM(l.signed_amount_minor) != 0"
        )
    }


def insert_linked_adjustment(
    conn: sqlite3.Connection,
    transaction_id: str,
    entry_date: date,
    key: str,
    lines: list[tuple[str, int, str]],
) -> str:
    """A posted adjustment linked to a transaction, written by SQL as an older category edit would be."""
    entry = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO journal_entries (id, entry_date, entry_type, idempotency_key, adjusts_transaction_id) "
        "VALUES (?, ?, 'STANDARD', ?, ?)",
        (entry, entry_date.isoformat(), key, transaction_id),
    )
    for account, amount, memo in lines:
        conn.execute(
            "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor, memo) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), entry, account, amount, memo),
        )
        conn.execute(
            "UPDATE accounts SET current_balance_minor = current_balance_minor + ? WHERE id = ?",
            (amount, account),
        )
    conn.execute("UPDATE journal_entries SET status = 'POSTED' WHERE id = ?", (entry,))
    return entry


def test_category_edit_on_an_earlier_expense_is_dated_with_the_expense(world: World) -> None:
    january = date(2026, 1, 15)
    travel, _ = other_category(world)
    tx = world.svc.record_expense(
        source_account_id=world.bank_a, category_id=world.dining, amount_minor=100000,
        tx_date=january, idempotency_key="jan",
    )  # fmt: skip
    world.svc.recategorize(tx, travel, "rc")
    entry_date = world.conn.execute(
        "SELECT entry_date FROM journal_entries WHERE idempotency_key = 'rc'"
    ).fetchone()[0]
    assert entry_date == january.isoformat()
    assert category_totals_by_month(world.conn) == {("2026-01", "Travel"): 100000}
    assert world.svc.verify_integrity().is_clean


def test_split_edit_after_an_older_later_dated_category_edit_stays_non_negative(world: World) -> None:
    january, march = date(2026, 1, 15), date(2026, 3, 10)
    travel, travel_ledger = other_category(world)
    tx = expense(world, "jan", 100000)
    world.conn.execute("UPDATE transactions SET transaction_date = ? WHERE id = ?", (january.isoformat(), tx))
    insert_linked_adjustment(
        world.conn, tx, march, f"recategorize:{tx}:1",
        [(world.dining_ledger, -100000, "Recategorized from"), (travel_ledger, 100000, "Recategorized to")],
    )  # fmt: skip
    world.conn.execute(
        "UPDATE transactions SET category_id = ?, counterparty_account_id = ? WHERE id = ?",
        (travel, travel_ledger, tx),
    )
    world.svc.replace_splits(tx, one_split("Asha", 30000), "split")
    split_date = world.conn.execute(
        "SELECT entry_date FROM journal_entries WHERE idempotency_key = 'split'"
    ).fetchone()[0]
    assert split_date == march.isoformat()
    totals = category_totals_by_month(world.conn)
    assert ("2026-01", "Travel") not in totals
    assert totals[("2026-03", "Travel")] == 70000
    assert world.svc.verify_integrity().is_clean


def test_changing_or_clearing_the_adjustment_link_of_a_posted_entry_is_refused(world: World) -> None:
    travel, _ = other_category(world)
    tx = expense(world, "e", 1000)
    other_tx = expense(world, "other", 1000)
    world.svc.recategorize(tx, travel, "rc")
    entry = world.conn.execute("SELECT id FROM journal_entries WHERE idempotency_key = 'rc'").fetchone()[0]
    for value in (None, other_tx):
        with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY_ERROR"):
            world.conn.execute(
                "UPDATE journal_entries SET adjusts_transaction_id = ? WHERE id = ?", (value, entry)
            )


def test_provisional_entry_still_becomes_committed(world: World) -> None:
    tx = expense(world, "prov", 1000, is_provisional=True)
    entry = entry_id(world.conn, tx)
    world.conn.execute("UPDATE journal_entries SET is_provisional = 0 WHERE id = ?", (entry,))
    row = world.conn.execute("SELECT is_provisional FROM journal_entries WHERE id = ?", (entry,)).fetchone()
    assert row[0] == 0


def test_migration_0009_links_existing_category_edits_only(tmp_path: Path) -> None:
    old_migrations = tmp_path / "old"
    old_migrations.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= "0008":
            shutil.copy(path, old_migrations / path.name)
    conn = connect(tmp_path / "linked.db")
    apply_migrations(conn, old_migrations)
    seed.seed_system_accounts(conn)
    bank = chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")
    dining, ledger = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    tx = LedgerService(conn).record_expense(
        source_account_id=bank, category_id=dining, amount_minor=100000, tx_date=DAY, idempotency_key="e"
    )
    category_edit = f"recategorize:{tx}:1"
    unknown_edit = f"recategorize:{uuid.uuid4()}:1"
    for key in (category_edit, unknown_edit, "old-adjustment"):
        entry = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO journal_entries (id, entry_date, entry_type, idempotency_key) "
            "VALUES (?, ?, 'STANDARD', ?)",
            (entry, DAY.isoformat(), key),
        )
        for account, amount in ((ledger, 30000), (seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID, -30000)):
            conn.execute(
                "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor, memo) "
                "VALUES (?, ?, ?, ?, 'Split changed')",
                (str(uuid.uuid4()), entry, account, amount),
            )
            conn.execute(
                "UPDATE accounts SET current_balance_minor = current_balance_minor + ? WHERE id = ?",
                (amount, account),
            )
        conn.execute("UPDATE journal_entries SET status = 'POSTED' WHERE id = ?", (entry,))
    conn.commit()

    assert apply_migrations(conn)[0] == "0009_adjustment_link"
    linked = dict(
        conn.execute(
            "SELECT idempotency_key, adjusts_transaction_id FROM journal_entries "
            "WHERE idempotency_key IN (?, ?, ?)",
            (category_edit, unknown_edit, "old-adjustment"),
        ).fetchall()
    )
    assert linked == {category_edit: tx, unknown_edit: None, "old-adjustment": None}
    assert LedgerService(conn).verify_integrity().is_clean
    conn.close()


# ------------------------------------------------------------- split retry identity


def _split_retry(
    w: World, key: str, specs: list[SplitShareSpec], amount: int = 100000, category: str | None = None
) -> str:
    return w.svc.record_expense(
        source_account_id=w.bank_a, category_id=category or w.dining, amount_minor=amount,
        tx_date=DAY, idempotency_key=key, splits=specs,
    )  # fmt: skip


def _original_splits() -> list[SplitShareSpec]:
    return [SplitShareSpec("Asha", "asha@upi", 40000), SplitShareSpec("Ravi", None, 40000)]


def _assert_split_retry_conflicts(
    w: World, specs: list[SplitShareSpec], amount: int = 100000, category: str | None = None
) -> None:
    before = counts(w.conn)
    with pytest.raises(IdempotencyConflictError):
        _split_retry(w, "orig", specs, amount, category)
    assert counts(w.conn) == before


def test_split_retry_with_same_splits_replays_same_id(world: World) -> None:
    tx = _split_retry(world, "orig", _original_splits())
    before = counts(world.conn)
    assert _split_retry(world, "orig", _original_splits()) == tx
    assert counts(world.conn) == before


def test_split_retry_with_splits_in_other_order_replays_same_id(world: World) -> None:
    tx = _split_retry(world, "orig", _original_splits())
    before = counts(world.conn)
    assert _split_retry(world, "orig", list(reversed(_original_splits()))) == tx
    assert counts(world.conn) == before


def test_split_retry_with_a_repeated_name_and_one_missing_vpa_replays_same_id(world: World) -> None:
    specs = [SplitShareSpec("Asha", None, 40000), SplitShareSpec("Asha", "asha@upi", 40000)]
    tx = _split_retry(world, "orig", specs)
    before = counts(world.conn)
    assert _split_retry(world, "orig", list(reversed(specs))) == tx
    assert counts(world.conn) == before


def test_split_retry_with_same_total_and_different_person_conflicts(world: World) -> None:
    _split_retry(world, "orig", _original_splits())
    _assert_split_retry_conflicts(
        world, [SplitShareSpec("Asha", "asha@upi", 40000), SplitShareSpec("Mira", None, 40000)]
    )


def test_split_retry_with_same_person_and_different_vpa_conflicts(world: World) -> None:
    _split_retry(world, "orig", _original_splits())
    _assert_split_retry_conflicts(
        world, [SplitShareSpec("Asha", "asha@bank", 40000), SplitShareSpec("Ravi", None, 40000)]
    )


def test_split_retry_with_same_total_divided_differently_conflicts(world: World) -> None:
    _split_retry(world, "orig", _original_splits())
    _assert_split_retry_conflicts(
        world, [SplitShareSpec("Asha", "asha@upi", 30000), SplitShareSpec("Ravi", None, 50000)]
    )


def test_split_retry_equal_to_full_amount_with_other_category_conflicts(world: World) -> None:
    travel, _ = other_category(world)
    _split_retry(world, "orig", one_split("Asha", 100000))
    _assert_split_retry_conflicts(world, one_split("Asha", 100000), category=travel)


def test_split_retry_after_replace_splits_replays_same_id(world: World) -> None:
    tx = _split_retry(world, "orig", _original_splits())
    world.svc.replace_splits(tx, one_split("Asha", 30000), "edit")
    before = counts(world.conn)
    assert _split_retry(world, "orig", _original_splits()) == tx
    assert counts(world.conn) == before


def test_split_retry_after_recategorize_replays_same_id(world: World) -> None:
    travel, _ = other_category(world)
    tx = _split_retry(world, "orig", one_split("Asha", 100000))
    world.svc.recategorize(tx, travel, "rc")
    before = counts(world.conn)
    assert _split_retry(world, "orig", one_split("Asha", 100000)) == tx
    assert counts(world.conn) == before


def test_split_retry_replays_entry_without_stored_hash(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    real_hash = ledger_service._split_request_hash
    calls: list[str] = []

    def hash_missing_on_first_call(category_id: str, specs: tuple[SplitShareSpec, ...]) -> str | None:
        calls.append(category_id)
        return None if len(calls) == 1 else real_hash(category_id, specs)

    monkeypatch.setattr(ledger_service, "_split_request_hash", hash_missing_on_first_call)
    tx = _split_retry(world, "orig", _original_splits())
    stored = world.conn.execute(
        "SELECT split_request_hash FROM journal_entries WHERE id = ?", (entry_id(world.conn, tx),)
    ).fetchone()[0]
    assert stored is None
    before = counts(world.conn)
    assert _split_retry(world, "orig", one_split("Mira", 80000)) == tx
    assert counts(world.conn) == before


# ------------------------------------------------ editing splits in place


def split_state(conn: sqlite3.Connection, split_id: str) -> tuple:
    return tuple(
        conn.execute(
            "SELECT owed_amount_minor, settled_amount_minor, status, settlement_transaction_id, created_at "
            "FROM reimbursable_splits WHERE id = ?",
            (split_id,),
        ).fetchone()
    )


def split_ids_by_name(conn: sqlite3.Connection, tx_id: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT counterparty_name, id FROM reimbursable_splits WHERE transaction_id = ?", (tx_id,)
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def test_edit_other_split_after_repayment_keeps_the_repaid_row(world: World) -> None:
    tx, (asha, ravi) = split_expense(world)
    settle(world, asha, 15000, "repay")
    repaid_before = split_state(world.conn, asha)
    world.svc.replace_splits(
        tx,
        [SplitShareSpec("Asha", "asha@upi", 40000, asha), SplitShareSpec("Ravi", None, 30000, ravi)],
        "edit",
    )
    assert split_state(world.conn, asha) == repaid_before
    assert split_state(world.conn, ravi)[:3] == (30000, 0, "OPEN")
    assert world.svc.account_balance(world.dining_ledger) == 50000
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 55000
    assert world.svc.verify_integrity().is_clean


def test_lowering_partly_repaid_owed_to_the_settled_amount_marks_it_settled(world: World) -> None:
    tx, (asha, ravi) = split_expense(world)
    settle(world, asha, 15000, "repay")
    world.svc.replace_splits(
        tx,
        [SplitShareSpec("Asha", "asha@upi", 15000, asha), SplitShareSpec("Ravi", None, 40000, ravi)],
        "edit",
    )
    assert split_state(world.conn, asha)[:3] == (15000, 15000, "SETTLED")
    with pytest.raises(ValueError, match="not open for settlement"):
        settle(world, asha, 1, "more")
    assert world.svc.verify_integrity().is_clean


def test_raising_settled_owed_makes_it_partial_then_the_rest_settles(world: World) -> None:
    tx, (asha, ravi) = split_expense(world)
    settle(world, asha, 40000, "repay")
    world.svc.replace_splits(
        tx,
        [SplitShareSpec("Asha", "asha@upi", 50000, asha), SplitShareSpec("Ravi", None, 40000, ravi)],
        "edit",
    )
    assert split_state(world.conn, asha)[:3] == (50000, 40000, "PARTIAL")
    settle(world, asha, 10000, "rest")
    assert split_state(world.conn, asha)[:3] == (50000, 50000, "SETTLED")
    assert world.svc.verify_integrity().is_clean


def test_unchanged_rows_keep_their_ids_when_a_person_is_added(world: World) -> None:
    tx, (asha, ravi) = split_expense(world)
    world.svc.replace_splits(
        tx,
        [
            SplitShareSpec("Asha", "asha@upi", 40000, asha),
            SplitShareSpec("Ravi", None, 40000, ravi),
            SplitShareSpec("Meera", None, 10000),
        ],
        "edit",
    )
    ids = split_ids_by_name(world.conn, tx)
    assert (ids["Asha"], ids["Ravi"]) == (asha, ravi)
    assert len(ids) == 3
    assert world.svc.verify_integrity().is_clean


def test_repaid_expense_still_cannot_be_reversed_after_a_split_edit(world: World) -> None:
    tx, (asha, _ravi) = split_expense(world)
    settle(world, asha, 15000, "repay")
    world.svc.replace_splits(tx, [SplitShareSpec("Asha", "asha@upi", 15000, asha)], "edit")
    before = balances(world.conn)
    with pytest.raises(ValueError, match="cannot be reversed"):
        world.svc.reverse_entry(
            journal_entry_id=entry_id(world.conn, tx), entry_date=DAY, idempotency_key="r"
        )
    assert balances(world.conn) == before


def test_refund_after_a_repayment_and_a_split_edit_keeps_the_books_balanced(world: World) -> None:
    tx, (asha, _ravi) = split_expense(world)
    settle(world, asha, 15000, "repay")
    world.svc.replace_splits(tx, [SplitShareSpec("Asha", "asha@upi", 20000, asha)], "edit")
    world.svc.record_refund(
        dest_account_id=world.bank_a, original_transaction_id=tx, amount_minor=10000, tx_date=DAY,
        idempotency_key="ref",
    )  # fmt: skip
    assert world.svc.account_balance(world.dining_ledger) == 90000
    assert world.svc.account_balance(seed.PENDING_REIMBURSEMENTS_ACCOUNT_ID) == 5000
    with pytest.raises(ValueError, match="Reverse the refunds"):
        world.svc.replace_splits(tx, [SplitShareSpec("Asha", "asha@upi", 30000, asha)], "edit2")
    assert world.svc.verify_integrity().is_clean
