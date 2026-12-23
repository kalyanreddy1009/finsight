"""Migration 0010 adds the split request hash and keeps posted entries frozen."""

import shutil
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from app.database import seed
from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect
from app.finance import chart
from app.finance.ledger_service import LedgerService, SplitShareSpec

DAY = date(2026, 11, 12)


def _copy_migrations(target: Path, up_to: str) -> None:
    target.mkdir(exist_ok=True)
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name[:4] <= up_to:
            shutil.copy(path, target / path.name)


@pytest.fixture
def old_database(tmp_path: Path) -> sqlite3.Connection:
    migrations = tmp_path / "migrations"
    _copy_migrations(migrations, "0009")
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, migrations)
    seed.seed_system_accounts(conn)
    yield conn
    conn.close()


def _accounts(conn: sqlite3.Connection) -> tuple[str, str]:
    bank = chart.create_account(conn, name="Bank", account_class="ASSET", account_subtype="BANK_SAVINGS")
    dining, _ = chart.create_category(conn, name="Dining", category_type="EXPENSE")
    return bank, dining


def _entry_row(conn: sqlite3.Connection, tx_id: str) -> dict:
    return dict(
        conn.execute(
            "SELECT e.* FROM journal_entries e JOIN transactions t ON t.journal_entry_id = e.id "
            "WHERE t.id = ?",
            (tx_id,),
        ).fetchone()
    )


def test_migration_0010_leaves_posted_entry_unchanged_with_null_hash(
    tmp_path: Path, old_database: sqlite3.Connection
) -> None:
    conn = old_database
    bank, dining = _accounts(conn)
    tx = LedgerService(conn).record_expense(
        source_account_id=bank, category_id=dining, amount_minor=1000, tx_date=DAY, idempotency_key="e"
    )
    before = _entry_row(conn, tx)

    _copy_migrations(tmp_path / "migrations", "0010")
    assert apply_migrations(conn, tmp_path / "migrations") == ["0010_split_request_hash"]

    after = _entry_row(conn, tx)
    assert after == {**before, "split_request_hash": None}


def test_posted_entry_split_request_hash_is_frozen_after_0010(
    tmp_path: Path, old_database: sqlite3.Connection
) -> None:
    conn = old_database
    _copy_migrations(tmp_path / "migrations", "0010")
    apply_migrations(conn, tmp_path / "migrations")
    bank, dining = _accounts(conn)
    tx = LedgerService(conn).record_expense(
        source_account_id=bank, category_id=dining, amount_minor=1000, tx_date=DAY,
        idempotency_key="split", splits=[SplitShareSpec("Asha", None, 400)],
    )  # fmt: skip
    entry = _entry_row(conn, tx)["id"]
    assert _entry_row(conn, tx)["split_request_hash"] is not None

    with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY_ERROR"):
        conn.execute("UPDATE journal_entries SET split_request_hash = 'changed' WHERE id = ?", (entry,))


def test_provisional_entry_still_becomes_committed_after_0010(
    tmp_path: Path, old_database: sqlite3.Connection
) -> None:
    conn = old_database
    _copy_migrations(tmp_path / "migrations", "0010")
    apply_migrations(conn, tmp_path / "migrations")
    bank, dining = _accounts(conn)
    tx = LedgerService(conn).record_expense(
        source_account_id=bank, category_id=dining, amount_minor=1000, tx_date=DAY,
        idempotency_key="prov", is_provisional=True,
    )  # fmt: skip
    entry = _entry_row(conn, tx)["id"]

    conn.execute("UPDATE journal_entries SET is_provisional = 0 WHERE id = ?", (entry,))

    assert _entry_row(conn, tx)["is_provisional"] == 0
