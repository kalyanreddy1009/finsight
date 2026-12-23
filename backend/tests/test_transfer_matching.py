"""Own-account transfer matching: scoring, assignment, staging, commit and idempotency."""

import time
import uuid
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.finance import chart
from app.finance.ledger_service import LedgerService, SplitShareSpec
from app.ingestion import transfer_scoring as ts
from app.ingestion.drift_guard import verify_layout
from app.ingestion.pipeline import get_review, ingest_statement, update_row
from app.ingestion.statement_commit import StatementOutOfOrderError, commit_statement
from app.ingestion.transfer_matching import find_reversal_target
from tests.ingestion_fakes import FakeParser, InMemoryDocumentStore, make_statement, upi

OPENING = 10_000_000  # paise


def day(n: int) -> date:
    return date(2026, 3, n)


@pytest.fixture
def store():
    return InMemoryDocumentStore()


# ------------------------------------------------------------------ helpers


def make_acct(conn, name, subtype="BANK_SAVINGS", masked=None):
    account_class = "LIABILITY" if subtype == "CREDIT_CARD" else "ASSET"
    account_id = chart.create_account(conn, name=name, account_class=account_class, account_subtype=subtype)
    if masked:
        conn.execute("UPDATE accounts SET account_number_masked = ? WHERE id = ?", (masked, account_id))
    return account_id


def stage(conn, store, account, rows, *, opening=OPENING, content=None, **kwargs):
    parsed = kwargs.pop("parsed", None) or make_statement(rows, opening=opening)
    return ingest_statement(
        conn,
        account_id=account,
        filename="stmt.csv",
        content=content or f"csv-{uuid.uuid4()}".encode(),
        statement_kind="CSV",
        parsers=[FakeParser(parsed)],
        document_store=store,
        verify_layout=verify_layout,
        **kwargs,
    )


def approve_pending(conn, statement_id):
    for row in get_review(conn, statement_id).rows:
        if row["row_status"] == "PENDING_REVIEW":
            update_row(conn, row["id"], row_status="USER_APPROVED")


def commit(conn, statement_id):
    approve_pending(conn, statement_id)
    return commit_statement(conn, statement_id, idempotency_key=f"k-{statement_id}")


def accept_suggestions(conn, statement_id):
    """The one-tap review: accept every suggested transfer that already names its target."""
    for row in get_review(conn, statement_id).rows:
        if row["transfer_status"] == "SUGGESTED" and row["transfer_account_id"]:
            update_row(conn, row["id"], transfer_decision="ACCEPT")


def rows_of(conn, statement_id):
    return get_review(conn, statement_id).rows


def totals(conn) -> tuple[int, int]:
    """(expense, income) in paise from the ledger lines of EXPENSE and INCOME accounts."""
    sums = dict(
        conn.execute(
            "SELECT a.account_class, COALESCE(SUM(l.signed_amount_minor), 0) FROM journal_lines l "
            "JOIN journal_entries e ON e.id = l.journal_entry_id JOIN accounts a ON a.id = l.account_id "
            "WHERE e.status = 'POSTED' AND a.account_class IN ('EXPENSE', 'INCOME') GROUP BY a.account_class"
        ).fetchall()
    )
    return sums.get("EXPENSE", 0), -sums.get("INCOME", 0)


def assert_clean(conn):
    report = LedgerService(conn).verify_integrity()
    assert report.is_clean, report


def entry_count(conn, entry_type):
    return conn.execute(
        "SELECT COUNT(*) FROM journal_entries WHERE entry_type = ?", (entry_type,)
    ).fetchone()[0]


def journal_count(conn):
    return conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]


def balance(conn, account):
    return LedgerService(conn).account_balance(account)


@pytest.fixture
def bank(conn):
    return make_acct(conn, "Bank", masked="XXXX9001")


@pytest.fixture
def card(conn):
    return make_acct(conn, "Card", "CREDIT_CARD", "XXXX1111")


def card_stage(conn, store, card, rows, *, owed_open, owed_close):
    return stage(
        conn, store, card, rows, opening=-owed_open,
        opening_outstanding_minor=owed_open, closing_outstanding_minor=owed_close,
    )  # fmt: skip


# ------------------------------------------------------- pure scoring tests


def item(key, account, direction, amount=1_000, d=5, source=ts.SOURCE_STAGED, subtype="BANK_SAVINGS", **kw):
    return ts.Item(key, account, subtype, direction, amount, day(d), source=source, **kw)


CTX = ts.MatchContext()


def test_score_requires_exact_amount_opposite_direction_and_different_accounts():
    debit, credit = item("d", "a", "DEBIT"), item("c", "b", "CREDIT", source=ts.SOURCE_STANDARD)
    assert ts.score_pair(debit, credit, CTX) is not None
    assert (
        ts.score_pair(debit, item("c", "b", "CREDIT", amount=1_001, source=ts.SOURCE_STANDARD), CTX) is None
    )
    assert ts.score_pair(debit, item("c", "b", "DEBIT", source=ts.SOURCE_STANDARD), CTX) is None
    assert ts.score_pair(debit, item("c", "a", "CREDIT", source=ts.SOURCE_STANDARD), CTX) is None


def test_a_credit_card_never_sends_money():
    card_debit = item("d", "a", "DEBIT", subtype="CREDIT_CARD")
    assert ts.score_pair(card_debit, item("c", "b", "CREDIT", source=ts.SOURCE_STANDARD), CTX) is None


def test_two_committed_items_are_never_paired_with_each_other():
    debit = item("d", "a", "DEBIT", source=ts.SOURCE_STANDARD)
    assert ts.score_pair(debit, item("c", "b", "CREDIT", source=ts.SOURCE_STANDARD), CTX) is None


@pytest.mark.parametrize("gap", [0, 1, 2, 3])
def test_date_gap_points_decrease_inside_the_window(gap):
    pair = ts.score_pair(
        item("d", "a", "DEBIT", d=5), item("c", "b", "CREDIT", d=5 + gap, source=ts.SOURCE_STANDARD), CTX
    )
    expected = ts.SCORE_AMOUNT_EXACT + ts.SCORE_DATE_GAP[gap] + ts.SCORE_COMMITTED_COUNTERPART
    assert pair.score == expected
    assert f"DATE_GAP_{gap}" in pair.reasons


def test_outside_the_window_is_review_only_and_far_gaps_are_dropped():
    debit = item("d", "a", "DEBIT", d=5, text="CC PAYMENT")
    credit = item("c", "b", "CREDIT", d=9, source=ts.SOURCE_STANDARD, subtype="CREDIT_CARD")
    pair = ts.score_pair(debit, credit, CTX)
    assert pair.score >= ts.AUTO_THRESHOLD and not pair.auto_allowed
    assert "DATE_GAP_OUT_OF_WINDOW" in pair.reasons
    far = item("c", "b", "CREDIT", d=5 + ts.MAX_REVIEW_GAP_DAYS + 1, source=ts.SOURCE_STANDARD)
    assert ts.score_pair(debit, far, CTX) is None


def test_signals_add_their_named_weights():
    ctx = ts.MatchContext(frozenset({"me@ybl"}), {"b": "1111"})
    debit = item("d", "a", "DEBIT", d=5, text="PAY CARD 1111 CC PAYMENT", vpa="me@ybl")
    credit = item("c", "b", "CREDIT", d=5, source=ts.SOURCE_STANDARD, subtype="CREDIT_CARD")
    pair = ts.score_pair(debit, credit, ctx)
    expected = (
        ts.SCORE_AMOUNT_EXACT + ts.SCORE_DATE_GAP[0] + ts.SCORE_COMMITTED_COUNTERPART + ts.SCORE_KEYWORD
        + ts.SCORE_TYPE_FIT + ts.SCORE_LAST4 + ts.SCORE_OWN_VPA
    )  # fmt: skip
    assert pair.score == expected
    assert {"KEYWORD_CC", "TYPE_FIT", "LAST4", "OWN_VPA"} <= set(pair.reasons)


def test_cashback_narration_is_penalised():
    plain = item("d", "a", "DEBIT", d=5)
    cash = item("c", "b", "CREDIT", d=5, source=ts.SOURCE_STANDARD, text="CASHBACK CREDIT")
    assert ts.score_pair(plain, cash, CTX) is None


def test_equal_amount_ambiguity_is_never_auto():
    items = [
        item("d1", "a", "DEBIT"),
        item("c1", "b", "CREDIT", source=ts.SOURCE_STANDARD),
        item("c2", "c", "CREDIT", source=ts.SOURCE_STANDARD),
    ]
    (pair,) = ts.assign_pairs(items, CTX)
    assert pair.ambiguous and not pair.auto


def test_assignment_never_pairs_one_debit_with_two_credits():
    items = [
        item("d1", "a", "DEBIT"),
        item("d2", "a", "DEBIT", d=6),
        item("c1", "b", "CREDIT", source=ts.SOURCE_STANDARD),
        item("c2", "c", "CREDIT", d=6, source=ts.SOURCE_STANDARD),
    ]
    pairs = ts.assign_pairs(items, CTX)
    used = [k for p in pairs for k in (p.debit_key, p.credit_key)]
    assert len(used) == len(set(used)) == 4


def test_assignment_maximises_total_not_first_match():
    # d1 prefers c1 slightly, but d2 can only pair with c1: the best total is d1-c2, d2-c1.
    ctx = ts.MatchContext(last4_by_account={"b": "1111"})
    items = [
        item("d1", "a", "DEBIT", d=5, text="PAY CARD 1111"),
        item("d2", "a", "DEBIT", d=7),
        item("c1", "b", "CREDIT", d=6, source=ts.SOURCE_STANDARD),
    ]
    pairs = ts.assign_pairs(items, ctx)
    assert len(pairs) == 1  # one credit, so one pair; the stronger (LAST4) one wins
    assert pairs[0].debit_key == "d1"


def test_reversal_pairs_use_each_debit_once():
    items = [
        item("d1", "a", "DEBIT", d=5),
        item("d2", "a", "DEBIT", d=5),
        item("r1", "a", "CREDIT", d=6, text="REFUND OF FAILED TXN"),
    ]
    assert ts.find_reversal_pairs(items) == [("d2", "r1")]


@settings(max_examples=60, deadline=None)
@given(
    pair_specs=st.lists(
        st.tuples(st.integers(0, 3), st.booleans(), st.integers(0, 2), st.integers(0, 2)),
        min_size=0,
        max_size=6,
    ),  # fmt: skip
    noise=st.lists(
        st.tuples(
            st.integers(1, 500),
            st.sampled_from(["DEBIT", "CREDIT"]),
            st.integers(0, 2),
            st.integers(1, 12),
            st.booleans(),
        ),
        max_size=12,
    ),
)
def test_property_assignment_is_one_to_one_finds_unique_pairs_and_autos_are_legal(pair_specs, noise):
    accounts = ["acc0", "acc1", "acc2"]
    items, truth = [], []
    for i, (gap, flip, a, b_offset) in enumerate(pair_specs):
        amount = 10_000 + 7 * i  # distinct from the noise range, unique per pair
        src, dst = accounts[a], accounts[(a + 1 + b_offset % 2) % 3]
        debit = item(
            f"td{i}", src, "DEBIT", amount, d=5, source=ts.SOURCE_STAGED if not flip else ts.SOURCE_STANDARD
        )
        credit = item(
            f"tc{i}",
            dst,
            "CREDIT",
            amount,
            d=5 + gap,
            source=ts.SOURCE_STANDARD if not flip else ts.SOURCE_STAGED,
        )
        items += [debit, credit]
        truth.append((debit.key, credit.key))
    for j, (amount, direction, a, d) in enumerate(n[:4] for n in noise):
        source = ts.SOURCE_STAGED if noise[j][4] else ts.SOURCE_STANDARD
        items.append(item(f"n{j}", accounts[a], direction, amount, d=d, source=source))
    pairs = ts.assign_pairs(items, CTX)
    keys = [k for p in pairs for k in (p.debit_key, p.credit_key)]
    assert len(keys) == len(set(keys))  # no transaction is in two pairs
    found = {(p.debit_key, p.credit_key) for p in pairs}
    assert set(truth) <= found  # every unique exact in-window match is found
    by_key = {i.key: i for i in items}
    for p in pairs:
        d, c = by_key[p.debit_key], by_key[p.credit_key]
        assert (d.direction, c.direction) == ("DEBIT", "CREDIT")
        if p.auto:
            assert d.amount_minor == c.amount_minor and d.account_id != c.account_id
            assert p.gap_days <= ts.TRANSFER_WINDOW_DAYS and p.score >= ts.AUTO_THRESHOLD
    assert pairs == ts.assign_pairs(list(reversed(items)), CTX)  # input order does not matter


# ---------------------------------------------- card payment, either order


def test_bank_debit_then_card_credit_books_one_card_settlement(conn, store, bank, card):
    s1 = stage(conn, store, bank, [(day(5), "NEFT CC PAYMENT", 4_000_000, 0)])
    (row,) = rows_of(conn, s1.statement_id)
    # No counterpart yet: only a one-tap suggestion, never AUTO.
    assert row["transfer_status"] == "SUGGESTED" and row["transfer_account_id"] == card
    assert row["row_status"] == "PENDING_REVIEW"
    assert "KEYWORD_CC" in row["transfer_reasons"] and row["transfer_score"] < ts.AUTO_THRESHOLD
    accept_suggestions(conn, s1.statement_id)
    commit(conn, s1.statement_id)
    s2 = card_stage(
        conn, store, card, [(day(6), "PAYMENT RECEIVED THANK YOU", 0, 4_000_000)],
        owed_open=5_000_000, owed_close=1_000_000,
    )  # fmt: skip
    (crow,) = rows_of(conn, s2.statement_id)
    assert (crow["transfer_status"], crow["transfer_account_id"]) == ("AUTO", bank)
    assert "ALREADY_BOOKED" in crow["transfer_reasons"]
    commit(conn, s2.statement_id)
    assert entry_count(conn, "CARD_SETTLEMENT") == 1
    assert totals(conn) == (0, 0)
    assert balance(conn, card) == -1_000_000 and balance(conn, bank) == OPENING - 4_000_000
    linked = {r["committed_transaction_id"] for s in (s1, s2) for r in rows_of(conn, s.statement_id)}
    assert len(linked) == 1
    assert_clean(conn)


def test_card_credit_then_bank_debit_books_one_card_settlement(conn, store, bank, card):
    s_card = card_stage(
        conn, store, card, [(day(6), "PAYMENT RECEIVED THANK YOU", 0, 4_000_000)],
        owed_open=5_000_000, owed_close=1_000_000,
    )  # fmt: skip
    (crow,) = rows_of(conn, s_card.statement_id)
    # Generic payment words alone suggest nothing; the user names the paying account.
    assert (crow["transfer_status"], crow["transfer_account_id"]) == ("NONE", None)
    update_row(conn, crow["id"], transfer_account_id=bank)
    commit(conn, s_card.statement_id)
    s_bank = stage(conn, store, bank, [(day(5), "NEFT CC PAYMENT", 4_000_000, 0)])
    assert rows_of(conn, s_bank.statement_id)[0]["transfer_status"] == "AUTO"  # pairs with the booked side
    commit(conn, s_bank.statement_id)
    assert entry_count(conn, "CARD_SETTLEMENT") == 1
    assert totals(conn) == (0, 0)
    assert balance(conn, bank) == OPENING - 4_000_000  # opening balance was not lost
    assert balance(conn, card) == -1_000_000
    snapshot = conn.execute("SELECT balance_minor FROM account_balance_snapshots WHERE account_id=?", (bank,))
    assert snapshot.fetchone()[0] == OPENING - 4_000_000
    assert_clean(conn)


# ------------------------------------------------------------ bank to bank


def test_self_transfer_between_two_bank_accounts(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    s1 = stage(conn, store, bank, [(day(5), "SELF TRANSFER", 500_000, 0)])
    (row,) = rows_of(conn, s1.statement_id)
    assert (row["transfer_status"], row["transfer_account_id"]) == ("SUGGESTED", other)
    accept_suggestions(conn, s1.statement_id)
    commit(conn, s1.statement_id)
    s2 = stage(conn, store, other, [(day(6), "TRANSFER FROM A/C", 0, 500_000)], opening=0)
    assert rows_of(conn, s2.statement_id)[0]["transfer_status"] == "AUTO"
    commit(conn, s2.statement_id)
    assert entry_count(conn, "INTERNAL_TRANSFER") == 1
    assert totals(conn) == (0, 0)
    assert balance(conn, bank) == OPENING - 500_000 and balance(conn, other) == 500_000
    assert_clean(conn)


def test_upi_self_transfer_matched_by_own_vpa(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    s1 = stage(conn, store, bank, [(day(5), upi("111111111111", "ME", "me@ybl"), 300_000, 0)])
    commit(conn, s1.statement_id)
    credit = "UPI/CR/222222222222/ME/YESB0000001/me@ybl"
    s2 = stage(conn, store, other, [(day(7), credit, 0, 300_000)], opening=0)  # two days later
    (row,) = rows_of(conn, s2.statement_id)
    assert row["transfer_status"] == "AUTO" and "OWN_VPA" in row["transfer_reasons"]
    commit(conn, s2.statement_id)
    assert totals(conn) == (0, 0)
    assert balance(conn, other) == 300_000
    assert_clean(conn)


def test_same_gap_without_the_own_vpa_signal_is_only_a_suggestion(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    commit(
        conn,
        stage(conn, store, bank, [(day(5), upi("111111111111", "ME", "me@ybl"), 300_000, 0)]).statement_id,
    )
    credit = "UPI/CR/222222222222/SOMEONE/YESB0000001/zzz@ybl"
    s2 = stage(conn, store, other, [(day(7), credit, 0, 300_000)], opening=0)
    (row,) = rows_of(conn, s2.statement_id)
    assert row["transfer_status"] == "SUGGESTED" and row["row_status"] == "PENDING_REVIEW"


# --------------------------------------- existing counterpart and idempotency


def test_preexisting_expense_counterpart_is_reversed_and_replaced(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    s1 = stage(conn, store, bank, [(day(5), "NEFT-ABC", 700_000, 0)])
    commit(conn, s1.statement_id)
    assert totals(conn) == (700_000, 0)
    old_tx = rows_of(conn, s1.statement_id)[0]["committed_transaction_id"]
    s2 = stage(conn, store, other, [(day(5), "NEFT-XYZ", 0, 700_000)], opening=0)
    (row,) = rows_of(conn, s2.statement_id)
    assert (row["transfer_status"], row["transfer_counterpart_tx_id"]) == ("AUTO", old_tx)
    commit(conn, s2.statement_id)
    assert totals(conn) == (0, 0)
    status = conn.execute("SELECT review_status FROM transactions WHERE id = ?", (old_tx,)).fetchone()[0]
    assert status == "SUPERSEDED"
    new_tx = rows_of(conn, s2.statement_id)[0]["committed_transaction_id"]
    assert rows_of(conn, s1.statement_id)[0]["committed_transaction_id"] == new_tx  # counterpart relinked
    assert balance(conn, bank) == OPENING - 700_000 and balance(conn, other) == 700_000
    assert_clean(conn)


def test_reimporting_either_side_is_idempotent(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    rows_a, rows_b = [(day(5), "NEFT-ABC", 700_000, 0)], [(day(5), "NEFT-XYZ", 0, 700_000)]
    commit(conn, stage(conn, store, bank, rows_a).statement_id)
    commit(conn, stage(conn, store, other, rows_b, opening=0).statement_id)
    before = journal_count(conn)
    for account, rows, opening in ((bank, rows_a, OPENING), (other, rows_b, 0)):
        again = stage(conn, store, account, rows, opening=opening)  # same rows, different file bytes
        assert again.duplicate_count == 1
        out = commit(conn, again.statement_id)
        assert out.committed_count == 0
    assert journal_count(conn) == before
    assert totals(conn) == (0, 0)
    assert_clean(conn)


def test_commit_is_idempotent_for_a_committed_statement(conn, store, bank, card):
    s1 = stage(conn, store, bank, [(day(5), "NEFT CC PAYMENT 1111", 4_000_000, 0)])
    commit(conn, s1.statement_id)
    before = journal_count(conn)
    again = commit_statement(conn, s1.statement_id, idempotency_key="again")
    assert again.already_committed and journal_count(conn) == before


# ------------------------------------------------- ambiguity and review API


def committed_card_credit(conn, store, name, masked, amount=500_000):
    account = make_acct(conn, name, "CREDIT_CARD", masked)
    s = card_stage(conn, store, account, [(day(5), "NEFT CR X", 0, amount)], owed_open=amount, owed_close=0)
    commit(conn, s.statement_id)
    return account


def test_two_equal_candidates_go_to_review_and_the_user_picks(conn, store, bank):
    card_a = committed_card_credit(conn, store, "Card A", "XXXX1111")
    committed_card_credit(conn, store, "Card B", "XXXX2222")
    s = stage(conn, store, bank, [(day(5), "NEFT OUT", 500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "SUGGESTED" and row["row_status"] == "PENDING_REVIEW"
    assert row["transfer_account_id"] is None and "AMBIGUOUS" in row["transfer_reasons"]
    update_row(conn, row["id"], transfer_account_id=card_a)
    picked = rows_of(conn, s.statement_id)[0]
    assert (picked["transfer_status"], picked["row_status"]) == ("CONFIRMED", "USER_APPROVED")
    commit_statement(conn, s.statement_id, idempotency_key="k")
    assert totals(conn) == (0, 500_000)  # only card B's credit stays income
    assert entry_count(conn, "CARD_SETTLEMENT") == 1
    assert balance(conn, bank) == OPENING - 500_000 and balance(conn, card_a) == 0
    assert_clean(conn)


def test_last4_breaks_a_tie_between_equal_candidates(conn, store, bank):
    card_a = committed_card_credit(conn, store, "Card A", "XXXX1111")
    committed_card_credit(conn, store, "Card B", "XXXX2222")
    s = stage(conn, store, bank, [(day(5), "NEFT CARD 1111 OUT", 500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert (row["transfer_status"], row["transfer_account_id"]) == ("AUTO", card_a)
    commit_statement(conn, s.statement_id, idempotency_key="k")
    assert totals(conn) == (0, 500_000)  # card B's credit is untouched
    assert balance(conn, bank) == OPENING - 500_000 and balance(conn, card_a) == 0
    assert_clean(conn)


def test_two_cards_paid_equal_amounts_the_same_day_are_not_both_auto(conn, store, bank):
    committed_card_credit(conn, store, "Card A", "XXXX1111")
    committed_card_credit(conn, store, "Card B", "XXXX2222")
    s = stage(conn, store, bank, [(day(5), "NEFT OUT", 500_000, 0), (day(5), "NEFT OUT TWO", 500_000, 0)])
    assert all(r["transfer_status"] == "SUGGESTED" for r in rows_of(conn, s.statement_id))
    assert s.auto_approved_count == 0


def test_user_can_mark_a_suggestion_as_not_a_transfer(conn, store, bank):
    committed_card_credit(conn, store, "Card A", "XXXX1111")
    s = stage(conn, store, bank, [(day(5), "NEFT OUT", 500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "AUTO"
    update_row(conn, row["id"], transfer_decision="NOT_TRANSFER", row_status="USER_APPROVED")
    commit_statement(conn, s.statement_id, idempotency_key="k")
    assert totals(conn) == (500_000, 500_000)  # posted as a plain expense next to the card's income
    assert entry_count(conn, "CARD_SETTLEMENT") == 0
    assert balance(conn, bank) == OPENING - 500_000
    assert_clean(conn)


def test_accept_without_a_suggestion_and_card_as_sender_are_rejected(conn, store, bank, card):
    from app.ingestion.pipeline import InvalidRowUpdateError

    s = stage(conn, store, bank, [(day(5), "NEFT OUT", 500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, row["id"], transfer_decision="ACCEPT")
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, row["id"], transfer_account_id=bank)  # own account
    s2 = card_stage(conn, store, card, [(day(5), "NEFT OUT", 500_000, 0)], owed_open=0, owed_close=500_000)
    (crow,) = rows_of(conn, s2.statement_id)
    with pytest.raises(InvalidRowUpdateError):
        update_row(conn, crow["id"], transfer_account_id=bank)  # a card cannot send money


# ------------------------------------------------------------ date window


def test_card_credit_four_days_after_the_bank_debit_is_review_only(conn, store, bank, card):
    commit(conn, stage(conn, store, bank, [(day(10), "NEFT HDFC", 4_000_000, 0)]).statement_id)
    s = card_stage(
        conn, store, card, [(day(14), "PAYMENT RECEIVED THANK YOU", 0, 4_000_000)],
        owed_open=4_000_000, owed_close=0,
    )  # fmt: skip
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "SUGGESTED" and row["row_status"] == "PENDING_REVIEW"
    assert row["transfer_account_id"] == bank
    assert "DATE_GAP_OUT_OF_WINDOW" in row["transfer_reasons"]


def test_a_different_amount_never_pairs(conn, store, bank, card):
    commit(conn, stage(conn, store, bank, [(day(10), "NEFT HDFC", 4_000_000, 0)]).statement_id)
    s = card_stage(
        conn, store, card, [(day(10), "NEFT CR", 0, 3_999_900)], owed_open=4_000_000, owed_close=100
    )
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "NONE"


# ---------------------------------------- failed and reversed payments


def test_failed_payment_and_its_reversal_net_to_zero(conn, store, bank):
    rows = [(day(5), "UPI/DR/ACME", 200_000, 0), (day(5), "UPI REVERSAL ACME FAILED", 0, 200_000)]
    s = stage(conn, store, bank, rows)
    roles = [r["reversal_role"] for r in rows_of(conn, s.statement_id)]
    assert roles == ["ORIGINAL", "REVERSAL"]
    commit(conn, s.statement_id)
    assert totals(conn) == (0, 0)
    assert balance(conn, bank) == OPENING
    assert_clean(conn)


def test_double_debit_with_one_refund_keeps_one_expense(conn, store, bank):
    rows = [
        (day(5), "COFFEE SHOP", 150_000, 0),
        (day(5), "COFFEE SHOP", 150_000, 0),
        (day(6), "REFUND OF FAILED TXN COFFEE SHOP", 0, 150_000),
    ]
    s = stage(conn, store, bank, rows)
    commit(conn, s.statement_id)
    assert totals(conn) == (150_000, 0)
    assert balance(conn, bank) == OPENING - 150_000
    assert_clean(conn)


def test_failed_card_payment_is_not_paired_with_the_card(conn, store, bank, card):
    rows = [(day(5), "NEFT CC PAYMENT 1111", 400_000, 0), (day(5), "CC PAYMENT 1111 REVERSAL", 0, 400_000)]
    s = stage(conn, store, bank, rows)
    assert [r["transfer_status"] for r in rows_of(conn, s.statement_id)] == ["NONE", "NONE"]
    commit(conn, s.statement_id)
    assert entry_count(conn, "CARD_SETTLEMENT") == 0
    assert totals(conn) == (0, 0) and balance(conn, bank) == OPENING
    assert_clean(conn)


# ----------------------------------------------------------------- cashback


def test_unmatched_card_cashback_is_tagged_and_booked_as_income(conn, store, card):
    s = card_stage(
        conn, store, card, [(day(5), "CASHBACK CREDIT", 0, 15_000)], owed_open=15_000, owed_close=0
    )
    (row,) = rows_of(conn, s.statement_id)
    assert "CASHBACK_CREDIT" in row["transfer_reasons"] and "Cashback" in row["review_hint"]
    commit(conn, s.statement_id)
    assert totals(conn) == (0, 15_000)
    assert_clean(conn)


def test_cashback_is_not_paired_with_an_equal_bank_debit(conn, store, bank, card):
    commit(conn, stage(conn, store, bank, [(day(5), "NEFT X", 15_000, 0)]).statement_id)
    s = card_stage(
        conn, store, card, [(day(5), "CASHBACK CREDIT", 0, 15_000)], owed_open=15_000, owed_close=0
    )
    assert rows_of(conn, s.statement_id)[0]["transfer_status"] == "NONE"
    commit(conn, s.statement_id)
    assert totals(conn) == (15_000, 15_000)


# ------------------------------------------- overlapping statements (same account)


def test_overlapping_statements_dedupe_identical_same_day_rows_by_occurrence(conn, store, bank):
    coffee = "CAFE COFFEE DAY"
    first = stage(conn, store, bank, [(day(10), coffee, 15_000, 0)] * 3)
    commit(conn, first.statement_id)
    second = stage(
        conn, store, bank, [(day(10), coffee, 15_000, 0)] * 2 + [(day(20), "BOOKSHOP", 9_000, 0)],
        opening=OPENING - 45_000,
    )  # fmt: skip
    assert second.duplicate_count == 2
    third = stage(conn, store, bank, [(day(10), coffee, 15_000, 0)] * 4, opening=OPENING)
    assert third.duplicate_count == 3  # the fourth coffee is new
    commit(conn, third.statement_id)
    assert totals(conn) == (4 * 15_000, 0)
    assert_clean(conn)


# --------------------------------------------------- loan EMI hint (bank only)


def test_bank_loan_emi_debit_gets_a_hint_but_is_booked_as_today(conn, store, bank):
    s = stage(conn, store, bank, [(day(5), "ACH D- HOME LOAN EMI", 1_500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert row["review_hint"] == "possible loan EMI" and row["transfer_status"] == "NONE"
    commit(conn, s.statement_id)
    assert totals(conn) == (1_500_000, 0)


# ------------------------------------------- unpaired rows are never AUTO (review 1)


def test_bbps_bill_payment_with_a_tracked_card_stays_a_plain_expense(conn, store, bank, card):
    s = stage(conn, store, bank, [(day(5), "BBPS ELECTRICITY BILL", 150_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "NONE" and row["transfer_account_id"] is None
    commit(conn, s.statement_id)
    assert totals(conn) == (150_000, 0) and entry_count(conn, "CARD_SETTLEMENT") == 0
    assert balance(conn, bank) == OPENING - 150_000
    assert_clean(conn)


def test_generic_payment_words_never_lift_a_coincidental_pair_to_auto(conn, store, bank, card):
    commit(conn, stage(conn, store, bank, [(day(5), "BBPS ELECTRICITY BILL", 150_000, 0)]).statement_id)
    s = card_stage(
        conn, store, card, [(day(6), "PAYMENT RECEIVED THANK YOU", 0, 150_000)],
        owed_open=150_000, owed_close=0,
    )  # fmt: skip
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "SUGGESTED" and row["row_status"] == "PENDING_REVIEW"
    assert "KEYWORD_CC_WEAK" in row["transfer_reasons"] and row["transfer_score"] < ts.AUTO_THRESHOLD
    commit(conn, s.statement_id)  # approving without accepting leaves an expense and an income
    assert totals(conn) == (150_000, 150_000)


@pytest.mark.parametrize("narration", ["CC PAYMENT", "CREDIT CARD PAYMENT CRED", "NEFT CARD PAYMENT"])
def test_card_payment_words_without_a_counterpart_are_review_suggestions(conn, store, bank, card, narration):
    s = stage(conn, store, bank, [(day(5), narration, 400_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert (row["transfer_status"], row["transfer_account_id"]) == ("SUGGESTED", card)
    assert row["row_status"] == "PENDING_REVIEW" and s.auto_approved_count == 0
    assert row["transfer_score"] < ts.AUTO_THRESHOLD
    commit(conn, s.statement_id)  # approving without accepting books a plain expense
    assert totals(conn) == (400_000, 0) and entry_count(conn, "CARD_SETTLEMENT") == 0


def test_last4_only_counts_after_a_card_or_account_marker():
    ctx = ts.MatchContext(last4_by_account={"b": "2026"})
    credit = item("c", "b", "CREDIT", source=ts.SOURCE_STANDARD)
    plain = ts.score_pair(item("d", "a", "DEBIT", text="PAID ON 2026 FOR BILL"), credit, ctx)
    marked = ts.score_pair(item("d", "a", "DEBIT", text="PAID CARD XX2026 FOR BILL"), credit, ctx)
    assert "LAST4" not in plain.reasons and "LAST4" in marked.reasons
    for text in ("REF 2026", "AMT 2026.00", "MAX 2026", "CC PAYMENT 2026"):
        assert not ts.mentions_last4(text, "2026")
    for text in ("CARD 2026", "A/C 2026", "ACCT-2026", "X2026", "XXXX2026", "****2026"):
        assert ts.mentions_last4(text, "2026")


def test_last4_shared_by_two_own_accounts_is_ignored(conn):
    from app.ingestion.transfer_matching import load_accounts, unique_last4

    a = make_acct(conn, "A", "CREDIT_CARD", "XXXX1111")
    b = make_acct(conn, "B", "CREDIT_CARD", "XXXX1111")
    c = make_acct(conn, "C", "CREDIT_CARD", "XXXX3333")
    last4 = unique_last4(load_accounts(conn))
    assert (last4[a], last4[b], last4[c]) == (None, None, "3333")


def test_a_year_in_the_narration_does_not_pair_with_a_card_ending_in_that_year(conn, store, bank):
    committed_card_credit(conn, store, "Card A", "XXXX2026")
    committed_card_credit(conn, store, "Card B", "XXXX2222")
    s = stage(conn, store, bank, [(day(5), "NEFT 2026 OUT", 500_000, 0)])
    (row,) = rows_of(conn, s.statement_id)
    assert "LAST4" not in row["transfer_reasons"] and "AMBIGUOUS" in row["transfer_reasons"]


# ------------------------------------------------------------- solver budget


def test_assignment_of_many_same_amount_items_is_fast_and_one_to_one():
    items = [item(f"d{i:02d}", "a", "DEBIT") for i in range(14)]
    items += [item(f"c{i:02d}", "bc"[i % 2], "CREDIT", source=ts.SOURCE_STANDARD) for i in range(28)]
    started = time.perf_counter()
    pairs = ts.assign_pairs(items, CTX)
    assert time.perf_counter() - started < 1.0
    keys = [k for p in pairs for k in (p.debit_key, p.credit_key)]
    assert len(keys) == len(set(keys)) == 28 and not any(p.auto for p in pairs)


# --------------------------------------------------------------- commit order


def month_statement(conn, store, account, month, rows, opening):
    first = date(2026, month, 1)
    parsed = make_statement(rows, opening=opening, start=first, end=date(2026, month, 28))
    return stage(conn, store, account, [], parsed=parsed)


def test_an_older_statement_after_a_newer_one_is_rejected(conn, store, bank):
    jan = month_statement(conn, store, bank, 1, [(date(2026, 1, 10), "COFFEE", 100_000, 0)], OPENING)
    feb = month_statement(conn, store, bank, 2, [(date(2026, 2, 10), "TEA", 50_000, 0)], OPENING - 100_000)
    commit(conn, feb.statement_id)
    before = journal_count(conn)
    with pytest.raises(StatementOutOfOrderError, match="oldest first"):
        commit(conn, jan.statement_id)
    assert journal_count(conn) == before
    assert_clean(conn)


def test_oldest_first_statements_chain_their_balances(conn, store, bank):
    jan = month_statement(conn, store, bank, 1, [(date(2026, 1, 10), "COFFEE", 100_000, 0)], OPENING)
    feb = month_statement(conn, store, bank, 2, [(date(2026, 2, 10), "TEA", 50_000, 0)], OPENING - 100_000)
    commit(conn, jan.statement_id)
    commit(conn, feb.statement_id)
    assert balance(conn, bank) == OPENING - 150_000
    assert entry_count(conn, "OPENING_BALANCE") == 1
    assert totals(conn) == (150_000, 0)
    assert_clean(conn)


def test_a_second_statement_with_the_same_start_date_posts_no_second_opening(conn, store, bank):
    first = month_statement(conn, store, bank, 1, [(date(2026, 1, 10), "COFFEE", 100_000, 0)], OPENING)
    second = month_statement(conn, store, bank, 1, [(date(2026, 1, 20), "TEA", 50_000, 0)], OPENING - 100_000)
    commit(conn, first.statement_id)
    commit(conn, second.statement_id)
    assert entry_count(conn, "OPENING_BALANCE") == 1
    assert balance(conn, bank) == OPENING - 150_000
    assert_clean(conn)


# --------------------------------------- lost matches and commit-time changes


def test_second_confirmed_row_does_not_reverse_an_unrelated_credit(conn, store, bank):
    card_a = committed_card_credit(conn, store, "Card A", "XXXX1111")
    committed_card_credit(conn, store, "Card B", "XXXX2222")
    s = stage(conn, store, bank, [(day(5), "NEFT OUT", 500_000, 0), (day(5), "NEFT OUT TWO", 500_000, 0)])
    for row in rows_of(conn, s.statement_id):
        update_row(conn, row["id"], transfer_account_id=card_a)  # the user confirms both to card A
    commit_statement(conn, s.statement_id, idempotency_key="k")
    assert entry_count(conn, "REVERSAL") == 1  # only card A's own credit was replaced
    assert entry_count(conn, "CARD_SETTLEMENT") == 2
    assert totals(conn) == (0, 500_000)  # card B's credit is still income
    assert balance(conn, bank) == OPENING - 1_000_000 and balance(conn, card_a) == 500_000
    hints = [r["review_hint"] for r in rows_of(conn, s.statement_id)]
    assert any(h and "unmatched duplicate" in h for h in hints)
    assert_clean(conn)


def test_commit_time_pairing_needs_a_real_counterpart_and_is_recorded(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    s_a = stage(conn, store, bank, [(day(5), "NEFT-ABC", 700_000, 0)])  # staged before either is committed
    s_b = stage(conn, store, other, [(day(5), "NEFT-XYZ", 0, 700_000)], opening=0)
    assert rows_of(conn, s_b.statement_id)[0]["transfer_status"] == "NONE"
    commit(conn, s_a.statement_id)
    commit(conn, s_b.statement_id)
    (row,) = rows_of(conn, s_b.statement_id)
    assert row["transfer_status"] == "AUTO" and "CHANGED_AT_COMMIT" in row["transfer_reasons"]
    assert totals(conn) == (0, 0)
    assert balance(conn, bank) == OPENING - 700_000 and balance(conn, other) == 700_000
    assert_clean(conn)


def test_commit_never_promotes_an_unpaired_keyword_row(conn, store, bank):
    s = stage(conn, store, bank, [(day(5), "NEFT CC PAYMENT", 400_000, 0)])  # no card tracked yet
    make_acct(conn, "Card", "CREDIT_CARD", "XXXX1111")
    commit(conn, s.statement_id)
    (row,) = rows_of(conn, s.statement_id)
    assert row["transfer_status"] == "NONE"
    assert totals(conn) == (400_000, 0) and entry_count(conn, "CARD_SETTLEMENT") == 0


def test_transfer_from_another_accounts_statement_does_not_suppress_the_card_opening(conn, store, bank):
    card_x = make_acct(conn, "Card X", "CREDIT_CARD", "XXXX1111")
    january = make_statement([(date(2026, 1, 5), "NEFT OUT", 3_000_000, 0)], opening=OPENING)
    s_bank = stage(conn, store, bank, [], parsed=january)
    (row,) = rows_of(conn, s_bank.statement_id)
    update_row(conn, row["id"], transfer_account_id=card_x)  # a payment booked onto the card on Jan 5
    commit(conn, s_bank.statement_id)
    assert balance(conn, card_x) == 3_000_000  # the card has history before its own first statement
    rows = [(date(2026, 1, 12), "AMAZON", 500_000, 0)]
    parsed = make_statement(rows, opening=-2_000_000, start=date(2026, 1, 10), end=date(2026, 1, 31))
    s_card = stage(
        conn, store, card_x, [], parsed=parsed,
        opening_outstanding_minor=2_000_000, closing_outstanding_minor=2_500_000,
    )  # fmt: skip
    assert s_card.reconciliation_diff_minor == 0
    commit(conn, s_card.statement_id)
    assert balance(conn, card_x) == -2_500_000  # equals the statement closing balance
    snap = conn.execute("SELECT balance_minor FROM account_balance_snapshots WHERE account_id = ?", (card_x,))
    assert snap.fetchone()[0] == -2_500_000
    assert totals(conn) == (500_000, 0) and balance(conn, bank) == OPENING - 3_000_000
    assert_clean(conn)


def test_api_commit_of_an_older_statement_returns_409_out_of_order(tmp_path):
    from tests.api_helpers import API, build_env

    env = build_env(tmp_path, master_key="ab" * 32, docs_dir=str(tmp_path / "docs"))
    account = env.account("Bank")
    header = "date,description,debit,credit,balance"
    feb = (header + "\n10/02/2026,TEA,500.00,,9500.00\n").encode()
    jan = (header + "\n10/01/2026,COFFEE,100.00,,10000.00\n").encode()
    ids = {}
    for name, content in (("feb", feb), ("jan", jan)):
        up = env.client.post(
            f"{API}/statements/upload",
            data={"account_id": account, "statement_kind": "CSV"},
            files={"file": (name + ".csv", content, "text/csv")},
        )
        assert up.status_code == 201, up.text
        ids[name] = up.json()["data"]["statement_id"]
        review = env.client.get(f"{API}/statements/{ids[name]}/review").json()["data"]
        for row in review["rows"]:
            env.client.patch(f"{API}/statements/rows/{row['id']}", json={"row_status": "USER_APPROVED"})
    headers = {"Idempotency-Key": "k-feb"}
    assert env.client.post(f"{API}/statements/{ids['feb']}/commit", headers=headers).status_code == 201
    late = env.client.post(f"{API}/statements/{ids['jan']}/commit", headers={"Idempotency-Key": "k-jan"})
    assert late.status_code == 409, late.text
    assert late.json()["error"]["code"] == "STATEMENT_OUT_OF_ORDER"
    assert late.json()["error"]["message"] == "Import statements for this account oldest first."
    env.assert_ledger_clean()


# ------------------------------------------------- split expenses are never reversed


def committed_expense(conn, store, bank, amount=700_000):
    stmt = stage(conn, store, bank, [(day(5), "NEFT-ABC", amount, 0)])
    commit(conn, stmt.statement_id)
    return rows_of(conn, stmt.statement_id)[0]["committed_transaction_id"]


def test_expense_is_a_reversal_target_until_it_gains_a_split(conn, store, bank):
    tx = committed_expense(conn, store, bank)
    assert find_reversal_target(conn, bank, 700_000, day(5))["id"] == tx
    LedgerService(conn).replace_splits(tx, [SplitShareSpec("Asha", None, 300_000)], "split")
    assert find_reversal_target(conn, bank, 700_000, day(5)) is None
    assert_clean(conn)


def test_partly_settled_split_expense_is_never_a_reversal_target(conn, store, bank):
    tx = committed_expense(conn, store, bank)
    ledger = LedgerService(conn)
    ledger.replace_splits(tx, [SplitShareSpec("Asha", None, 300_000)], "split")
    split_id = conn.execute("SELECT id FROM reimbursable_splits WHERE transaction_id = ?", (tx,)).fetchone()[
        0
    ]
    ledger.settle_split(
        split_id=split_id,
        bank_account_id=bank,
        amount_minor=100_000,
        tx_date=day(6),
        idempotency_key="settle",
    )
    assert find_reversal_target(conn, bank, 700_000, day(5)) is None
    assert_clean(conn)


def test_removing_the_splits_makes_the_expense_matchable_again(conn, store, bank):
    tx = committed_expense(conn, store, bank)
    ledger = LedgerService(conn)
    ledger.replace_splits(tx, [SplitShareSpec("Asha", None, 300_000)], "split")
    assert find_reversal_target(conn, bank, 700_000, day(5)) is None
    ledger.replace_splits(tx, [], "unsplit")
    assert find_reversal_target(conn, bank, 700_000, day(5))["id"] == tx
    assert_clean(conn)


def test_split_added_after_staging_stops_the_statement_reversing_that_expense(conn, store, bank):
    other = make_acct(conn, "Other bank", masked="XXXX9002")
    old_tx = committed_expense(conn, store, bank)
    s2 = stage(conn, store, other, [(day(5), "NEFT-XYZ", 0, 700_000)], opening=0)
    (row,) = rows_of(conn, s2.statement_id)
    assert row["transfer_counterpart_tx_id"] == old_tx
    LedgerService(conn).replace_splits(old_tx, [SplitShareSpec("Asha", None, 300_000)], "split")
    commit(conn, s2.statement_id)
    status = conn.execute("SELECT review_status FROM transactions WHERE id = ?", (old_tx,)).fetchone()[0]
    assert status != "SUPERSEDED"
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM reimbursable_splits WHERE transaction_id = ?", (old_tx,)
        ).fetchone()[0]
        == 1
    )
    assert_clean(conn)
