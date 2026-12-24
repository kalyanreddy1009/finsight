"""Learn a merchant's default category from the owner's category corrections.

Rule: an EXPENSE with a known merchant that the owner recategorises is a correction. A merchant with
no default, or whose default is the uncategorised expense category, takes the new category at the
first correction. A merchant with a real default switches only when its two most recently corrected
different transactions are both in the new category, so one odd purchase does not move a shop.
Imports and income do not teach anything. Statement rows then pick up the default through
``rule_categorizer``.
"""

import sqlite3

from app.database import seed

CORRECTIONS_TO_SWITCH = 2
_RECATEGORIZE_PREFIX = "recategorize:%"


def learn_from_correction(conn: sqlite3.Connection, transaction_id: str) -> bool:
    """Teach the merchant of a just-corrected transaction its new category; True if its default changed.

    Call it right after a recategorisation, inside the caller's transaction.
    """
    row = conn.execute(
        "SELECT merchant_id, category_id, transaction_type FROM transactions WHERE id = ?",
        (transaction_id,),
    ).fetchone()
    if row is None or row["transaction_type"] != "EXPENSE" or row["merchant_id"] is None:
        return False
    new_category = row["category_id"]
    if new_category == seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID:
        return False
    merchant_id = row["merchant_id"]
    current_default = conn.execute(
        "SELECT default_category_id FROM merchants WHERE id = ?", (merchant_id,)
    ).fetchone()["default_category_id"]
    if current_default == new_category:
        return False
    if current_default not in (None, seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID) and not _corrections_agree(
        conn, merchant_id, transaction_id, new_category
    ):
        return False
    conn.execute(
        "UPDATE merchants SET default_category_id = ? WHERE id = ?",
        (new_category, merchant_id),
    )
    return True


def _corrections_agree(
    conn: sqlite3.Connection, merchant_id: str, transaction_id: str, new_category: str
) -> bool:
    """True when the just-corrected transaction and the latest earlier ones all sit in new_category."""
    earlier = _earlier_correction_categories(conn, merchant_id, transaction_id, CORRECTIONS_TO_SWITCH - 1)
    return len(earlier) == CORRECTIONS_TO_SWITCH - 1 and all(category == new_category for category in earlier)


def _earlier_correction_categories(
    conn: sqlite3.Connection, merchant_id: str, transaction_id: str, limit: int
) -> list[str]:
    """Current categories of the merchant's most recently corrected other transactions, newest first.

    A correction is a recategorize entry that adjusts the transaction. Each transaction counts once,
    ranked by its latest such entry's rowid, which is insertion order and never ties.
    """
    rows = conn.execute(
        "SELECT t.category_id FROM journal_entries e "
        "JOIN transactions t ON t.id = e.adjusts_transaction_id "
        "WHERE t.merchant_id = ? AND t.transaction_type = 'EXPENSE' "
        "AND t.id != ? AND e.idempotency_key LIKE ? "
        "GROUP BY t.id ORDER BY MAX(e.rowid) DESC LIMIT ?",
        (merchant_id, transaction_id, _RECATEGORIZE_PREFIX, limit),
    ).fetchall()
    return [row["category_id"] for row in rows]
