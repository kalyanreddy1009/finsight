import asyncio
import logging
import math
import os
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from app.database import seed
from app.database.seed import seed_merchant_library
from app.finance import chart
from app.ingestion.embedding_model import EmbeddingModel
from app.ingestion.merchant_suggester import (
    MAX_KEYS,
    MIN_SIMILARITY,
    known_names,
    match,
    suggest,
    unmatched_keys,
)
from app.ingestion.pipeline import check_statement_upload, get_review, store_parsed_statement
from app.ingestion.rule_categorizer import AliasEntry, categorize, load_merchants
from tests.ingestion_fakes import (
    InMemoryDocumentStore,
    add_merchant,
    make_account,
    make_statement,
    verify_layout,
)

REAL_MODEL_DIR = os.environ.get("FINSIGHT_TEST_EMBEDDING_MODEL_DIR", "")
D = date(2026, 3, 10)
KEY = [1.0, 0.0]


class FakeModel:
    """Each text maps to a chosen vector; the vectors are unit length, so dot product is similarity."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return np.array([self.vectors[text] for text in texts], dtype=np.float32)


def at_similarity(similarity: float) -> list[float]:
    return [similarity, math.sqrt(1.0 - similarity * similarity)]


@pytest.fixture
def food(conn):
    return chart.create_category(conn, name="Food", category_type="EXPENSE")[0]


def run_suggest(conn, parsed, model):
    return asyncio.run(suggest(conn, parsed, model))


def add_alias(conn, merchant_id, key, source):
    conn.execute(
        "INSERT INTO merchant_aliases (id, merchant_id, descriptor_key, source) VALUES (?, ?, ?, ?)",
        (f"alias-{key}-{source}-{merchant_id}", merchant_id, key, source),
    )


def test_match_suggests_at_exactly_the_minimum_similarity():
    model = FakeModel({"RAVI": KEY, "RAVI STORES": at_similarity(MIN_SIMILARITY)})
    assert match(model, ["RAVI"], [("RAVI STORES", "m1")]) == {"RAVI": "m1"}


def test_match_drops_a_score_just_below_the_minimum():
    model = FakeModel({"RAVI": KEY, "RAVI STORES": at_similarity(0.8199)})
    assert match(model, ["RAVI"], [("RAVI STORES", "m1")]) == {}


def test_match_takes_the_highest_similarity():
    model = FakeModel({"RAVI": KEY, "A": at_similarity(0.85), "B": at_similarity(0.9)})
    assert match(model, ["RAVI"], [("A", "m1"), ("B", "m2")]) == {"RAVI": "m2"}


def test_match_ties_go_to_the_earlier_name():
    model = FakeModel({"RAVI": KEY, "A": at_similarity(0.9), "B": at_similarity(0.9)})
    assert match(model, ["RAVI"], [("A", "m1"), ("B", "m2")]) == {"RAVI": "m1"}


def test_known_names_let_a_user_alias_win_over_a_library_alias(conn, food):
    library = add_merchant(conn, "Library Shop", food)
    user = add_merchant(conn, "My Shop", food)
    # The schema keeps one alias per key, so the equal-key case is built on the index directly.
    index = replace(
        load_merchants(conn),
        aliases=(AliasEntry("RAVI", library, "LIBRARY"), AliasEntry("RAVI", user, "USER")),
    )
    assert dict(known_names(index))["RAVI"] == user


def test_known_names_include_canonical_names_and_skip_empty_keys(conn, food):
    merchant = add_merchant(conn, "Domino's", food)
    add_alias(conn, merchant, "", "USER")
    names = dict(known_names(load_merchants(conn)))
    assert names["DOMINOS"] == merchant
    assert "" not in names


def test_deleted_merchant_is_not_suggested(conn, food):
    merchant = add_merchant(conn, "Gone Shop", food)
    add_alias(conn, merchant, "GONE SHOP", "USER")
    conn.execute("DELETE FROM merchants WHERE id = ?", (merchant,))
    assert "GONE SHOP" not in dict(known_names(load_merchants(conn)))


def test_rules_win_over_a_suggestion(conn, food):
    swiggy = add_merchant(conn, "Swiggy", food, aliases=["swiggy"])
    other = add_merchant(conn, "Other", food)
    match_found = categorize(
        conn, clean_description="SWIGGY ORDER", extracted_vpa=None, direction="DEBIT",
        suggestions={"SWIGGY ORDER": other},
    )  # fmt: skip
    assert (match_found.merchant_id, match_found.stage) == (swiggy, "ALIAS")


def test_suggestion_on_an_income_row_falls_to_uncategorized_income(conn, food):
    merchant = add_merchant(conn, "Ravi Stores", food)
    model = FakeModel({"RAVI KUMAR": KEY, "RAVI STORES": at_similarity(0.9)})
    parsed = make_statement([(D, "RAVI KUMAR", 0, 50_000)])
    suggestions = run_suggest(conn, parsed, model)
    cat = categorize(
        conn, clean_description="RAVI KUMAR", extracted_vpa=None, direction="CREDIT",
        suggestions=suggestions,
    )  # fmt: skip
    assert (cat.merchant_id, cat.category_id, cat.stage) == (
        merchant, seed.UNCATEGORIZED_INCOME_CATEGORY_ID, "SIMILAR",
    )  # fmt: skip


def test_digits_and_short_keys_are_not_sent_to_the_model(conn, food):
    add_merchant(conn, "Swiggy", food, aliases=["swiggy"])
    parsed = make_statement([(D, "12345 67890", 100, 0), (D, "AB", 100, 0), (D, "RAVI KUMAR", 100, 0)])
    assert unmatched_keys(conn, load_merchants(conn), parsed) == ("RAVI KUMAR",)


def test_rows_matched_by_a_rule_are_not_sent_to_the_model(conn, food):
    add_merchant(conn, "Swiggy", food, aliases=["swiggy"])
    parsed = make_statement([(D, "SWIGGY ORDER", 100, 0), (D, "RAVI KUMAR", 100, 0)])
    assert unmatched_keys(conn, load_merchants(conn), parsed) == ("RAVI KUMAR",)


def test_unmatched_keys_are_capped(conn):
    rows = [(D, f"SHOP {chr(65 + i // 26)}{chr(65 + i % 26)}", 100, 0) for i in range(MAX_KEYS + 100)]
    keys = unmatched_keys(conn, load_merchants(conn), make_statement(rows))
    assert len(keys) == MAX_KEYS
    assert keys[0] == "SHOP AA"


def test_no_model_gives_no_suggestions(conn, food):
    add_merchant(conn, "Ravi Stores", food)
    parsed = make_statement([(D, "RAVI KUMAR", 100, 0)])
    assert run_suggest(conn, parsed, None) == {}


def test_nothing_unmatched_means_the_model_is_not_called(conn, food):
    add_merchant(conn, "Swiggy", food, aliases=["swiggy"])
    model = FakeModel({})
    parsed = make_statement([(D, "SWIGGY ORDER", 100, 0)])
    assert run_suggest(conn, parsed, model) == {}
    assert model.calls == 0


def test_unavailable_model_gives_nothing_and_one_warning_without_row_text(conn, food, tmp_path, caplog):
    add_merchant(conn, "Swiggy", food, aliases=["swiggy"])
    parsed = make_statement([(D, "RAVI KUMAR", 100, 0), (D, "PRIYA SHARMA", 100, 0)])
    with caplog.at_level(logging.WARNING):
        result = run_suggest(conn, parsed, EmbeddingModel(tmp_path / "missing"))
    warnings = [r for r in caplog.records if r.name == "app.ingestion.merchant_suggester"]
    assert result == {}
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert "RAVI" not in warnings[0].getMessage() and "PRIYA" not in warnings[0].getMessage()


def test_similar_suggestion_is_pending_review_through_the_pipeline(conn, food):
    account = make_account(conn)
    merchant = add_merchant(conn, "Ravi Kumar Stores", food)
    model = FakeModel({"RAVI KUMAR": KEY, "RAVI KUMAR STORES": at_similarity(0.9)})
    parsed = make_statement([(D, "RAVI KUMAR", 25_000, 0)], opening=100_000)
    suggestions = run_suggest(conn, parsed, model)
    upload = check_statement_upload(
        conn, account_id=account, filename="stmt.csv", content=b"csv-similar",
        statement_kind="CSV",
    )  # fmt: skip
    result = store_parsed_statement(
        conn, upload, parsed, document_store=InMemoryDocumentStore(),
        verify_layout=verify_layout, suggestions=suggestions,
    )  # fmt: skip
    row = get_review(conn, result.statement_id).rows[0]
    assert (row["row_status"], row["merchant_id"], row["suggested_category_id"]) == (
        "PENDING_REVIEW", merchant, food,
    )  # fmt: skip
    assert row["confidence_score"] == 0.75


@pytest.mark.skipif(not REAL_MODEL_DIR, reason="set FINSIGHT_TEST_EMBEDDING_MODEL_DIR to run")
@pytest.mark.parametrize(
    ("narration", "expected_name"),
    [("VODAFONE", "Vi"), ("DOMINO PIZZA", "Domino's"), ("RELIANCE FRESH", None), ("RAVI KUMAR", None)],
)
def test_real_model_suggestions_for_library_merchants(conn, narration, expected_name):
    seed_merchant_library(conn)
    model = EmbeddingModel(Path(REAL_MODEL_DIR))
    suggestions = run_suggest(conn, make_statement([(D, narration, 10_000, 0)]), model)
    if expected_name is None:
        assert suggestions == {}
        return
    expected_id = conn.execute(
        "SELECT id FROM merchants WHERE canonical_name = ?", (expected_name,)
    ).fetchone()[0]
    assert suggestions == {narration: expected_id}
