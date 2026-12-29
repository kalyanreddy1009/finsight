"""Rule-based merchant and category matcher.

Stages, in order: exact VPA, user descriptor alias, existing merchant regex/substring alias,
library descriptor alias, fuzzy descriptor match, then the category of a similar name (local model).
The user's own rules always outrank the bundled library. Only the first four can reach the auto-approve
threshold; a similar name only suggests a category for review and never sets the merchant.
"""

import json
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.database import seed
from app.ingestion.merchant_cleaner import descriptor_key, key_similarity

VPA_CONFIDENCE = 0.99
DESCRIPTOR_CONFIDENCE = 0.97
ALIAS_CONFIDENCE = 0.96
FUZZY_CONFIDENCE = 0.80
FUZZY_MIN_RATIO = 0.85
SIMILAR_CONFIDENCE = 0.75
MAX_PATTERN_LENGTH = 200
MAX_MATCH_TEXT_LENGTH = 200
REGEX_PREFIX = "re:"
# A quantified group such as (a+)+ can backtrack catastrophically; such patterns are never run.
_QUANTIFIED_GROUP = re.compile(r"\)\s*[+*{]")

Stage = Literal["VPA", "LIBRARY_ALIAS", "USER_ALIAS", "ALIAS", "FUZZY", "SIMILAR", "NONE"]


@dataclass(frozen=True)
class CategoryMatch:
    merchant_id: str | None
    category_id: str
    confidence: float
    stage: Stage


@dataclass(frozen=True)
class AliasEntry:
    descriptor_key: str
    merchant_id: str
    source: str  # 'LIBRARY' | 'USER'


@dataclass(frozen=True)
class MerchantIndex:
    """Merchants and descriptor aliases loaded once per batch; aliases are longest-first."""

    merchants: tuple[sqlite3.Row, ...]
    by_id: Mapping[str, sqlite3.Row]
    aliases: tuple[AliasEntry, ...]


def _uncategorized_id(direction: str) -> str:
    if direction == "CREDIT":
        return seed.UNCATEGORIZED_INCOME_CATEGORY_ID
    return seed.UNCATEGORIZED_EXPENSE_CATEGORY_ID


def _json_strings(raw: str | None) -> list[str]:
    try:
        data = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, str) and item]


def _alias_matches(alias: str, description: str) -> bool:
    if alias.startswith(REGEX_PREFIX):
        pattern = alias[len(REGEX_PREFIX) :]
        if not pattern or len(pattern) > MAX_PATTERN_LENGTH or _QUANTIFIED_GROUP.search(pattern):
            return False
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error:
            return False
        return compiled.search(description[:MAX_MATCH_TEXT_LENGTH]) is not None
    return alias.lower() in description.lower()


def _usable_category(conn: sqlite3.Connection, category_id: str | None, direction: str) -> str | None:
    """Return the category id only if it can be posted for this direction."""
    if category_id is None:
        return None
    expected = "INCOME" if direction == "CREDIT" else "EXPENSE"
    row = conn.execute("SELECT category_type FROM categories WHERE id = ?", (category_id,)).fetchone()
    if row is None or row["category_type"] != expected:
        return None
    return category_id


def _result(
    conn: sqlite3.Connection, merchant: sqlite3.Row, direction: str, confidence: float, stage: Stage
) -> CategoryMatch:
    category_id = _usable_category(conn, merchant["default_category_id"], direction)
    if category_id is None:
        return CategoryMatch(merchant["id"], _uncategorized_id(direction), 0.0, stage)
    return CategoryMatch(merchant["id"], category_id, confidence, stage)


def _alias_order(entry: AliasEntry) -> tuple[int, bool, str]:
    """Longest key first; on equal length a USER alias beats a LIBRARY one; then by key."""
    return (-len(entry.descriptor_key), entry.source != "USER", entry.descriptor_key)


def load_merchants(conn: sqlite3.Connection) -> MerchantIndex:
    """Merchants and aliases for a batch; load once and pass to ``categorize``."""
    merchants = conn.execute(
        "SELECT id, canonical_name, upi_vpa_patterns, aliases_json, default_category_id FROM merchants "
        "ORDER BY canonical_name, id"
    ).fetchall()
    alias_rows = conn.execute("SELECT descriptor_key, merchant_id, source FROM merchant_aliases").fetchall()
    aliases = sorted(
        (AliasEntry(r["descriptor_key"], r["merchant_id"], r["source"]) for r in alias_rows), key=_alias_order
    )
    return MerchantIndex(tuple(merchants), {m["id"]: m for m in merchants}, tuple(aliases))


def match_descriptor_alias(index: MerchantIndex, key: str, *, source: str | None = None) -> AliasEntry | None:
    """First alias (longest, USER first on ties) whose key appears in ``key`` as whole tokens.

    ``source`` restricts the search to 'USER' or 'LIBRARY' aliases.
    """
    padded = f" {key} "
    for entry in index.aliases:
        if source is not None and entry.source != source:
            continue
        if f" {entry.descriptor_key} " in padded:
            return entry
    return None


def _fuzzy_alias(index: MerchantIndex, key: str) -> AliasEntry | None:
    """Alias whose key is most similar to ``key`` at or above FUZZY_MIN_RATIO."""
    best: AliasEntry | None = None
    best_ratio = 0.0
    for entry in index.aliases:
        ratio = key_similarity(key, entry.descriptor_key, FUZZY_MIN_RATIO)
        if ratio >= FUZZY_MIN_RATIO and ratio > best_ratio:
            best, best_ratio = entry, ratio
    return best


def categorize(
    conn: sqlite3.Connection,
    *,
    clean_description: str,
    extracted_vpa: str | None,
    direction: str,
    merchants: MerchantIndex | None = None,
    suggestions: Mapping[str, str] | None = None,
) -> CategoryMatch:
    """Match a row to a merchant/category; fall back to Uncategorized with confidence 0.0.

    ``suggestions`` maps descriptor keys to merchant ids from the similarity model; it is used only
    when every rule stage failed.
    """
    index = load_merchants(conn) if merchants is None else merchants
    if extracted_vpa:
        vpa = extracted_vpa.lower()
        for merchant in index.merchants:
            if vpa in (p.lower() for p in _json_strings(merchant["upi_vpa_patterns"])):
                return _result(conn, merchant, direction, VPA_CONFIDENCE, "VPA")
    key = descriptor_key(clean_description)
    user = match_descriptor_alias(index, key, source="USER") if key else None
    if user is not None:
        return _result(conn, index.by_id[user.merchant_id], direction, DESCRIPTOR_CONFIDENCE, "USER_ALIAS")
    for merchant in index.merchants:
        if any(_alias_matches(a, clean_description) for a in _json_strings(merchant["aliases_json"])):
            return _result(conn, merchant, direction, ALIAS_CONFIDENCE, "ALIAS")
    library = match_descriptor_alias(index, key, source="LIBRARY") if key else None
    if library is not None:
        merchant = index.by_id[library.merchant_id]
        return _result(conn, merchant, direction, DESCRIPTOR_CONFIDENCE, "LIBRARY_ALIAS")
    fuzzy = _fuzzy_alias(index, key) if key else None
    if fuzzy is not None:
        return _result(conn, index.by_id[fuzzy.merchant_id], direction, FUZZY_CONFIDENCE, "FUZZY")
    suggested_id = suggestions.get(key) if suggestions and key else None
    suggested = index.by_id.get(suggested_id) if suggested_id else None
    category_id = _usable_category(conn, suggested["default_category_id"], direction) if suggested else None
    if category_id is not None:
        # The guessed merchant is not named: nobody can check it, and a later correction would teach it.
        return CategoryMatch(None, category_id, SIMILAR_CONFIDENCE, "SIMILAR")
    return uncategorized(direction)


def uncategorized(direction: str) -> CategoryMatch:
    return CategoryMatch(None, _uncategorized_id(direction), 0.0, "NONE")
