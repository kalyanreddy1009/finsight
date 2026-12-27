"""The "Keep private from AI" rules, used by everything an AI model can read.

A category is private when ``is_sensitive_private`` is set. The app's own screens never use these
rules: hiding applies only to the chat assistant, the monthly insight and the MCP tools. With no private
category every helper here leaves its input unchanged.
"""

import sqlite3
from collections.abc import Collection
from typing import Any

Record = dict[str, Any]

PRIVATE_NAME = "Private"
PRIVATE_NOTE = "Categories marked private are left out or shown only as one combined amount."
BASIS_POINTS = 10_000

PRIVATE_LEDGER_IDS_SQL = "SELECT ledger_account_id FROM categories WHERE is_sensitive_private = 1"
# A transaction is private when its category is, when it is linked to such a transaction (a refund), when
# it reverses either of those, or when it may repay a split of one. A split keeps a link to its latest
# repayment only, so once a private split was repaid, every repayment not linked to an open split is private.
# The schema records no other replacement link: a superseded row is reached through its reversal.
PRIVATE_TX_IDS_SQL = (
    "WITH direct AS (SELECT t.id, t.journal_entry_id FROM transactions t "
    "JOIN categories c ON c.id = t.category_id WHERE c.is_sensitive_private = 1), "
    "linked AS (SELECT id, journal_entry_id FROM direct "
    "UNION SELECT t.id, t.journal_entry_id FROM direct d "
    "JOIN transactions t ON t.linked_transaction_id = d.id) "
    "SELECT id FROM linked "
    "UNION SELECT r.id FROM linked p "
    "JOIN journal_entries e ON e.reverses_journal_entry_id = p.journal_entry_id "
    "JOIN transactions r ON r.journal_entry_id = e.id "
    "UNION SELECT t.id FROM journal_entries e JOIN transactions t ON t.journal_entry_id = e.id "
    "WHERE e.entry_type = 'REIMBURSEMENT_SETTLEMENT' "
    "AND EXISTS (SELECT 1 FROM reimbursable_splits s WHERE s.settlement_transaction_id IS NOT NULL "
    "AND s.transaction_id IN (SELECT id FROM linked)) "
    "AND t.id NOT IN (SELECT s.settlement_transaction_id FROM reimbursable_splits s "
    "WHERE s.settlement_transaction_id IS NOT NULL AND s.transaction_id NOT IN (SELECT id FROM linked))"
)
# Hidden merchants: every use is private, or there is no use yet and the default category or a bill is.
_HIDDEN_MERCHANTS_SQL = (
    f"WITH private_tx(id) AS ({PRIVATE_TX_IDS_SQL}), "  # noqa: S608
    "used AS (SELECT merchant_id, "
    "MAX(id IN (SELECT id FROM private_tx)) AS private_use, "
    "MAX(id NOT IN (SELECT id FROM private_tx) AND review_status != 'SUPERSEDED') AS open_use "
    "FROM transactions WHERE merchant_id IS NOT NULL GROUP BY merchant_id) "
    "SELECT m.id, m.canonical_name FROM merchants m "
    "LEFT JOIN categories d ON d.id = m.default_category_id LEFT JOIN used u ON u.merchant_id = m.id "
    "WHERE COALESCE(u.open_use, 0) = 0 AND (d.is_sensitive_private = 1 OR u.private_use = 1 "
    "OR EXISTS (SELECT 1 FROM recurring_rules r JOIN categories c ON c.id = r.category_id "
    "WHERE r.merchant_id = m.id AND c.is_sensitive_private = 1)) "
    "ORDER BY m.canonical_name, m.id"
)


def private_category_ids(conn: sqlite3.Connection) -> frozenset[str]:
    rows = conn.execute("SELECT id FROM categories WHERE is_sensitive_private = 1")
    return frozenset(row[0] for row in rows)


def hidden_merchants(conn: sqlite3.Connection) -> dict[str, str]:
    """Merchant id to name, for the merchants a model must not be told about."""
    return {row[0]: row[1] for row in conn.execute(_HIDDEN_MERCHANTS_SQL)}


def with_note(payload: Record, private_ids: Collection[str]) -> Record:
    """Adds the constant note whenever any private category exists, whether or not a call hid anything."""
    return {**payload, "private_note": PRIVATE_NOTE} if private_ids else payload


def without_private(items: list[Record], private_ids: Collection[str]) -> list[Record]:
    return [item for item in items if item["category_id"] not in private_ids]


def without_private_bills(
    conn: sqlite3.Connection, bills: list[Record], private_ids: Collection[str]
) -> list[Record]:
    """Leaves out bills in a private category, and bills of a merchant whose payments are all private."""
    if not private_ids:
        return bills
    hidden = hidden_merchants(conn)
    return [bill for bill in without_private(bills, private_ids) if bill["merchant_id"] not in hidden]


def merge_private_categories(
    items: list[Record], private_ids: Collection[str], total_minor: int
) -> list[Record]:
    """The category breakdown with all private rows summed into one, in the usual largest-first order."""
    private = [item for item in items if item["category_id"] in private_ids]
    if not private:
        return items
    sums = {key: sum(item[key] for item in private) for key in private[0] if key.endswith("_minor")}
    share = sums["spent_minor"] * BASIS_POINTS // total_minor if total_minor > 0 else 0
    combined = {**private[0], **sums, "category_id": None, "name": PRIVATE_NAME, "share_bp": share}
    merged = [*without_private(items, private_ids), combined]
    return sorted(merged, key=lambda c: (-c["spent_minor"], c["name"], c["category_id"] or ""))
