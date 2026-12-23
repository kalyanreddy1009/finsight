"""Migration 0008 links existing card EMI accounts to their card by id."""

import shutil
import sqlite3
from pathlib import Path

import pytest

from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect
from app.finance import chart

LATER = "2026-02-01T00:00:00.000Z"
EARLIER = "2026-01-01T00:00:00.000Z"


def _copy_migrations(target: Path, up_to: str) -> None:
    target.mkdir(exist_ok=True)
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= up_to:
            shutil.copy(path, target / path.name)


def _loan(conn: sqlite3.Connection, name: str, created_at: str) -> str:
    account_id = chart.create_account(
        conn, name=name, account_class="LIABILITY", account_subtype="LOAN_PERSONAL"
    )
    conn.execute("UPDATE accounts SET created_at = ? WHERE id = ?", (created_at, account_id))
    return account_id


@pytest.fixture
def old_database(tmp_path: Path) -> sqlite3.Connection:
    migrations = tmp_path / "migrations"
    _copy_migrations(migrations, "0007")
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, migrations)
    yield conn
    conn.close()


def test_backfill_links_each_card_to_its_earliest_emi_account(
    tmp_path: Path, old_database: sqlite3.Connection
) -> None:
    conn = old_database
    card = chart.create_account(
        conn, name="Old Card", account_class="LIABILITY", account_subtype="CREDIT_CARD"
    )
    first = _loan(conn, "Old Card EMI", EARLIER)
    duplicate = _loan(conn, "Old Card EMI", LATER)
    orphan = _loan(conn, "Gone Card EMI", EARLIER)

    _copy_migrations(tmp_path / "migrations", "0008")
    assert apply_migrations(conn, tmp_path / "migrations") == ["0008_emi_account_link"]

    links = dict(conn.execute("SELECT id, emi_card_id FROM accounts WHERE account_subtype = 'LOAN_PERSONAL'"))
    assert links == {first: card, duplicate: None, orphan: None}
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE accounts SET emi_card_id = ? WHERE id = ?", (card, duplicate))


def test_backfill_never_links_to_an_account_that_is_not_a_card(
    tmp_path: Path, old_database: sqlite3.Connection
) -> None:
    conn = old_database
    savings = chart.create_account(conn, name="HDFC", account_class="ASSET", account_subtype="BANK_SAVINGS")
    conn.execute("UPDATE accounts SET created_at = ? WHERE id = ?", (EARLIER, savings))
    card = chart.create_account(conn, name="HDFC", account_class="LIABILITY", account_subtype="CREDIT_CARD")
    loan = _loan(conn, "HDFC EMI", LATER)

    _copy_migrations(tmp_path / "migrations", "0008")
    apply_migrations(conn, tmp_path / "migrations")

    linked = conn.execute("SELECT emi_card_id FROM accounts WHERE id = ?", (loan,)).fetchone()[0]
    assert linked == card
