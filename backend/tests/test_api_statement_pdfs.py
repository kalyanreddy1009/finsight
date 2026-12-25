"""Uploading bank statement PDFs through the API."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.api_helpers import API, ApiEnv, build_env, key
from tests.statement_pdfs import StatementSpec, make_statement_pdf, sample_rows

START, END = date(2026, 1, 1), date(2026, 1, 31)
CSV = b"date,description,debit,credit,balance\n02/01/2026,Salary,,5000.00,15000.00\n"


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


def _upload(env: ApiEnv, account_id: str, content: bytes, kind: str = "BANK_PDF") -> Any:
    return env.client.post(
        f"{API}/statements/upload",
        data={"account_id": account_id, "statement_kind": kind},
        files={"file": ("statement.pdf", content, "application/pdf")},
    )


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
