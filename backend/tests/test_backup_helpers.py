"""Shared set-up for the backup tests: a real database, a stored document and a reversible fake cipher."""

import hashlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.database.migrate import apply_migrations
from app.database.seed import seed_system_accounts
from app.database.session import connect, transaction
from app.ingestion.document_store import DocumentStore

MASTER_KEY = bytes(range(32))
DOCUMENT = b"%PDF-1.7 a bank statement"
DOCUMENT_SHA = hashlib.sha256(DOCUMENT).hexdigest()
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
NAME = "finsight-20260102T030405Z.tar.age"
FAKE_MAGIC = b"FAKE"


def fake_encrypt(source: Path, target: Path) -> None:
    target.write_bytes(FAKE_MAGIC + bytes(b ^ 0x5A for b in source.read_bytes()))


def fake_decrypt(source: Path, target: Path) -> None:
    target.write_bytes(bytes(b ^ 0x5A for b in source.read_bytes()[len(FAKE_MAGIC) :]))


def add_entry(conn, entry_id: str, amounts: tuple[int, int] = (500, -500)) -> None:
    accounts = [row[0] for row in conn.execute("SELECT id FROM accounts ORDER BY id LIMIT 2")]
    with transaction(conn):
        conn.execute(
            "INSERT INTO journal_entries (id, entry_date, entry_type, idempotency_key) "
            "VALUES (?, '2026-01-01', 'STANDARD', ?)",
            (entry_id, entry_id),
        )
        for index, (account, amount) in enumerate(zip(accounts, amounts, strict=True)):
            conn.execute(
                "INSERT INTO journal_lines (id, journal_entry_id, account_id, signed_amount_minor) "
                "VALUES (?, ?, ?, ?)",
                (f"{entry_id}-{index}", entry_id, account, amount),
            )
        conn.execute("UPDATE journal_entries SET status = 'POSTED' WHERE id = ?", (entry_id,))


def make_settings(root: Path, **changes) -> Settings:
    """A migrated database with one posted entry, one statement and its encrypted document."""
    data = root / "data"
    data.mkdir()
    (root / "backups").mkdir()  # backups are never written to a folder that does not exist
    docs = root / "docs_store"
    storage_path = DocumentStore(docs, MASTER_KEY).save(DOCUMENT, DOCUMENT_SHA)
    with closing(connect(data / "live.db")) as conn:
        apply_migrations(conn)
        seed_system_accounts(conn)
        add_entry(conn, "entry-1")
        account = conn.execute("SELECT id FROM accounts LIMIT 1").fetchone()[0]
        conn.execute(
            "INSERT INTO statements (id, account_id, statement_kind, original_filename, file_hash_sha256, "
            "layout_fingerprint, parser_name, parser_version, storage_path, statement_start_date, "
            "statement_end_date, opening_balance_minor, closing_balance_minor, processing_status) "
            "VALUES ('s1', ?, 'CSV', 'a.csv', ?, 'f', 'p', '1', ?, '2026-01-01', '2026-01-31', 0, 0, "
            "'APPROVED')",
            (account, DOCUMENT_SHA, storage_path),
        )
    values = {
        "db_path": str(data / "live.db"),
        "db_driver": "sqlite",
        "docs_dir": str(docs),
        "master_key": MASTER_KEY.hex(),
        "backup_dir": str(root / "backups"),
        "backup_copy_dir": None,
        "backup_recipient": None,
        "backup_keep": 14,
    }
    return Settings(**{**values, **changes})


def files_in(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def assert_no_staging(settings: Settings) -> None:
    parent = Path(settings.db_path).parent
    assert [p.name for p in parent.iterdir() if "staging" in p.name] == []
