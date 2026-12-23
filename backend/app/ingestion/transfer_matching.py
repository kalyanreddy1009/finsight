"""Database side of own-account transfer matching for statement imports.

Gathers the committed ledger candidates, calls the pure scorer in ``transfer_scoring`` and turns
the result into per-row suggestions. Nothing here writes to the ledger.
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from app.ingestion import transfer_scoring as ts
from app.ingestion.card_emi import LOAN_EMI_HINT, is_loan_emi_hint

TRANSFER_SUBTYPES = ("BANK_SAVINGS", "BANK_CURRENT", "CREDIT_CARD", "WALLET", "CASH")
_LIVE_EXCLUDED = ("SUPERSEDED", "PROVISIONAL")
_TRANSFER_ENTRY_TYPES = ("INTERNAL_TRANSFER", "CARD_SETTLEMENT")
_REVERSIBLE_ENTRY_TYPES = ("STANDARD", *_TRANSFER_ENTRY_TYPES)
CASHBACK_HINT = "Cashback or reward credit (booked as income unless matched to a payment)"
REVERSAL_HINT = "Failed or reversed payment: books the debit and its reversal, netting to zero"
STATUS_AUTO = "AUTO"
STATUS_SUGGESTED = "SUGGESTED"
ROLE_ORIGINAL = "ORIGINAL"
ROLE_REVERSAL = "REVERSAL"


@dataclass(frozen=True)
class AccountInfo:
    id: str
    name: str
    subtype: str
    last4: str | None

    @property
    def is_card(self) -> bool:
        return self.subtype == ts.CARD_SUBTYPE


@dataclass(frozen=True)
class StageRow:
    index: int
    tx_date: date
    direction: str
    amount_minor: int
    text: str
    vpa: str | None


@dataclass(frozen=True)
class RowMatch:
    status: str | None = None  # STATUS_AUTO | STATUS_SUGGESTED | None
    account_id: str | None = None
    counterpart_tx_id: str | None = None
    score: int | None = None
    reasons: tuple[str, ...] = ()
    reversal_role: str | None = None
    hint: str | None = None

    def reasons_json(self) -> str | None:
        return json.dumps(list(self.reasons)) if self.reasons else None


def load_accounts(conn: sqlite3.Connection) -> dict[str, AccountInfo]:
    marks = ",".join("?" * len(TRANSFER_SUBTYPES))
    rows = conn.execute(
        "SELECT id, name, account_subtype, account_number_masked FROM accounts WHERE is_active = 1 "  # noqa: S608
        f"AND account_class IN ('ASSET', 'LIABILITY') AND account_subtype IN ({marks}) ORDER BY id",
        TRANSFER_SUBTYPES,
    ).fetchall()
    return {
        r["id"]: AccountInfo(
            r["id"], r["name"], r["account_subtype"], ts.masked_last4(r["account_number_masked"])
        )
        for r in rows
    }


def claimed_transactions(conn: sqlite3.Connection, account_id: str) -> set[str]:
    rows = conn.execute(
        "SELECT r.committed_transaction_id FROM statement_rows r JOIN statements s ON s.id = r.statement_id "
        "WHERE s.account_id = ? AND r.committed_transaction_id IS NOT NULL",
        (account_id,),
    ).fetchall()
    return {r["committed_transaction_id"] for r in rows}


_COMMITTED_SQL = (
    "SELECT t.id, t.journal_entry_id, t.account_id, t.counterparty_account_id, t.direction, t.amount_minor, "
    "t.transaction_date, t.description, t.extracted_vpa, t.transaction_type, e.entry_type "
    "FROM transactions t JOIN journal_entries e ON e.id = t.journal_entry_id "
    "WHERE e.status = 'POSTED' AND t.review_status NOT IN ('SUPERSEDED', 'PROVISIONAL') "
    "AND t.transaction_date BETWEEN ? AND ? "
    "AND NOT EXISTS (SELECT 1 FROM transactions r JOIN journal_entries re ON re.id = r.journal_entry_id "
    "WHERE r.linked_transaction_id = t.id AND re.entry_type = 'REFUND' AND r.review_status != 'SUPERSEDED') "
    "AND NOT EXISTS (SELECT 1 FROM reimbursable_splits s WHERE s.transaction_id = t.id)"
)


def _item_from_row(
    r: sqlite3.Row, account: AccountInfo, source: str, key_prefix: str, direction: str
) -> ts.Item:
    return ts.Item(
        f"{key_prefix}{r['id']}", account.id, account.subtype, direction, r["amount_minor"],
        date.fromisoformat(r["transaction_date"]), (r["description"] or "").upper(), r["extracted_vpa"],
        source, r["id"],
    )  # fmt: skip


def committed_items(
    conn: sqlite3.Connection,
    account_id: str,
    accounts: dict[str, AccountInfo],
    date_from: date,
    date_to: date,
) -> tuple[list[ts.Item], list[ts.Item]]:
    """(counterpart items on other accounts, same-account debit items) from the live ledger."""
    rows = conn.execute(_COMMITTED_SQL, (date_from.isoformat(), date_to.isoformat())).fetchall()
    claimed = claimed_transactions(conn, account_id)
    counterparts: list[ts.Item] = []
    same_account_debits: list[ts.Item] = []
    for r in rows:
        if r["entry_type"] in _TRANSFER_ENTRY_TYPES:
            item = _booked_side(r, account_id, accounts, claimed)
            if item is not None:
                counterparts.append(item)
        if r["account_id"] == account_id:
            if (
                r["direction"] == "DEBIT"
                and r["entry_type"] in _REVERSIBLE_ENTRY_TYPES
                and account_id in accounts
            ):
                same_account_debits.append(
                    _item_from_row(r, accounts[account_id], ts.SOURCE_STANDARD, "tx:", "DEBIT")
                )
            continue
        standard = r["entry_type"] == "STANDARD" and r["transaction_type"] in ("EXPENSE", "INCOME")
        if standard and r["account_id"] in accounts:
            account = accounts[r["account_id"]]
            counterparts.append(_item_from_row(r, account, ts.SOURCE_STANDARD, "tx:", r["direction"]))
    return counterparts, same_account_debits


def _booked_side(
    r: sqlite3.Row, account_id: str, accounts: dict[str, AccountInfo], claimed: set[str]
) -> ts.Item | None:
    """The unclaimed side of an already-booked transfer that touches ``account_id``."""
    sender, receiver = r["account_id"], r["counterparty_account_id"]
    if account_id not in (sender, receiver) or r["id"] in claimed:
        return None
    other, direction = (receiver, "CREDIT") if sender == account_id else (sender, "DEBIT")
    if other not in accounts:
        return None
    return _item_from_row(r, accounts[other], ts.SOURCE_BOOKED, "book:", direction)


def own_vpas(
    conn: sqlite3.Connection, accounts: dict[str, AccountInfo], staged: Sequence[StageRow]
) -> frozenset[str]:
    """VPAs seen on credits into the user's own accounts (committed ledger plus this statement)."""
    marks = ",".join("?" * len(accounts))
    rows = conn.execute(
        "SELECT DISTINCT extracted_vpa FROM transactions WHERE direction = 'CREDIT' "  # noqa: S608
        f"AND extracted_vpa IS NOT NULL AND review_status != 'SUPERSEDED' AND account_id IN ({marks})",
        tuple(accounts),
    ).fetchall()
    found = {r["extracted_vpa"] for r in rows}
    found.update(s.vpa for s in staged if s.direction == "CREDIT" and s.vpa)
    return frozenset(found)


def _staged_item(account: AccountInfo, row: StageRow) -> ts.Item:
    return ts.Item(
        f"row:{row.index:09d}", account.id, account.subtype, row.direction, row.amount_minor,
        row.tx_date, row.text.upper(), row.vpa,
    )  # fmt: skip


# ------------------------------------------------------------------ matching


def match_staged_rows(
    conn: sqlite3.Connection, account_id: str, rows: Sequence[StageRow]
) -> dict[int, RowMatch]:
    """Suggestions for the eligible rows of one statement, keyed by row index.

    Rows with nothing to report are absent. Callers pass only rows that are not duplicates and
    not EMI-structured.
    """
    accounts = load_accounts(conn)
    me = accounts.get(account_id)
    if me is None or not rows:
        return {}
    margin = timedelta(days=ts.MAX_REVIEW_GAP_DAYS)
    counterparts, own_debits = committed_items(
        conn,
        account_id,
        accounts,
        min(r.tx_date for r in rows) - margin,
        max(r.tx_date for r in rows) + margin,
    )
    staged = {f"row:{r.index:09d}": r for r in rows}
    items = [_staged_item(me, r) for r in rows]
    result: dict[int, RowMatch] = {}
    paired = _reversal_matches(items, own_debits, staged, result)
    ctx = ts.MatchContext(own_vpas(conn, accounts, rows), unique_last4(accounts))
    free = [i for i in items if i.key not in paired]
    by_key = {i.key: i for i in counterparts}
    for a in ts.assign_pairs([*free, *counterparts], ctx):
        staged_key, other_key = (
            (a.debit_key, a.credit_key) if a.debit_key in staged else (a.credit_key, a.debit_key)
        )
        result[staged[staged_key].index] = _pair_match(a, by_key[other_key])
    for item in free:
        row = staged[item.key]
        if row.index not in result:
            _unpaired_match(me, accounts, row, result)
    return result


def _reversal_matches(
    items: list[ts.Item], own_debits: list[ts.Item], staged: dict[str, StageRow], result: dict[int, RowMatch]
) -> set[str]:
    paired: set[str] = set()
    for original_key, reversal_key in ts.find_reversal_pairs([*items, *own_debits]):
        reasons = ("REVERSAL_PAIR",)
        result[staged[reversal_key].index] = RowMatch(
            reasons=reasons, reversal_role=ROLE_REVERSAL, hint=REVERSAL_HINT
        )
        paired.add(reversal_key)
        if original_key in staged:
            result[staged[original_key].index] = RowMatch(reasons=reasons, reversal_role=ROLE_ORIGINAL)
            paired.add(original_key)
    return paired


def _pair_match(a: ts.Assignment, other: ts.Item) -> RowMatch:
    reasons = (*a.reasons, "AMBIGUOUS") if a.ambiguous else a.reasons
    return RowMatch(
        status=STATUS_AUTO if a.auto else STATUS_SUGGESTED,
        account_id=None if a.ambiguous else other.account_id,
        counterpart_tx_id=None if a.ambiguous else other.ref,
        score=a.score,
        reasons=reasons,
    )


def _unpaired_match(
    me: AccountInfo, accounts: dict[str, AccountInfo], row: StageRow, result: dict[int, RowMatch]
) -> None:
    if ts.has_cashback_keyword(row.text):
        if me.is_card and row.direction == "CREDIT":
            result[row.index] = RowMatch(reasons=("CASHBACK_CREDIT",), hint=CASHBACK_HINT)
        return
    match = _keyword_match(me, accounts, row)
    if match is not None:
        result[row.index] = match
    elif row.direction == "DEBIT" and not me.is_card and is_loan_emi_hint(row.text):
        result[row.index] = RowMatch(hint=LOAN_EMI_HINT)


def _may_pair_with(me: AccountInfo, other: AccountInfo, direction: str) -> bool:
    """Money may only leave a non-card account; ``other`` is the counterpart of ``me``."""
    sender = me if direction == "DEBIT" else other
    return other.id != me.id and not sender.is_card


def _keyword_match(me: AccountInfo, accounts: dict[str, AccountInfo], row: StageRow) -> RowMatch | None:
    """A review suggestion for a row with no counterpart, from card-payment/self-transfer words.

    An unpaired row is never AUTO: only a real counterpart (committed or staged) that agrees on
    exact amount, opposite direction and the date window can auto-pair. Card numbers in the
    narration are used for pairs only.
    """
    others = [a for a in accounts.values() if _may_pair_with(me, a, row.direction)]
    classes = ts.keyword_classes(row.text)
    if ts.KEYWORD_CC in classes and (row.direction == "DEBIT") != me.is_card:
        pool = [a for a in others if a.is_card] if row.direction == "DEBIT" else others
        return _unique_target(pool, ("KEYWORD_CC", "TYPE_FIT"), ts.SCORE_KEYWORD + ts.SCORE_TYPE_FIT)
    if not me.is_card and classes & {ts.KEYWORD_SELF_STRONG, ts.KEYWORD_SELF_WEAK}:
        pool = [a for a in others if not a.is_card]
        return _unique_target(pool, ("KEYWORD_SELF", "TYPE_FIT"), ts.SCORE_KEYWORD + ts.SCORE_TYPE_FIT)
    return None


def _unique_target(pool: list[AccountInfo], reasons: tuple[str, ...], base_score: int) -> RowMatch | None:
    if not pool:
        return None
    if len(pool) > 1:
        return RowMatch(status=STATUS_SUGGESTED, score=base_score, reasons=(*reasons, "AMBIGUOUS_TARGET"))
    return RowMatch(
        status=STATUS_SUGGESTED,
        account_id=pool[0].id,
        score=base_score + ts.SCORE_UNIQUE_TARGET,
        reasons=(*reasons, "UNIQUE_TARGET"),
    )


def unique_last4(accounts: dict[str, AccountInfo]) -> dict[str, str | None]:
    """Account id to last four digits, leaving out digits that more than one own account shares."""
    counts: dict[str, int] = {}
    for account in accounts.values():
        if account.last4:
            counts[account.last4] = counts.get(account.last4, 0) + 1
    return {a.id: a.last4 if a.last4 and counts[a.last4] == 1 else None for a in accounts.values()}


# ------------------------------------------------------- commit-time lookups


def find_linked_duplicate(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    direction: str,
    amount_minor: int,
    external_reference: str | None,
    dedup_fingerprint: str,
    exclude_statement_id: str | None = None,
) -> str | None:
    """Transaction a previously COMMITTED statement row of this account was linked to, if it repeats.

    Covers rows that were linked to a transfer or reversal booked on the other account, which
    ``find_duplicate_transaction`` cannot see because that transaction belongs to another account.
    """
    row = conn.execute(
        "SELECT r.committed_transaction_id FROM statement_rows r JOIN statements s ON s.id = r.statement_id "
        "WHERE s.account_id = ? AND r.row_status = 'COMMITTED' AND r.committed_transaction_id IS NOT NULL "
        "AND (? IS NULL OR r.statement_id != ?) "
        "AND ((? IS NOT NULL AND r.external_reference = ? AND r.amount_minor = ? AND r.direction = ?) "
        "OR r.dedup_fingerprint = ?) ORDER BY r.id LIMIT 1",
        (
            account_id,
            exclude_statement_id,
            exclude_statement_id,
            external_reference,
            external_reference,
            amount_minor,
            direction,
            dedup_fingerprint,
        ),
    ).fetchone()
    return None if row is None else row["committed_transaction_id"]


def find_counterpart(
    conn: sqlite3.Connection, account_id: str, target_id: str, row: StageRow
) -> tuple[ts.Item | None, int]:
    """(counterpart, candidate count) on ``target_id`` for a row whose target the user confirmed.

    Only candidates inside the transfer window count, and the counterpart is returned only when it
    is the unique best: it must beat the runner-up by AUTO_MARGIN. Otherwise None, so the caller
    posts the transfer alone instead of reversing a credit that may belong to something else.
    """
    accounts = load_accounts(conn)
    me = accounts.get(account_id)
    if me is None or target_id not in accounts:
        return None, 0
    margin = timedelta(days=ts.MAX_REVIEW_GAP_DAYS)
    counterparts, _ = committed_items(conn, account_id, accounts, row.tx_date - margin, row.tx_date + margin)
    mine = _staged_item(me, row)
    ctx = ts.MatchContext(frozenset(), {})
    scored: list[tuple[int, int, str, ts.Item]] = []
    for item in counterparts:
        if item.account_id != target_id:
            continue
        debit, credit = (mine, item) if row.direction == "DEBIT" else (item, mine)
        pair = ts.score_pair(debit, credit, ctx)
        if pair is not None and pair.auto_allowed:
            scored.append((-pair.score, pair.gap_days, item.key, item))
    scored.sort()
    if not scored:
        return None, 0
    runner_up_gap = scored[1][0] - scored[0][0] if len(scored) > 1 else ts.AUTO_MARGIN
    return (scored[0][3] if runner_up_gap >= ts.AUTO_MARGIN else None), len(scored)


def find_reversal_target(
    conn: sqlite3.Connection, account_id: str, amount_minor: int, credit_date: date
) -> sqlite3.Row | None:
    """Nearest live debit on the account that a reversal credit of this exact amount cancels."""
    window = timedelta(days=ts.TRANSFER_WINDOW_DAYS)
    marks = ",".join("?" * len(_REVERSIBLE_ENTRY_TYPES))
    rows = conn.execute(
        _COMMITTED_SQL + " AND t.account_id = ? AND t.direction = 'DEBIT' AND t.amount_minor = ? "  # noqa: S608
        f"AND e.entry_type IN ({marks})",
        (
            (credit_date - window).isoformat(),
            credit_date.isoformat(),
            account_id,
            amount_minor,
            *_REVERSIBLE_ENTRY_TYPES,
        ),
    ).fetchall()
    if not rows:
        return None
    return max(
        rows,
        key=lambda r: (-(credit_date - date.fromisoformat(r["transaction_date"])).days, r["id"]),
    )
