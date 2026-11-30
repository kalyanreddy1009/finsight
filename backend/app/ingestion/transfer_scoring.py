"""Pure scoring and 1:1 assignment of own-account transfer pairs.

No database access. A *pair* is one DEBIT item (money left an account) and one CREDIT item (money
entered a different account) of the same exact amount. Every candidate pair gets an integer score,
and ``assign_pairs`` picks the highest-total set of pairs in which no item appears twice.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

TRANSFER_WINDOW_DAYS = 3
MAX_REVIEW_GAP_DAYS = 7  # beyond the window a pair may still be suggested, never auto-paired

SCORE_AMOUNT_EXACT = 40
SCORE_DATE_GAP = (30, 25, 20, 15)  # indexed by the gap in days, 0..TRANSFER_WINDOW_DAYS
SCORE_LAST4 = 30
SCORE_OWN_VPA = 30
SCORE_KEYWORD = 20
SCORE_TYPE_FIT = 10
SCORE_COMMITTED_COUNTERPART = 10
SCORE_ALREADY_BOOKED = 40
SCORE_UNIQUE_TARGET = 30  # unpaired row pointing at one own account: tops out below AUTO_THRESHOLD
SCORE_WEAK_KEYWORD = 5  # generic bill-payment words; never lifts a pair from REVIEW to AUTO
PENALTY_CASHBACK = 40

AUTO_THRESHOLD = 80
REVIEW_THRESHOLD = 55
AUTO_MARGIN = 15  # the best pair must beat the runner-up of either side by this much

SOURCE_STAGED = "STAGED"
SOURCE_STANDARD = "STANDARD"  # a committed expense/income transaction
SOURCE_BOOKED = "BOOKED"  # the unclaimed side of an already-booked transfer
CARD_SUBTYPE = "CREDIT_CARD"

CARD_PAYMENT_KEYWORDS = ("CC PAYMENT", "CREDIT CARD", "CARD PAYMENT")
# Generic words used for any bill payment (and by cards for any credit): a tiny boost for a pair that
# already has a real counterpart, never a signal on their own.
CARD_WEAK_KEYWORDS = ("PAYMENT RECEIVED", "THANK YOU", "AUTOPAY", "BILLDESK", "BBPS")
SELF_STRONG_KEYWORDS = ("SELF", "OWN ACCOUNT")
SELF_WEAK_KEYWORDS = ("TRANSFER TO", "TRANSFER FROM")
REVERSAL_KEYWORDS = ("REV", "REVERSAL", "REVERSED", "FAILED", "RETURN", "RETURNED", "REFUND OF FAILED")
CASHBACK_KEYWORDS = ("CASHBACK", "CASH BACK", "REWARD")

KEYWORD_CC = "CC"
KEYWORD_CC_WEAK = "CC_WEAK"
KEYWORD_SELF_STRONG = "SELF_STRONG"
KEYWORD_SELF_WEAK = "SELF_WEAK"


def _keyword_regex(words: Sequence[str]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b")


_CC_RE = _keyword_regex(CARD_PAYMENT_KEYWORDS)
_CC_WEAK_RE = _keyword_regex(CARD_WEAK_KEYWORDS)
_SELF_STRONG_RE = _keyword_regex(SELF_STRONG_KEYWORDS)
_SELF_WEAK_RE = _keyword_regex(SELF_WEAK_KEYWORDS)
_REVERSAL_RE = _keyword_regex(REVERSAL_KEYWORDS)
_CASHBACK_RE = _keyword_regex(CASHBACK_KEYWORDS)
# Four digits only count right after a card/account marker: CARD, A/C, ACCT, X, XX..., ****.
_LAST4_RE = re.compile(r"(?:\bCARD|\bA/C|\bACCT|(?<![A-Z0-9])X+|\*+)[\s:#.\-]*(\d{4})(?!\d)")
_TRAILING_DIGITS_RE = re.compile(r"(\d{4})\D*$")


def keyword_classes(text: str) -> frozenset[str]:
    """Which transfer keyword groups a narration (any case) contains."""
    upper = text.upper()
    return frozenset(
        name
        for name, pattern in (
            (KEYWORD_CC, _CC_RE),
            (KEYWORD_CC_WEAK, _CC_WEAK_RE),
            (KEYWORD_SELF_STRONG, _SELF_STRONG_RE),
            (KEYWORD_SELF_WEAK, _SELF_WEAK_RE),
        )
        if pattern.search(upper)
    )


def has_reversal_keyword(text: str) -> bool:
    return _REVERSAL_RE.search(text.upper()) is not None


def has_cashback_keyword(text: str) -> bool:
    return _CASHBACK_RE.search(text.upper()) is not None


def masked_last4(account_number_masked: str | None) -> str | None:
    """The last four digits of a masked account/card number, if it ends in four digits."""
    match = _TRAILING_DIGITS_RE.search(account_number_masked or "")
    return match.group(1) if match else None


def mentions_last4(text: str, last4: str | None) -> bool:
    return last4 is not None and last4 in _LAST4_RE.findall(text.upper())


@dataclass(frozen=True)
class Item:
    key: str
    account_id: str
    subtype: str
    direction: str  # 'DEBIT' | 'CREDIT'
    amount_minor: int
    tx_date: date
    text: str = ""
    vpa: str | None = None
    source: str = SOURCE_STAGED
    ref: str | None = None  # committed transaction id the item stands for


@dataclass(frozen=True)
class MatchContext:
    own_vpas: frozenset[str] = frozenset()
    last4_by_account: Mapping[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class PairScore:
    score: int
    reasons: tuple[str, ...]
    auto_allowed: bool
    gap_days: int


@dataclass(frozen=True)
class Assignment:
    debit_key: str
    credit_key: str
    score: int
    reasons: tuple[str, ...]
    gap_days: int
    auto: bool
    ambiguous: bool


def _signal_points(debit: Item, credit: Item, ctx: MatchContext) -> tuple[int, list[str]]:
    points, reasons = 0, []
    classes = keyword_classes(debit.text) | keyword_classes(credit.text)
    both_plain = debit.subtype != CARD_SUBTYPE and credit.subtype != CARD_SUBTYPE
    if KEYWORD_CC in classes:
        points += SCORE_KEYWORD
        reasons.append("KEYWORD_CC")
        if credit.subtype == CARD_SUBTYPE:
            points += SCORE_TYPE_FIT
            reasons.append("TYPE_FIT")
    elif classes & {KEYWORD_SELF_STRONG, KEYWORD_SELF_WEAK}:
        points += SCORE_KEYWORD
        reasons.append("KEYWORD_SELF")
        if both_plain:
            points += SCORE_TYPE_FIT
            reasons.append("TYPE_FIT")
    if mentions_last4(debit.text, ctx.last4_by_account.get(credit.account_id)) or mentions_last4(
        credit.text, ctx.last4_by_account.get(debit.account_id)
    ):
        points += SCORE_LAST4
        reasons.append("LAST4")
    if debit.vpa is not None and debit.vpa in ctx.own_vpas:
        points += SCORE_OWN_VPA
        reasons.append("OWN_VPA")
    if has_cashback_keyword(debit.text) or has_cashback_keyword(credit.text):
        points -= PENALTY_CASHBACK
        reasons.append("CASHBACK_PENALTY")
    return points, reasons


def score_pair(debit: Item, credit: Item, ctx: MatchContext) -> PairScore | None:
    """Score one candidate pair, or None when it is not a legal pair or scores too low."""
    legal = (
        debit.direction == "DEBIT"
        and credit.direction == "CREDIT"
        and debit.account_id != credit.account_id
        and debit.amount_minor == credit.amount_minor
        and debit.subtype != CARD_SUBTYPE  # a card never sends money
        and SOURCE_STAGED in (debit.source, credit.source)
    )
    gap = abs((debit.tx_date - credit.tx_date).days)
    if not legal or gap > MAX_REVIEW_GAP_DAYS:
        return None
    in_window = gap <= TRANSFER_WINDOW_DAYS
    score = SCORE_AMOUNT_EXACT + (SCORE_DATE_GAP[gap] if in_window else 0)
    reasons = ["AMOUNT_EXACT", f"DATE_GAP_{gap}" if in_window else "DATE_GAP_OUT_OF_WINDOW"]
    if SOURCE_STANDARD in (debit.source, credit.source):
        score += SCORE_COMMITTED_COUNTERPART
        reasons.append("COMMITTED_COUNTERPART")
    if SOURCE_BOOKED in (debit.source, credit.source):
        score += SCORE_ALREADY_BOOKED
        reasons.append("ALREADY_BOOKED")
    points, extra = _signal_points(debit, credit, ctx)
    score += points
    score, weak = _with_weak_boost(score, debit, credit)
    if score < REVIEW_THRESHOLD:
        return None
    return PairScore(score, tuple(reasons + extra + weak), in_window, gap)


def _with_weak_boost(score: int, debit: Item, credit: Item) -> tuple[int, list[str]]:
    """Add the generic-keyword boost, capped just below AUTO so it can never decide AUTO alone."""
    classes = keyword_classes(debit.text) | keyword_classes(credit.text)
    if KEYWORD_CC_WEAK not in classes or KEYWORD_CC in classes:
        return score, []
    boosted = score + SCORE_WEAK_KEYWORD
    if score < AUTO_THRESHOLD:
        boosted = min(boosted, AUTO_THRESHOLD - 1)
    return boosted, ["KEYWORD_CC_WEAK"]


# ------------------------------------------------------------------ assignment

# Exact solving is bounded by the smaller side, the larger side and the state count; anything bigger
# falls back to a deterministic greedy pass.
_MAX_EXACT_SMALL_SIDE = 12
_MAX_EXACT_LARGE_SIDE = 40
_MAX_EXACT_STATES = 60_000


@dataclass(frozen=True)
class _Edge:
    debit: str
    credit: str
    pair: PairScore


def _candidate_edges(items: Sequence[Item], ctx: MatchContext) -> list[_Edge]:
    credits_by_amount: dict[int, list[Item]] = {}
    for item in items:
        if item.direction == "CREDIT":
            credits_by_amount.setdefault(item.amount_minor, []).append(item)
    edges = []
    for debit in items:
        if debit.direction != "DEBIT":
            continue
        for credit in credits_by_amount.get(debit.amount_minor, ()):
            pair = score_pair(debit, credit, ctx)
            if pair is not None:
                edges.append(_Edge(debit.key, credit.key, pair))
    return edges


def _components(edges: Sequence[_Edge]) -> list[list[_Edge]]:
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        while parent.setdefault(node, node) != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for edge in edges:
        parent[find(edge.debit)] = find(edge.credit)
    groups: dict[str, list[_Edge]] = {}
    for edge in edges:
        groups.setdefault(find(edge.debit), []).append(edge)
    return [groups[k] for k in sorted(groups)]


def _solve_greedy(edges: Sequence[_Edge]) -> list[_Edge]:
    chosen: list[_Edge] = []
    used: set[str] = set()
    for edge in sorted(edges, key=lambda e: (-e.pair.score, e.pair.gap_days, e.debit, e.credit)):
        if edge.debit not in used and edge.credit not in used:
            chosen.append(edge)
            used.update((edge.debit, edge.credit))
    return chosen


def _solve_exact(edges: Sequence[_Edge]) -> list[_Edge]:
    """Exact maximum-score matching; the bitmask is over the SMALLER side of the component."""
    debits = {e.debit for e in edges}
    credits = {e.credit for e in edges}
    mask_on_credits = len(credits) <= len(debits)

    def row_of(edge: _Edge) -> str:
        return edge.debit if mask_on_credits else edge.credit

    def col_of(edge: _Edge) -> str:
        return edge.credit if mask_on_credits else edge.debit

    rows = sorted(debits if mask_on_credits else credits)
    col_bit = {c: 1 << i for i, c in enumerate(sorted(credits if mask_on_credits else debits))}
    by_row: dict[str, list[_Edge]] = {r: [] for r in rows}
    for edge in sorted(edges, key=lambda e: (e.pair.gap_days, col_of(e))):
        by_row[row_of(edge)].append(edge)
    memo: dict[tuple[int, int], tuple[tuple[int, int], tuple[_Edge, ...]]] = {}

    def best(index: int, used: int) -> tuple[tuple[int, int], tuple[_Edge, ...]]:
        if index == len(rows):
            return (0, 0), ()
        cached = memo.get((index, used))
        if cached is not None:
            return cached
        result = best(index + 1, used)  # leave this row unpaired
        for edge in by_row[rows[index]]:
            bit = col_bit[col_of(edge)]
            if used & bit:
                continue
            (score, neg_gap), rest = best(index + 1, used | bit)
            value = (score + edge.pair.score, neg_gap - edge.pair.gap_days)
            if value > result[0]:
                result = (value, (edge, *rest))
        memo[(index, used)] = result
        return result

    return list(best(0, 0)[1])


def _solve_component(edges: Sequence[_Edge]) -> list[_Edge]:
    sides = sorted((len({e.debit for e in edges}), len({e.credit for e in edges})))
    smaller, larger = sides
    within_budget = (
        smaller <= _MAX_EXACT_SMALL_SIDE
        and larger <= _MAX_EXACT_LARGE_SIDE
        and larger * 2**smaller <= _MAX_EXACT_STATES
    )
    return _solve_exact(edges) if within_budget else _solve_greedy(edges)


def assign_pairs(items: Sequence[Item], ctx: MatchContext) -> list[Assignment]:
    """Highest-total-score 1:1 pairing of the items; ties break by date gap then key.

    A pair is AUTO only when it scores at least AUTO_THRESHOLD, lies inside the date window and
    beats the best other candidate of either of its two items by at least AUTO_MARGIN. A pair with
    a close runner-up is flagged ambiguous: the caller must not pick a side for the user.
    """
    edges = _candidate_edges(items, ctx)
    by_node: dict[str, list[_Edge]] = {}
    for edge in edges:
        by_node.setdefault(edge.debit, []).append(edge)
        by_node.setdefault(edge.credit, []).append(edge)
    assignments: list[Assignment] = []
    for component in _components(edges):
        for edge in _solve_component(component):
            others = [
                e.pair.score for node in (edge.debit, edge.credit) for e in by_node[node] if e is not edge
            ]
            ambiguous = bool(others) and edge.pair.score - max(others) < AUTO_MARGIN
            auto = edge.pair.auto_allowed and edge.pair.score >= AUTO_THRESHOLD and not ambiguous
            assignments.append(
                Assignment(
                    edge.debit,
                    edge.credit,
                    edge.pair.score,
                    edge.pair.reasons,
                    edge.pair.gap_days,
                    auto,
                    ambiguous,
                )  # fmt: skip
            )
    return sorted(assignments, key=lambda a: (a.debit_key, a.credit_key))


# -------------------------------------------------------------- reversal pairs


def find_reversal_pairs(items: Sequence[Item]) -> list[tuple[str, str]]:
    """(original_debit_key, reversal_credit_key) for failed or reversed payments on ONE account.

    A staged credit whose narration carries a reversal keyword cancels the nearest earlier (or
    same-day) debit of the same exact amount on the same account within the transfer window.
    Each debit is used at most once, so a double debit with one refund leaves one debit standing.
    """
    debits = [i for i in items if i.direction == "DEBIT"]
    used: set[str] = set()
    pairs: list[tuple[str, str]] = []
    reversals = sorted(
        (
            i for i in items
            if i.direction == "CREDIT" and i.source == SOURCE_STAGED and has_reversal_keyword(i.text)
        ),
        key=lambda i: (i.tx_date, i.key),
    )  # fmt: skip
    for credit in reversals:
        options = [
            d for d in debits
            if d.key not in used and d.account_id == credit.account_id
            and d.amount_minor == credit.amount_minor
            and 0 <= (credit.tx_date - d.tx_date).days <= TRANSFER_WINDOW_DAYS
        ]  # fmt: skip
        if not options:
            continue
        chosen = max(options, key=lambda d: (-(credit.tx_date - d.tx_date).days, d.key))
        used.add(chosen.key)
        pairs.append((chosen.key, credit.key))
    return pairs
