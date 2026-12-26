"""Downloading the original statement file, and finding the statement a transaction came from."""

import logging
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.api_helpers import API, ApiEnv, build_env
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows
from tests.test_api_statements import (
    MASTER_KEY,
    approve_all,
    commit,
    statement_csv,
    upload,
    upload_ok,
)

HOSTILE_NAME = 'a"; filename="evil.exe\r\nX-Injected: 1\r\n../../secret.pdf'
UNAVAILABLE = "The original file is no longer available."


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key=MASTER_KEY, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


@pytest.fixture
def account(env: ApiEnv) -> str:
    return env.account("HDFC")


def document(env: ApiEnv, statement_id: str) -> Any:
    return env.client.get(f"{API}/statements/{statement_id}/document")


def source(env: ApiEnv, transaction_id: str) -> Any:
    return env.client.get(f"{API}/transactions/{transaction_id}/statement")


def upload_pdf(env: ApiEnv) -> tuple[str, bytes]:
    spec = StatementSpec(
        bank="HDFC",
        rows=sample_rows(3, date(2026, 3, 2)),
        opening_minor=1_000_000,
        start=date(2026, 3, 1),
        end=date(2026, 3, 31),
    )
    content = make_statement_pdf(spec)
    response = env.client.post(
        f"{API}/statements/upload",
        data={"statement_kind": "BANK_PDF"},
        files={"file": ("march.pdf", content, "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["statement_id"], content


def stored_file(env: ApiEnv, statement_id: str) -> Path:
    row = env.sql("SELECT storage_path FROM statements WHERE id = ?", (statement_id,))[0]
    return Path(env.settings.docs_dir) / row["storage_path"]


def period(env: ApiEnv, statement_id: str) -> tuple[str, str]:
    row = env.sql(
        "SELECT statement_start_date, statement_end_date FROM statements WHERE id = ?", (statement_id,)
    )[0]
    return str(row[0]), str(row[1])


def assert_unavailable(response: Any) -> None:
    assert response.status_code == 404, response.text
    assert response.json()["error"] == {"code": "DOCUMENT_UNAVAILABLE", "message": UNAVAILABLE}
    assert "content-disposition" not in response.headers


def assert_file_headers(response: Any, content_type: str, filename: str) -> None:
    assert response.headers["content-type"] == content_type
    assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


# --------------------------------------------------------------- GET /statements/{id}/document


def test_a_csv_downloads_as_the_exact_bytes_uploaded(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    start, end = period(env, statement_id)

    response = document(env, statement_id)

    assert response.status_code == 200, response.text
    assert response.content == statement_csv()
    assert_file_headers(response, "text/csv; charset=utf-8", f"statement-{start}-{end}.csv")


def test_a_pdf_downloads_as_the_exact_bytes_uploaded(env: ApiEnv) -> None:
    statement_id, content = upload_pdf(env)
    start, end = period(env, statement_id)

    response = document(env, statement_id)

    assert response.status_code == 200, response.text
    assert response.content == content
    assert_file_headers(response, "application/pdf", f"statement-{start}-{end}.pdf")


def test_a_hostile_file_name_reaches_no_header(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    with env.db() as conn:
        conn.execute("UPDATE statements SET original_filename = ? WHERE id = ?", (HOSTILE_NAME, statement_id))
    start, end = period(env, statement_id)

    response = document(env, statement_id)

    assert response.status_code == 200, response.text
    assert_file_headers(response, "text/csv; charset=utf-8", f"statement-{start}-{end}.csv")
    assert "x-injected" not in response.headers
    everything = " ".join(f"{name}: {value}" for name, value in response.headers.items())
    assert "evil" not in everything
    assert "secret" not in everything


@pytest.mark.parametrize("path", ["document", "statement"])
def test_no_session_is_refused(env: ApiEnv, account: str, path: str) -> None:
    statement_id = upload_ok(env, account)
    prefix = "statements" if path == "document" else "transactions"

    response = env.anon.get(f"{API}/{prefix}/{statement_id}/{path}")

    assert response.status_code == 401, response.text
    assert response.content != statement_csv()


def test_a_revoked_device_is_refused(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    revoked = env.client.post(f"{API}/auth/device-revoke", json={"device_id": env.device_id})
    assert revoked.status_code == 200, revoked.text

    for response in (document(env, statement_id), source(env, "any")):
        assert response.status_code == 401, response.text


def test_an_unknown_statement_is_not_found(env: ApiEnv) -> None:
    response = document(env, "missing")

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_a_discarded_statement_is_not_found(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    assert env.client.delete(f"{API}/statements/{statement_id}").status_code == 200

    response = document(env, statement_id)

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_a_deleted_file_is_unavailable_and_the_log_names_no_file(
    env: ApiEnv, account: str, caplog: pytest.LogCaptureFixture
) -> None:
    statement_id = upload_ok(env, account, name="private-name.csv")
    path = stored_file(env, statement_id)
    path.unlink()

    with caplog.at_level(logging.WARNING):
        response = document(env, statement_id)

    assert_unavailable(response)
    assert statement_id in caplog.text
    for secret in (path.name, path.stem, "private-name", env.settings.docs_dir, MASTER_KEY):
        assert secret not in caplog.text


def test_a_tampered_file_is_unavailable(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    path = stored_file(env, statement_id)
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 0x01
    path.write_bytes(bytes(blob))

    assert_unavailable(document(env, statement_id))


@pytest.mark.parametrize(
    ("column", "value"), [("storage_path", "../../outside.bin"), ("file_hash_sha256", "not-a-hash")]
)
def test_a_record_the_store_rejects_is_unavailable(
    env: ApiEnv, account: str, column: str, value: str
) -> None:
    statement_id = upload_ok(env, account)
    with env.db() as conn:
        conn.execute(f"UPDATE statements SET {column} = ? WHERE id = ?", (value, statement_id))

    assert_unavailable(document(env, statement_id))


def test_without_a_master_key_the_download_is_503(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    env.app.state.settings = env.settings.model_copy(update={"master_key": None})

    response = document(env, statement_id)

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "STORAGE_NOT_CONFIGURED"


# --------------------------------------------------------------- GET /transactions/{id}/statement


def test_a_committed_transaction_names_its_statement(env: ApiEnv, account: str) -> None:
    statement_id = upload_ok(env, account)
    approve_all(env, statement_id)
    assert commit(env, statement_id).status_code == 201
    start, end = period(env, statement_id)
    listed = env.client.get(f"{API}/transactions", params={"q": "Grocery"}).json()["data"]

    response = source(env, listed[0]["id"])

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {
        "statement": {
            "id": statement_id,
            "original_filename": "statement.csv",
            "statement_start_date": start,
            "statement_end_date": end,
        }
    }


def test_a_transaction_typed_by_hand_has_no_statement(env: ApiEnv, account: str) -> None:
    assert upload(env, account).status_code == 201
    entry = env.expense(account, env.category("Food"), 500, "2026-11-10")

    response = source(env, entry["id"])

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"statement": None}


def test_an_unknown_transaction_is_not_found(env: ApiEnv) -> None:
    response = source(env, "missing")

    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"
