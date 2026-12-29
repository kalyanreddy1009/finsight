"""Discarding an uploaded statement that was never committed."""

import json
import logging
import shutil
import sqlite3
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.database.migrate import MIGRATIONS_DIR, apply_migrations
from app.database.session import connect
from app.ingestion.document_store import DocumentStore, DocumentStoreError
from app.ingestion.pipeline import StatementNotFoundError, check_statement_upload, store_parsed_statement
from app.ingestion.statement_commit import commit_statement
from app.ingestion.statement_discard import StatementNotDiscardableError, discard_statement
from tests.api_helpers import API, ApiEnv, build_env, key
from tests.ingestion_fakes import make_account, make_statement, upi
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

START, END = date(2026, 1, 1), date(2026, 1, 31)
MASTER_KEY = bytes(range(32))
ROWS = [
    (date(2026, 3, 5), upi("111111111111", "SWIGGY", "swiggy@ybl"), 25_000, 0),
    (date(2026, 3, 9), "SALARY", 0, 500_000),
]


@pytest.fixture
def store(tmp_path: Path) -> DocumentStore:
    return DocumentStore(tmp_path / "docs", MASTER_KEY)


def _store(conn: sqlite3.Connection, store: DocumentStore, account_id: str, parsed=None) -> Any:
    content = f"%PDF-1.7 {uuid.uuid4()}".encode()
    upload = check_statement_upload(
        conn, account_id=account_id, filename="stmt.pdf", content=content, statement_kind="BANK_PDF"
    )
    parsed = parsed or make_statement(ROWS)
    return store_parsed_statement(conn, upload, parsed, document_store=store, verify_layout=lambda k, c: None)


def _file(store: DocumentStore, statement_id: str, conn: sqlite3.Connection) -> Path:
    path = conn.execute("SELECT storage_path FROM statements WHERE id = ?", (statement_id,)).fetchone()[0]
    return store._root / path


def _count(conn: sqlite3.Connection, table: str, statement_id: str) -> int:
    column = "statement_id"
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (statement_id,)).fetchone()[0]


def _approve_and_commit(conn: sqlite3.Connection, statement_id: str) -> None:
    rows = conn.execute(
        "SELECT id FROM statement_rows WHERE statement_id = ? AND row_status = 'PENDING_REVIEW'",
        (statement_id,),
    ).fetchall()
    for row in rows:
        conn.execute("UPDATE statement_rows SET row_status = 'USER_APPROVED' WHERE id = ?", (row["id"],))
    commit_statement(conn, statement_id, idempotency_key=f"commit-{statement_id}")


def _snapshot(conn: sqlite3.Connection) -> tuple[Any, ...]:
    accounts = tuple(tuple(r) for r in conn.execute("SELECT * FROM accounts ORDER BY id").fetchall())
    entries = conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]
    transactions = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    return accounts, entries, transactions


def test_discard_removes_the_statement_its_rows_errors_and_file(conn, store) -> None:
    account_id = make_account(conn)
    result = _store(conn, store, account_id, make_statement(ROWS, stated_overrides={1: 1}))
    path = _file(store, result.statement_id, conn)
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert _count(conn, "statement_rows", result.statement_id) == 2
    assert _count(conn, "import_errors", result.statement_id) >= 1
    before = _snapshot(conn)

    discard_statement(conn, result.statement_id, document_store=store)

    assert (
        conn.execute("SELECT COUNT(*) FROM statements WHERE id = ?", (result.statement_id,)).fetchone()[0]
        == 0
    )
    assert _count(conn, "statement_rows", result.statement_id) == 0
    assert _count(conn, "import_errors", result.statement_id) == 0
    assert not path.exists()
    assert _snapshot(conn) == before


def test_discard_is_written_to_the_audit_log_without_personal_details(conn, store) -> None:
    result = _store(conn, store, make_account(conn))

    discard_statement(conn, result.statement_id, document_store=store)

    events = conn.execute(
        "SELECT event_type, target_object_type, metadata_json FROM audit_events WHERE target_object_id = ? "
        "ORDER BY rowid",
        (result.statement_id,),
    ).fetchall()
    assert [event["event_type"] for event in events] == ["STATEMENT_UPLOADED", "STATEMENT_DISCARDED"]
    assert events[1]["target_object_type"] == "statement"
    assert json.loads(events[1]["metadata_json"]) == {"kind": "BANK_PDF", "rows": 2}


def test_migration_keeps_every_existing_audit_event(tmp_path: Path) -> None:
    older = tmp_path / "migrations"
    older.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name < "0018":
            shutil.copy(path, older / path.name)
    conn = connect(tmp_path / "old.db")
    apply_migrations(conn, older)
    conn.execute(
        "INSERT INTO devices (id, device_name, platform, public_key_pem, refresh_token_hash) "
        "VALUES ('d1', 'Laptop', 'WEB_ADMIN', 'k', 'h')"
    )
    conn.executemany(
        "INSERT INTO audit_events (id, event_type, actor_device_id, target_object_type, target_object_id, "
        "metadata_json, created_at) VALUES (?, ?, ?, 'device', 'x', '{\"a\": 1}', ?)",
        [("2", "DEVICE_LOGIN", "d1", "2026-01-02"), ("1", "STATEMENT_UPLOADED", None, "2026-01-03")],
    )
    before = [tuple(row) for row in conn.execute("SELECT * FROM audit_events ORDER BY rowid")]

    assert apply_migrations(conn, MIGRATIONS_DIR) == [
        "0018_statement_discard_event",
        "0019_unverified_statement_balances",
        "0020_investments",
    ]

    assert [tuple(row) for row in conn.execute("SELECT * FROM audit_events ORDER BY rowid")] == before
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO audit_events (id, event_type, target_object_type) VALUES ('3', 'OTHER', 'x')"
        )
    conn.close()


def test_the_same_file_can_be_uploaded_again_after_a_discard(conn, store) -> None:
    first_account = make_account(conn, name="First")
    second_account = make_account(conn, name="Second")
    content = b"%PDF-1.7 same file"
    upload = check_statement_upload(
        conn, account_id=first_account, filename="a.pdf", content=content, statement_kind="BANK_PDF"
    )
    first = store_parsed_statement(
        conn, upload, make_statement(ROWS), document_store=store, verify_layout=lambda k, c: None
    )
    discard_statement(conn, first.statement_id, document_store=store)

    again = check_statement_upload(
        conn, account_id=second_account, filename="a.pdf", content=content, statement_kind="BANK_PDF"
    )
    second = store_parsed_statement(
        conn, again, make_statement(ROWS), document_store=store, verify_layout=lambda k, c: None
    )

    assert second.account_id == second_account


def test_committed_statement_is_refused_and_keeps_its_rows_and_file(conn, store) -> None:
    account_id = make_account(conn)
    result = _store(conn, store, account_id)
    _approve_and_commit(conn, result.statement_id)
    path = _file(store, result.statement_id, conn)

    with pytest.raises(StatementNotDiscardableError, match="has not been committed"):
        discard_statement(conn, result.statement_id, document_store=store)

    assert _count(conn, "statement_rows", result.statement_id) == 2
    assert path.exists()


def test_unknown_statement_and_second_discard_are_not_found(conn, store) -> None:
    account_id = make_account(conn)
    result = _store(conn, store, account_id)
    discard_statement(conn, result.statement_id, document_store=store)

    with pytest.raises(StatementNotFoundError):
        discard_statement(conn, result.statement_id, document_store=store)
    with pytest.raises(StatementNotFoundError):
        discard_statement(conn, str(uuid.uuid4()), document_store=store)


def test_another_statement_of_the_same_account_is_untouched(conn, store) -> None:
    account_id = make_account(conn)
    keep = _store(conn, store, account_id)
    gone = _store(conn, store, account_id)

    discard_statement(conn, gone.statement_id, document_store=store)

    assert _count(conn, "statement_rows", keep.statement_id) == 2
    assert _file(store, keep.statement_id, conn).exists()


def test_a_file_that_cannot_be_removed_still_succeeds_and_logs_no_path(
    conn, store, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    account_id = make_account(conn)
    result = _store(conn, store, account_id)

    def refuse(relative_path: str) -> None:
        raise DocumentStoreError(f"could not remove {relative_path}")

    monkeypatch.setattr(store, "delete", refuse)
    with caplog.at_level(logging.WARNING, logger="finsight.ingestion"):
        discard_statement(conn, result.statement_id, document_store=store)

    assert (
        conn.execute("SELECT COUNT(*) FROM statements WHERE id = ?", (result.statement_id,)).fetchone()[0]
        == 0
    )
    assert result.statement_id in caplog.text
    assert ".bin" not in caplog.text
    assert "could not remove" not in caplog.text


def test_a_database_error_leaves_the_statement_and_its_file_in_place(conn, store) -> None:
    account_id = make_account(conn)
    result = _store(conn, store, account_id)
    path = _file(store, result.statement_id, conn)
    conn.execute(
        "CREATE TRIGGER block_discard BEFORE DELETE ON statements "
        "BEGIN SELECT RAISE(ABORT, 'blocked in test'); END"
    )

    with pytest.raises(sqlite3.Error):
        discard_statement(conn, result.statement_id, document_store=store)

    assert (
        conn.execute("SELECT COUNT(*) FROM statements WHERE id = ?", (result.statement_id,)).fetchone()[0]
        == 1
    )
    assert path.exists()


# ------------------------------------------------------------------------ API


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key="ab" * 32, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


def _pdf(number: str = "001201512345") -> bytes:
    spec = StatementSpec(
        bank="HDFC",
        rows=sample_rows(6, START, seed=3),
        opening_minor=1_000_000,
        start=START,
        end=END,
        account_number=number,
    )
    return make_statement_pdf(spec)


def _upload(env: ApiEnv, content: bytes, account_id: str | None) -> Any:
    form: dict[str, str] = {"statement_kind": "BANK_PDF"}
    if account_id is not None:
        form["account_id"] = account_id
    return env.client.post(
        f"{API}/statements/upload",
        data=form,
        files={"file": ("statement.pdf", content, "application/pdf")},
    )


def _approve_via_api(env: ApiEnv, statement_id: str) -> None:
    review = env.client.get(f"{API}/statements/{statement_id}/review").json()["data"]
    for row in review["rows"]:
        if row["row_status"] == "PENDING_REVIEW":
            changed = env.client.patch(
                f"{API}/statements/rows/{row['id']}", json={"row_status": "USER_APPROVED"}
            )
            assert changed.status_code == 200, changed.text


def test_discard_endpoint_removes_an_uncommitted_upload_and_allows_reupload(env: ApiEnv) -> None:
    wrong = env.account("HDFC Bank")
    right = env.account("Other Savings")
    content = _pdf()
    statement_id = _upload(env, content, wrong).json()["data"]["statement_id"]

    deleted = env.client.delete(f"{API}/statements/{statement_id}")
    again = _upload(env, content, right)

    assert deleted.status_code == 200, deleted.text
    assert again.status_code == 201, again.text
    assert env.client.delete(f"{API}/statements/{statement_id}").status_code == 404


def test_discard_endpoint_keeps_the_account_that_the_upload_created(env: ApiEnv) -> None:
    created = _upload(env, _pdf(), None).json()["data"]
    count = env.sql("SELECT COUNT(*) FROM accounts")[0][0]

    assert env.client.delete(f"{API}/statements/{created['statement_id']}").status_code == 200

    assert env.sql("SELECT COUNT(*) FROM accounts")[0][0] == count
    assert env.sql("SELECT id FROM accounts WHERE id = ?", (created["account_id"],))


def test_discard_endpoint_refuses_a_committed_statement(env: ApiEnv) -> None:
    statement_id = _upload(env, _pdf(), env.account("HDFC Bank")).json()["data"]["statement_id"]
    _approve_via_api(env, statement_id)
    assert env.client.post(f"{API}/statements/{statement_id}/commit", headers=key()).status_code == 201

    response = env.client.delete(f"{API}/statements/{statement_id}")

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "STATEMENT_COMMITTED"


def test_discard_endpoint_requires_authentication(env: ApiEnv) -> None:
    response = env.anon.delete(f"{API}/statements/{uuid.uuid4()}")

    assert response.status_code == 401


def test_commit_of_a_second_account_number_is_refused_with_account_number_mismatch(env: ApiEnv) -> None:
    numberless = env.account("HDFC Bank")
    first = _upload(env, _pdf("001201512345"), numberless).json()["data"]["statement_id"]
    second = _upload(env, _pdf("001201509999"), numberless).json()["data"]["statement_id"]
    _approve_via_api(env, first)
    _approve_via_api(env, second)
    assert env.client.post(f"{API}/statements/{first}/commit", headers=key()).status_code == 201

    response = env.client.post(f"{API}/statements/{second}/commit", headers=key())

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "ACCOUNT_NUMBER_MISMATCH"
