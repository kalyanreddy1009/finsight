"""Uploading bank statement PDFs through the API."""

from collections.abc import Awaitable, Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import anyio
import fitz
import httpx
import pytest

from app.api.v1 import statements as statements_api
from app.ingestion.document_store import DocumentStore
from app.ingestion.drift_guard import LayoutDriftError
from app.ingestion.password_vault import PDFPasswordVault
from app.ingestion.pdf_reader import PdfReader, ReaderLimits
from tests.api_helpers import API, ApiEnv, build_env, key
from tests.pdf_damage import compress, cut_page_data
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows
from tests.test_pdf_reader import gated_worker

START, END = date(2026, 1, 1), date(2026, 1, 31)
CSV = b"date,description,debit,credit,balance\n02/01/2026,Salary,,5000.00,15000.00\n"
CSV_STATEMENT = (
    b"date,description,debit,credit,balance\n"
    b"02/11/2026,Salary,,5000.00,15000.00\n"
    b"03/11/2026,Grocery,1200.50,,13799.50\n"
    b"05/11/2026,Cafe,300.00,,13499.50\n"
)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key="ab" * 32, docs_dir=str(tmp_path / "docs"))
    yield built
    built.assert_ledger_clean()


def _pdf(bank: str = "HDFC", **changes: Any) -> bytes:
    rows = sample_rows(6, START, seed=3)
    return make_statement_pdf(
        StatementSpec(bank=bank, rows=rows, opening_minor=1_000_000, start=START, end=END, **changes)
    )


def _upload(env: ApiEnv, account_id: str, content: bytes, kind: str = "BANK_PDF", **form: str) -> Any:
    return env.client.post(
        f"{API}/statements/upload",
        data={"account_id": account_id, "statement_kind": kind, **form},
        files={"file": ("statement.pdf", content, "application/pdf")},
    )


def _saved_column(env: ApiEnv, account_id: str) -> Any:
    return env.sql("SELECT encrypted_pdf_password FROM accounts WHERE id = ?", (account_id,))[0][0]


def _booked_amounts(env: ApiEnv, statement_id: str) -> list[int]:
    review = env.client.get(f"{API}/statements/{statement_id}/review").json()["data"]
    return sorted(abs(row["amount_minor"]) for row in review["rows"])


def _expected_amounts(seed: int = 3) -> list[int]:
    return sorted(row.debit_minor + row.credit_minor for row in sample_rows(6, START, seed=seed))


def _pdf_password_status(env: ApiEnv, account_id: str) -> Any:
    return env.client.get(f"{API}/accounts/{account_id}/pdf-password")


@pytest.mark.parametrize("bank", ["SBI", "HDFC", "ICICI", "AXIS"])
def test_bank_pdf_is_staged_and_can_be_committed(env: ApiEnv, bank: str) -> None:
    response = _upload(env, env.account(bank), _pdf(bank))

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["row_count"], data["mismatch_count"], data["reconciliation_diff_minor"]) == (6, 0, 0)
    statement_id = data["statement_id"]
    review = env.client.get(f"{API}/statements/{statement_id}/review").json()["data"]["rows"]
    for row in review:
        if row["row_status"] == "PENDING_REVIEW":
            body = {"row_status": "USER_APPROVED"}
            changed = env.client.patch(f"{API}/statements/rows/{row['id']}", json=body)
            assert changed.status_code == 200, changed.text
    committed = env.client.post(f"{API}/statements/{statement_id}/commit", headers=key())
    assert committed.status_code == 201, committed.text
    transactions = env.client.get(f"{API}/transactions").json()["data"]
    booked = sorted(t["amount_minor"] for t in transactions if t["entry_type"] != "OPENING_BALANCE")
    assert booked == sorted(row.debit_minor + row.credit_minor for row in sample_rows(6, START, seed=3))


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (_pdf(password="made-up"), "PDF_PASSWORD_REQUIRED"),
        (b"%PDF-1.7\nnot really a pdf", "PDF_UNREADABLE"),
        (b"%PDF-2.0\n\xff\xfe not really a pdf", "PDF_UNREADABLE"),
        (CSV, "NO_PARSER"),
    ],
)
def test_unusable_file_is_refused_and_nothing_is_stored(env: ApiEnv, content: bytes, code: str) -> None:
    response = _upload(env, env.account("HDFC"), content)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == code
    assert env.client.get(f"{API}/statements").json()["data"] == []


@pytest.mark.parametrize("kind", ["CSV", "CARD_PDF", "CAS_PDF"])
def test_bank_pdf_sent_as_another_kind_is_refused(env: ApiEnv, kind: str) -> None:
    response = _upload(env, env.account("HDFC"), _pdf(), kind)

    assert response.status_code == 422, response.text


def test_bank_pdf_is_refused_for_a_credit_card(env: ApiEnv) -> None:
    response = _upload(env, env.account("Card", "CREDIT_CARD"), _pdf())

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "STATEMENT_KIND_MISMATCH"


PASSWORD = "Statement-Pass 2026"


def _locked(bank: str = "HDFC", seed: int = 3) -> bytes:
    rows = sample_rows(6, START, seed=seed)
    spec = StatementSpec(
        bank=bank, rows=rows, opening_minor=1_000_000, start=START, end=END, password=PASSWORD
    )
    return make_statement_pdf(spec)


def test_locked_upload_with_password_is_staged_and_not_saved(env: ApiEnv) -> None:
    account_id = env.account("HDFC")

    response = _upload(env, account_id, _locked(), pdf_password=PASSWORD)

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["pdf_password_saved"] is False
    assert data["row_count"] == 6
    assert _booked_amounts(env, data["statement_id"]) == _expected_amounts()
    assert _saved_column(env, account_id) is None


def test_remembered_password_opens_the_next_locked_upload(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    first = _upload(env, account_id, _locked(seed=3), pdf_password=PASSWORD, remember_pdf_password="true")
    assert first.status_code == 201, first.text
    assert first.json()["data"]["pdf_password_saved"] is True

    second = _upload(env, account_id, _locked(seed=5))

    assert second.status_code == 201, second.text
    data = second.json()["data"]
    assert _booked_amounts(env, data["statement_id"]) == _expected_amounts(seed=5)
    assert _pdf_password_status(env, account_id).json()["data"] == {"saved": True}


def test_remembered_password_is_stored_encrypted(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")

    stored = _saved_column(env, account_id)

    assert stored is not None
    assert PASSWORD not in stored
    assert PASSWORD.encode().hex() not in stored


def test_wrong_password_with_remember_is_refused_and_nothing_is_saved(env: ApiEnv) -> None:
    account_id = env.account("HDFC")

    response = _upload(env, account_id, _locked(), pdf_password="wrong guess", remember_pdf_password="true")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "PDF_PASSWORD_WRONG"
    assert "wrong guess" not in response.text
    assert _saved_column(env, account_id) is None
    assert env.client.get(f"{API}/statements").json()["data"] == []


def test_remember_with_an_unlocked_file_saves_nothing(env: ApiEnv) -> None:
    account_id = env.account("HDFC")

    response = _upload(env, account_id, _pdf("HDFC"), pdf_password=PASSWORD, remember_pdf_password="true")

    assert response.status_code == 201, response.text
    assert response.json()["data"]["pdf_password_saved"] is False
    assert _saved_column(env, account_id) is None


def test_duplicate_upload_with_remember_saves_nothing(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    locked = _locked()
    assert _upload(env, account_id, locked, pdf_password=PASSWORD).status_code == 201
    other_account = env.account("Other HDFC")

    response = _upload(env, other_account, locked, pdf_password=PASSWORD, remember_pdf_password="true")

    assert response.status_code == 409, response.text
    assert _saved_column(env, other_account) is None


def test_password_longer_than_128_characters_is_refused_without_echo(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    too_long = "Ab3" * 43

    response = _upload(env, account_id, _locked(), pdf_password=too_long, remember_pdf_password="true")

    assert response.status_code == 422, response.text
    assert too_long not in response.text
    assert _saved_column(env, account_id) is None


def test_password_of_128_characters_is_accepted_as_a_password(env: ApiEnv) -> None:
    account_id = env.account("HDFC")

    response = _upload(env, account_id, _locked(), pdf_password="Ab3" * 42 + "Zz")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "PDF_PASSWORD_WRONG"


def test_other_kinds_ignore_the_password_fields(env: ApiEnv) -> None:
    account_id = env.account("Savings")

    response = env.client.post(
        f"{API}/statements/upload",
        data={
            "account_id": account_id,
            "statement_kind": "CSV",
            "pdf_password": PASSWORD,
            "remember_pdf_password": "true",
        },
        files={"file": ("statement.csv", CSV_STATEMENT, "text/csv")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["data"]["pdf_password_saved"] is False
    assert _saved_column(env, account_id) is None


def test_saved_password_routes_report_forget_and_refuse_after_delete(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    assert _pdf_password_status(env, account_id).json()["data"] == {"saved": False}
    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")
    assert _pdf_password_status(env, account_id).json()["data"] == {"saved": True}

    deleted = env.client.delete(f"{API}/accounts/{account_id}/pdf-password")
    again = env.client.delete(f"{API}/accounts/{account_id}/pdf-password")

    assert deleted.status_code == 200 and deleted.json()["data"] == {"saved": False}
    assert again.status_code == 200 and again.json()["data"] == {"saved": False}
    refused = _upload(env, account_id, _locked(seed=5))
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "PDF_PASSWORD_REQUIRED"


def test_saved_password_routes_return_404_for_unknown_account(env: ApiEnv) -> None:
    unknown = "00000000-0000-0000-0000-000000000000"

    get_response = _pdf_password_status(env, unknown)
    delete_response = env.client.delete(f"{API}/accounts/{unknown}/pdf-password")

    assert get_response.status_code == 404
    assert delete_response.status_code == 404
    assert delete_response.json()["error"]["code"] == "NOT_FOUND"


def test_saved_password_routes_require_authentication(env: ApiEnv) -> None:
    account_id = env.account("HDFC")

    get_response = env.anon.get(f"{API}/accounts/{account_id}/pdf-password")
    delete_response = env.anon.delete(f"{API}/accounts/{account_id}/pdf-password")

    assert get_response.status_code == 401
    assert delete_response.status_code == 401


def test_saving_and_forgetting_do_not_change_account_version(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    before = env.sql("SELECT version FROM accounts WHERE id = ?", (account_id,))[0][0]

    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")
    env.client.delete(f"{API}/accounts/{account_id}/pdf-password")

    assert env.sql("SELECT version FROM accounts WHERE id = ?", (account_id,))[0][0] == before


def test_account_listing_never_exposes_the_saved_password(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")

    accounts = env.client.get(f"{API}/accounts").json()["data"]

    assert accounts and all("pdf_password" not in account for account in accounts)
    assert all("encrypted_pdf_password" not in account for account in accounts)
    assert PASSWORD not in env.client.get(f"{API}/accounts").text


def test_stored_document_is_the_original_locked_bytes(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    locked = _locked()

    data = _upload(env, account_id, locked, pdf_password=PASSWORD).json()["data"]

    row = env.sql(
        "SELECT storage_path, file_hash_sha256 FROM statements WHERE id = ?", (data["statement_id"],)
    )[0]
    store = DocumentStore(Path(env.settings.docs_dir), bytes.fromhex("ab" * 32))
    assert store.load(row["storage_path"], row["file_hash_sha256"]) == locked


def test_damaged_locked_upload_with_the_right_password_stages_and_saves_nothing(env: ApiEnv) -> None:
    account_id = env.account("ICICI")
    damaged = cut_page_data(compress(_pdf("ICICI"), PASSWORD), 128)

    response = _upload(env, account_id, damaged, pdf_password=PASSWORD, remember_pdf_password="true")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "PDF_UNREADABLE"
    assert _saved_column(env, account_id) is None
    assert env.client.get(f"{API}/statements").json()["data"] == []


def test_unlocked_file_no_parser_knows_saves_no_password(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    with fitz.open() as doc:
        doc.new_page().insert_text(
            (72, 72), "A letter that is not a bank statement at all, only plain words."
        )
        letter = doc.tobytes()

    response = _upload(
        env, account_id, compress(letter, PASSWORD), pdf_password=PASSWORD, remember_pdf_password="true"
    )

    assert response.status_code == 422, response.text
    assert not response.json()["error"]["code"].startswith("PDF_PASSWORD")
    assert _saved_column(env, account_id) is None


def test_closing_an_account_forgets_its_password_for_good(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")
    assert _saved_column(env, account_id) is not None

    closed = env.client.patch(
        f"{API}/accounts/{account_id}", json={"is_active": False}, headers={"If-Match": '"1"'}
    )
    late = _upload(env, account_id, _locked(seed=5), pdf_password=PASSWORD, remember_pdf_password="true")

    assert closed.status_code == 200, closed.text
    assert _saved_column(env, account_id) is None
    assert late.status_code != 201 or late.json()["data"]["pdf_password_saved"] is False


def test_editing_an_open_account_keeps_its_password(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    _upload(env, account_id, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")

    renamed = env.client.patch(
        f"{API}/accounts/{account_id}", json={"name": "Salary"}, headers={"If-Match": '"1"'}
    )

    assert renamed.status_code == 200, renamed.text
    assert _pdf_password_status(env, account_id).json()["data"] == {"saved": True}


def _save_under_another_key(env: ApiEnv, account_id: str) -> None:
    sealed = PDFPasswordVault(bytes(range(32))).encrypt_password_rule(PASSWORD)
    with env.db() as conn:
        conn.execute("UPDATE accounts SET encrypted_pdf_password = ? WHERE id = ?", (sealed, account_id))


def test_saved_password_that_cannot_be_decrypted(env: ApiEnv) -> None:
    account_id = env.account("HDFC")
    _save_under_another_key(env, account_id)

    locked = _upload(env, account_id, _locked())
    plain = _upload(env, account_id, _pdf())

    assert locked.status_code == 422, locked.text
    assert locked.json()["error"]["code"] == "PDF_SAVED_PASSWORD_WRONG"
    assert plain.status_code == 201, plain.text


Probe = Callable[[httpx.AsyncClient], Awaitable[None]]


def _during_a_slow_read(
    env: ApiEnv, folder: Path, account_id: str, probe: Probe, content: bytes | None = None
) -> httpx.Response:
    """Uploads a locked file with a held-back worker, runs the probe, then lets the worker go."""
    env.app.state.pdf_reader = PdfReader(ReaderLimits(concurrent=1, waiting=0), gated_worker(folder))
    uploads: list[httpx.Response] = []
    content = content or _locked()

    async def scenario() -> None:
        transport = httpx.ASGITransport(app=env.app)
        headers = {"Authorization": f"Bearer {env.token}"}
        async with httpx.AsyncClient(
            transport=transport, base_url="https://testserver", headers=headers
        ) as c:

            async def upload() -> None:
                form = {
                    "account_id": account_id,
                    "statement_kind": "BANK_PDF",
                    "pdf_password": PASSWORD,
                    "remember_pdf_password": "true",
                }
                files = {"file": ("statement.pdf", content, "application/pdf")}
                uploads.append(await c.post(f"{API}/statements/upload", data=form, files=files))

            async with anyio.create_task_group() as group:
                group.start_soon(upload)
                with anyio.fail_after(30):
                    while not (folder / "pid").exists():
                        await anyio.sleep(0.02)
                await probe(c)
                assert uploads == []
                (folder / "release").touch()

    anyio.run(scenario)
    return uploads[0]


def test_other_requests_are_answered_while_a_pdf_is_read(env: ApiEnv, tmp_path: Path) -> None:
    async def probe(client: httpx.AsyncClient) -> None:
        with anyio.fail_after(30):
            assert (await client.get(f"{API}/statements")).status_code == 200

    response = _during_a_slow_read(env, tmp_path, env.account("HDFC"), probe)

    assert response.status_code == 201, response.text


def test_account_closed_during_the_read_stores_nothing(env: ApiEnv, tmp_path: Path) -> None:
    account_id = env.account("HDFC")

    async def probe(client: httpx.AsyncClient) -> None:
        url = f"{API}/accounts/{account_id}"
        closed = await client.patch(url, json={"is_active": False}, headers={"If-Match": '"1"'})
        assert closed.status_code == 200, closed.text

    response = _during_a_slow_read(env, tmp_path, account_id, probe)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "ACCOUNT_INACTIVE"
    assert env.sql("SELECT COUNT(*) FROM statements")[0][0] == 0
    assert _saved_column(env, account_id) is None


def test_file_imported_during_the_read_is_a_duplicate(env: ApiEnv, tmp_path: Path) -> None:
    account_id, other = env.account("HDFC"), env.account("Other HDFC")
    real_reader = env.app.state.pdf_reader

    async def probe(client: httpx.AsyncClient) -> None:
        slow, env.app.state.pdf_reader = env.app.state.pdf_reader, real_reader
        files = {"file": ("statement.pdf", locked, "application/pdf")}
        form = {"account_id": other, "statement_kind": "BANK_PDF", "pdf_password": PASSWORD}
        first = await client.post(f"{API}/statements/upload", data=form, files=files)
        env.app.state.pdf_reader = slow
        assert first.status_code == 201, first.text

    # AES locking draws random bytes, so both uploads must send the very same file.
    locked = _locked()
    response = _during_a_slow_read(env, tmp_path, account_id, probe, locked)

    assert response.status_code == 409, response.text
    assert env.sql("SELECT COUNT(*) FROM statements")[0][0] == 1
    assert _saved_column(env, account_id) is None


def test_too_many_pdf_reads_are_turned_away(env: ApiEnv, tmp_path: Path) -> None:
    account_id, other = env.account("HDFC"), env.account("Other HDFC")

    async def probe(client: httpx.AsyncClient) -> None:
        files = {"file": ("statement.pdf", _pdf(), "application/pdf")}
        form = {"account_id": other, "statement_kind": "BANK_PDF"}
        busy = await client.post(f"{API}/statements/upload", data=form, files=files)
        assert busy.status_code == 503, busy.text
        assert busy.json()["error"]["code"] == "PDF_READER_BUSY"
        assert env.sql("SELECT COUNT(*) FROM statements")[0][0] == 0

    response = _during_a_slow_read(env, tmp_path, account_id, probe)

    assert response.status_code == 201, response.text


def test_device_revoked_during_the_read_stores_nothing(env: ApiEnv, tmp_path: Path) -> None:
    account_id = env.account("HDFC")

    async def probe(client: httpx.AsyncClient) -> None:
        assert (await client.post(f"{API}/auth/logout")).status_code == 200

    response = _during_a_slow_read(env, tmp_path, account_id, probe)

    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert env.sql("SELECT COUNT(*) FROM statements")[0][0] == 0
    assert _saved_column(env, account_id) is None


FEB_START, FEB_END = date(2026, 2, 1), date(2026, 2, 28)


def _upload_without_account(env: ApiEnv, content: bytes, kind: str = "BANK_PDF", **form: str) -> Any:
    return env.client.post(
        f"{API}/statements/upload",
        data={"statement_kind": kind, **form},
        files={"file": ("statement.pdf", content, "application/pdf")},
    )


def _account_total(env: ApiEnv) -> int:
    return env.sql("SELECT COUNT(*) FROM accounts")[0][0]


def _approve_pending(env: ApiEnv, statement_id: str) -> None:
    review = env.client.get(f"{API}/statements/{statement_id}/review").json()["data"]
    for row in review["rows"]:
        if row["row_status"] == "PENDING_REVIEW":
            changed = env.client.patch(
                f"{API}/statements/rows/{row['id']}", json={"row_status": "USER_APPROVED"}
            )
            assert changed.status_code == 200, changed.text


@pytest.mark.parametrize("extra", [{}, {"account_id": ""}])
def test_bank_pdf_without_an_account_creates_it_from_the_statement(
    env: ApiEnv, extra: dict[str, str]
) -> None:
    response = _upload_without_account(env, _pdf("HDFC"), **extra)

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert (data["account_created"], data["row_count"], data["mismatch_count"]) == (True, 6, 0)
    account = env.sql("SELECT name, account_number_masked FROM accounts WHERE id = ?", (data["account_id"],))[
        0
    ]
    assert account["name"].endswith(" 2345")
    assert account["account_number_masked"] == "XXXX2345"
    review = env.client.get(f"{API}/statements/{data['statement_id']}/review").json()["data"]
    assert review["statement"]["processing_status"] == "REVIEW_REQUIRED"
    assert review["statement"]["account_id"] == data["account_id"]


def test_committed_statement_of_a_new_account_sets_its_closing_balance(env: ApiEnv) -> None:
    data = _upload_without_account(env, _pdf()).json()["data"]
    _approve_pending(env, data["statement_id"])

    committed = env.client.post(f"{API}/statements/{data['statement_id']}/commit", headers=key())

    assert committed.status_code == 201, committed.text
    review = env.client.get(f"{API}/statements/{data['statement_id']}/review").json()["data"]
    balance = env.sql("SELECT current_balance_minor FROM accounts WHERE id = ?", (data["account_id"],))[0][0]
    assert balance == review["statement"]["closing_balance_minor"]


def test_next_statement_of_the_same_number_reuses_the_account(env: ApiEnv) -> None:
    first = _upload_without_account(env, _pdf()).json()["data"]
    before = _account_total(env)
    february = make_statement_pdf(
        StatementSpec(
            bank="HDFC",
            rows=sample_rows(6, FEB_START, seed=5),
            opening_minor=1_000_000,
            start=FEB_START,
            end=FEB_END,
        )
    )

    second = _upload_without_account(env, february)

    assert second.status_code == 201, second.text
    data = second.json()["data"]
    assert (data["account_id"], data["account_created"]) == (first["account_id"], False)
    assert _account_total(env) == before


def test_refused_statement_without_an_account_leaves_no_account(env: ApiEnv, monkeypatch: Any) -> None:
    before = _account_total(env)

    def drifted(known_fingerprint: str | None, computed_fingerprint: str) -> None:
        raise LayoutDriftError("LAYOUT_DRIFT: the statement layout differs from the known layout")

    monkeypatch.setattr(statements_api, "verify_layout", drifted)
    response = _upload_without_account(env, _pdf())

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "LAYOUT_DRIFT"
    assert _account_total(env) == before
    assert env.client.get(f"{API}/statements").json()["data"] == []


def test_duplicate_statement_without_an_account_creates_nothing(env: ApiEnv) -> None:
    content = _pdf()
    _upload_without_account(env, content)
    before = _account_total(env)

    response = _upload_without_account(env, content)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "DUPLICATE_STATEMENT"
    assert _account_total(env) == before


def test_csv_statement_without_an_account_is_refused(env: ApiEnv) -> None:
    response = _upload_without_account(env, CSV_STATEMENT, kind="CSV")

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "ACCOUNT_REQUIRED"


def test_statement_of_another_number_is_refused_for_a_chosen_account(env: ApiEnv) -> None:
    account_id = env.account("HDFC Bank")
    env.sql("UPDATE accounts SET account_number_masked = 'XXXX9999' WHERE id = ?", (account_id,))

    refused = _upload(env, account_id, _pdf())

    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "ACCOUNT_NUMBER_MISMATCH"
    env.sql("UPDATE accounts SET account_number_masked = 'XXXX2345' WHERE id = ?", (account_id,))
    accepted = _upload(env, account_id, _pdf())
    assert accepted.status_code == 201, accepted.text


def test_remembered_password_is_saved_on_the_new_account(env: ApiEnv) -> None:
    response = _upload_without_account(env, _locked(), pdf_password=PASSWORD, remember_pdf_password="true")

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["pdf_password_saved"] is True
    assert _pdf_password_status(env, data["account_id"]).json()["data"] == {"saved": True}


def test_review_names_the_account_of_the_statement(env: ApiEnv) -> None:
    data = _upload_without_account(env, _pdf()).json()["data"]

    review = env.client.get(f"{API}/statements/{data['statement_id']}/review").json()["data"]

    name = env.sql("SELECT name FROM accounts WHERE id = ?", (data["account_id"],))[0][0]
    assert review["statement"]["account_name"] == name
