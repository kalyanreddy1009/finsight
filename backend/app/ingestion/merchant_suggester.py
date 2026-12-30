"""Finds the known merchant with the most similar name for rows that no rule matched (local model).

Only its category is suggested, for review; it never sets the merchant or approves a row.
"""

import logging
import sqlite3
from collections.abc import Sequence

from anyio import to_thread

from app.ingestion.base_parser import ParsedStatement
from app.ingestion.embedding_model import EmbeddingModel, EmbeddingUnavailableError
from app.ingestion.merchant_cleaner import descriptor_key
from app.ingestion.normalizer import IndianBankingNormalizer
from app.ingestion.rule_categorizer import MerchantIndex, categorize, load_merchants

logger = logging.getLogger(__name__)

MIN_SIMILARITY = 0.82
MAX_KEYS = 500
MIN_LETTERS = 3
# float32 arithmetic can land a score that is exactly 0.82 a hair below it.
_SCORE_PLACES = 6


def _has_letters(key: str) -> bool:
    return sum(ch.isalpha() for ch in key) >= MIN_LETTERS


def unmatched_keys(
    conn: sqlite3.Connection, index: MerchantIndex, parsed: ParsedStatement
) -> tuple[str, ...]:
    """Distinct descriptor keys, in row order, of rows that no rule matched."""
    result = IndianBankingNormalizer.normalize_and_verify_rows(
        "", parsed.opening_balance_minor, parsed.closing_balance_minor, list(parsed.rows)
    )
    keys: dict[str, None] = {}
    for candidate in result.candidates:
        if len(keys) >= MAX_KEYS:
            break
        cat = categorize(
            conn, clean_description=candidate.clean_description, extracted_vpa=candidate.extracted_vpa,
            direction=candidate.direction, merchants=index,
        )  # fmt: skip
        key = descriptor_key(candidate.clean_description)
        if cat.stage == "NONE" and _has_letters(key):
            keys.setdefault(key)
    return tuple(keys)


def known_names(index: MerchantIndex) -> tuple[tuple[str, str], ...]:
    """(descriptor key, merchant id) for every alias and canonical name; USER aliases win ties."""
    names: dict[str, str] = {}
    for entry in sorted(index.aliases, key=lambda e: e.source != "USER"):
        if entry.descriptor_key and entry.merchant_id in index.by_id:
            names.setdefault(entry.descriptor_key, entry.merchant_id)
    for merchant in index.merchants:
        key = descriptor_key(merchant["canonical_name"])
        if key:
            names.setdefault(key, merchant["id"])
    return tuple(names.items())


def match(model: EmbeddingModel, keys: Sequence[str], names: Sequence[tuple[str, str]]) -> dict[str, str]:
    """Key -> merchant id of the most similar name, when the similarity is at least MIN_SIMILARITY."""
    if not keys or not names:
        return {}
    vectors = model.embed([*keys, *(name for name, _ in names)])
    key_vectors, name_vectors = vectors[: len(keys)], vectors[len(keys) :]
    scores = key_vectors @ name_vectors.T
    suggestions: dict[str, str] = {}
    for row, key in enumerate(keys):
        best = int(scores[row].argmax())
        if round(float(scores[row][best]), _SCORE_PLACES) >= MIN_SIMILARITY:
            suggestions[key] = names[best][1]
    return suggestions


async def suggest(
    conn: sqlite3.Connection, parsed: ParsedStatement, model: EmbeddingModel | None
) -> dict[str, str]:
    """Suggestions for the statement's unmatched rows; {} when there is no model or nothing to match."""
    if model is None:
        return {}
    index = load_merchants(conn)
    keys = unmatched_keys(conn, index, parsed)
    if not keys:
        return {}
    names = known_names(index)
    try:
        return await to_thread.run_sync(match, model, keys, names)
    except EmbeddingUnavailableError as error:
        logger.warning("Merchant suggestions skipped: %s", error)
        return {}
