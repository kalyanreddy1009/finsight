"""Saved PDF passwords per account. Only the encrypted rule is ever read or written here."""

import sqlite3

from app.database.session import transaction


def get_encrypted(conn: sqlite3.Connection, account_id: str) -> str | None:
    row = conn.execute("SELECT encrypted_pdf_password FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return None if row is None else row[0]


def has_saved(conn: sqlite3.Connection, account_id: str) -> bool | None:
    """None when the account does not exist."""
    row = conn.execute(
        "SELECT encrypted_pdf_password IS NOT NULL FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    return None if row is None else bool(row[0])


def save_encrypted(conn: sqlite3.Connection, account_id: str, encrypted_hex: str) -> bool:
    """False when nothing was saved because the account is closed or missing."""
    # Does not touch accounts.version: the password is not part of the account record.
    with transaction(conn):
        cursor = conn.execute(
            "UPDATE accounts SET encrypted_pdf_password = ? WHERE id = ? AND is_active = 1",
            (encrypted_hex, account_id),
        )
        return cursor.rowcount > 0


def forget(conn: sqlite3.Connection, account_id: str) -> bool:
    """False when the account does not exist. Forgetting when nothing is saved is not an error."""
    with transaction(conn):
        cursor = conn.execute("UPDATE accounts SET encrypted_pdf_password = NULL WHERE id = ?", (account_id,))
        return cursor.rowcount > 0
