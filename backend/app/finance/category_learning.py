"""Learn a merchant's default category from the owner's category corrections.

Every correction of an EXPENSE is logged in ``category_corrections``; a transaction corrected again
moves to the newest position. Rule for the merchant of the corrected transaction:

- A merchant with no default, or the uncategorised default, takes the new category at the first
  correction, and that correction is marked as having taught the default.
- A merchant with a real default switches only when its two newest live corrections, this one
  included, are both in the new category, so one odd purchase does not move a shop.
- If the correction that taught the default is undone (a mis-tap), and no other live correction of
  the shop exists, the default goes back to the previous category, or to none when the new category
  is uncategorised. Live means the transaction is not SUPERSEDED.

Statement rows teach when their committed row was changed on review. Imports and income teach nothing
else.
"""

import sqlite3

from app.database import seed

CORRECTIONS_TO_SWITCH = 2
_UNCATEGORIZED = seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID
_LIVE_CORRECTIONS_FROM = (
    "FROM category_corrections c JOIN transactions t ON t.id = c.transaction_id "
    "WHERE t.merchant_id = ? AND t.transaction_type = 'EXPENSE' AND t.review_status != 'SUPERSEDED'"
)


def record_correction(
    conn: sqlite3.Connection, transaction_id: str, previous_category_id: str | None
) -> bool:
    """Log a correction of transaction_id and apply the rule above; True when the merchant default changed.

    Call it inside the caller's transaction, after the transaction's category has changed.
    previous_category_id is the category it had before the correction (None for a statement commit).
    """
    row = conn.execute(
        "SELECT merchant_id, category_id, transaction_type FROM transactions WHERE id = ?", (transaction_id,)
    ).fetchone()
    if row is None or row["transaction_type"] != "EXPENSE":
        return False
    taught = _log_correction(conn, transaction_id)
    merchant_id = row["merchant_id"]
    if merchant_id is None:
        return False
    new_category = row["category_id"]
    current = _merchant_default(conn, merchant_id)
    if taught and current == previous_category_id and not _has_other_live(conn, merchant_id, transaction_id):
        _set_default(conn, merchant_id, None if new_category == _UNCATEGORIZED else new_category)
        return True
    if new_category == _UNCATEGORIZED or current == new_category:
        return False
    if current in (None, _UNCATEGORIZED):
        _set_default(conn, merchant_id, new_category)
        conn.execute(
            "UPDATE category_corrections SET taught_default = 1 WHERE transaction_id = ?", (transaction_id,)
        )
        return True
    if not _newest_all_in(conn, merchant_id, new_category):
        return False
    _set_default(conn, merchant_id, new_category)
    return True


def _log_correction(conn: sqlite3.Connection, transaction_id: str) -> bool:
    """Move the transaction to the newest log position, keeping its taught flag; returns that flag."""
    previous = conn.execute(
        "SELECT taught_default FROM category_corrections WHERE transaction_id = ?", (transaction_id,)
    ).fetchone()
    taught = previous is not None and previous["taught_default"] == 1
    conn.execute("DELETE FROM category_corrections WHERE transaction_id = ?", (transaction_id,))
    conn.execute(
        "INSERT INTO category_corrections (transaction_id, taught_default) VALUES (?, ?)",
        (transaction_id, 1 if taught else 0),
    )
    return taught


def _merchant_default(conn: sqlite3.Connection, merchant_id: str) -> str | None:
    row = conn.execute("SELECT default_category_id FROM merchants WHERE id = ?", (merchant_id,)).fetchone()
    return row["default_category_id"]


def _set_default(conn: sqlite3.Connection, merchant_id: str, category_id: str | None) -> None:
    conn.execute("UPDATE merchants SET default_category_id = ? WHERE id = ?", (category_id, merchant_id))


def _has_other_live(conn: sqlite3.Connection, merchant_id: str, transaction_id: str) -> bool:
    row = conn.execute(
        f"SELECT 1 {_LIVE_CORRECTIONS_FROM} AND t.id != ? LIMIT 1",  # noqa: S608
        (merchant_id, transaction_id),
    ).fetchone()
    return row is not None


def _newest_all_in(conn: sqlite3.Connection, merchant_id: str, category_id: str) -> bool:
    """True when the CORRECTIONS_TO_SWITCH newest live corrections are all in category_id."""
    rows = conn.execute(
        f"SELECT t.category_id {_LIVE_CORRECTIONS_FROM} ORDER BY c.id DESC LIMIT ?",  # noqa: S608
        (merchant_id, CORRECTIONS_TO_SWITCH),
    ).fetchall()
    return len(rows) == CORRECTIONS_TO_SWITCH and all(row["category_id"] == category_id for row in rows)
