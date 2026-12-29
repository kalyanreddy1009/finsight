"""Uploads ask the local similarity model about the rows that no rule matched."""

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import numpy as np
import pytest

from app.ingestion.embedding_model import EmbeddingModel
from tests.api_helpers import API, ApiEnv, build_env
from tests.test_api_statements import MASTER_KEY, approve_all, commit, review_rows, statement_csv, upload
from tests.test_statement_document import upload_pdf

VODAFONE_ROWS = ["02/11/2026,VODAFONE,500.00,,9500.00", "03/11/2026,NETFLIX,199.00,,9301.00"]
EMI_CSV = b"date,description,debit,credit,balance\n03/11/2026,INTEREST ON EMI,1000.00,,\n"


class SameName:
    """Finds every name equal to every other, and tells the test when it is asked."""

    def __init__(self, on_use: Callable[[], None] = lambda: None) -> None:
        self.asked: list[str] = []
        self._on_use = on_use

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        self.asked.extend(texts)
        self._on_use()
        return np.ones((len(texts), 1), dtype=np.float32)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[ApiEnv]:
    built = build_env(tmp_path, master_key=MASTER_KEY, docs_dir=str(tmp_path / "docs"))
    category = built.category("Everything")
    with built.db() as conn:
        conn.execute("UPDATE merchants SET default_category_id = ?", (category,))
        conn.commit()
    yield built
    built.assert_ledger_clean()


def test_an_unmatched_csv_row_gets_a_suggestion_to_review(env: ApiEnv) -> None:
    env.app.state.embedding_model = model = SameName()

    response = upload(env, env.account("HDFC"), statement_csv(VODAFONE_ROWS))

    assert response.status_code == 201, response.text
    unknown, known = review_rows(env, response.json()["data"]["statement_id"])
    assert unknown["confidence_score"] == 0.75
    assert unknown["merchant_id"] is None  # a guess is never stored as the merchant
    assert unknown["row_status"] == "PENDING_REVIEW"
    assert known["confidence_score"] > 0.95
    # The rows come first, then the known names: only the unmatched row is among the rows.
    assert model.asked[0] == "VODAFONE"
    assert model.asked.count("NETFLIX") == 1


def test_a_bank_pdf_asks_the_model_too(env: ApiEnv) -> None:
    env.app.state.embedding_model = model = SameName()

    statement_id, _ = upload_pdf(env)

    assert model.asked
    assert 0.75 in {row["confidence_score"] for row in review_rows(env, statement_id)}


def test_a_missing_model_does_not_stop_the_import(env: ApiEnv, tmp_path: Path) -> None:
    env.app.state.embedding_model = EmbeddingModel(tmp_path / "nowhere")

    response = upload(env, env.account("HDFC"), statement_csv(VODAFONE_ROWS))

    assert response.status_code == 201, response.text
    unknown = review_rows(env, response.json()["data"]["statement_id"])[0]
    assert (unknown["confidence_score"], unknown["merchant_id"]) == (0.0, None)


def test_a_device_revoked_while_names_are_compared_stores_nothing(env: ApiEnv) -> None:
    def revoke() -> None:
        with env.db() as conn:
            conn.execute("UPDATE devices SET is_revoked = 1 WHERE id = ?", (env.device_id,))
            conn.commit()

    env.app.state.embedding_model = SameName(revoke)

    response = upload(env, env.account("HDFC"), statement_csv(VODAFONE_ROWS))

    assert response.status_code == 401, response.text
    assert env.sql("SELECT COUNT(*) FROM statements")[0][0] == 0


def test_correcting_a_suggested_category_teaches_no_merchant(env: ApiEnv) -> None:
    env.app.state.embedding_model = SameName()
    before = env.sql("SELECT id, default_category_id FROM merchants ORDER BY id")
    response = upload(env, env.account("HDFC"), statement_csv(VODAFONE_ROWS))
    statement_id = response.json()["data"]["statement_id"]
    guessed = review_rows(env, statement_id)[0]

    changed = env.client.patch(
        f"{API}/statements/rows/{guessed['id']}", json={"suggested_category_id": env.category("Phone")}
    )
    approve_all(env, statement_id)
    committed = commit(env, statement_id)

    assert (changed.status_code, committed.status_code) == (200, 201), committed.text
    after = env.sql("SELECT id, default_category_id FROM merchants ORDER BY id")
    assert [tuple(row) for row in after] == [tuple(row) for row in before]


def test_a_card_emi_approved_by_rule_carries_no_guess(env: ApiEnv) -> None:
    env.app.state.embedding_model = model = SameName()
    card = env.account("Card", "CREDIT_CARD")

    response = env.client.post(
        f"{API}/statements/upload",
        data={
            "account_id": card,
            "statement_kind": "CSV",
            "opening_outstanding_minor": "0",
            "closing_outstanding_minor": "100000",
        },
        files={"file": ("card.csv", EMI_CSV, "text/csv")},
    )

    assert response.status_code == 201, response.text
    row = review_rows(env, response.json()["data"]["statement_id"])[0]
    assert model.asked
    assert row["row_status"] == "AUTO_APPROVED"
    assert (row["confidence_score"], row["merchant_id"]) == (0.0, None)
