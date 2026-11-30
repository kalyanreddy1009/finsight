"""Merchant directory, review of unmatched descriptors, and the user's alias corrections."""

import sqlite3
import uuid
from dataclasses import dataclass
from typing import Any

from app.database.session import transaction
from app.ingestion.merchant_cleaner import descriptor_key, key_similarity
from app.ingestion.rule_categorizer import (
    DESCRIPTOR_CONFIDENCE,
    MerchantIndex,
    load_merchants,
    match_descriptor_alias,
)

REVIEW_SCAN_LIMIT = 5000
SUGGESTION_MIN_RATIO = 0.70

# Live, posted expense debits: the same population the budgets count.
_COUNTED_EXPENSE_SQL = (
    "FROM transactions t JOIN journal_entries e ON e.id = t.journal_entry_id "
    "WHERE e.status = 'POSTED' AND t.review_status != 'SUPERSEDED' "
    "AND t.transaction_type = 'EXPENSE' AND t.direction = 'DEBIT'"
)


class AliasConflictError(Exception):
    """The descriptor key already belongs to a different merchant."""


@dataclass(frozen=True)
class AliasAssignment:
    merchant_id: str
    merchant_name: str
    updated_transactions: int
    created: bool


def list_merchants(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT m.id, m.canonical_name AS name, "
        "(SELECT COUNT(*) FROM merchant_aliases a WHERE a.merchant_id = m.id) AS alias_count, "
        "(SELECT COUNT(*) FROM transactions t WHERE t.merchant_id = m.id "
        "AND t.review_status != 'SUPERSEDED') AS transaction_count "
        "FROM merchants m ORDER BY m.canonical_name COLLATE NOCASE, m.id"
    ).fetchall()
    return [dict(row) for row in rows]


def _group_by_key(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Group newest-first rows by descriptor key; the first row seen gives the sample and last_seen."""
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = descriptor_key(row["clean_description"])
        if not key:
            continue
        group = groups.get(key)
        if group is None:
            groups[key] = {
                "descriptor_key": key,
                "sample_description": row["description"],
                "transaction_count": 1,
                "total_minor": row["user_share_minor"],
                "last_seen": row["transaction_date"],
            }
        else:
            group["transaction_count"] += 1
            group["total_minor"] += row["user_share_minor"]
    return list(groups.values())


def _suggestion_candidates(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """(merchant id, merchant name, comparable key) for every merchant name and alias key."""
    merchants = conn.execute("SELECT id, canonical_name FROM merchants").fetchall()
    aliases = conn.execute(
        "SELECT a.descriptor_key, m.id, m.canonical_name FROM merchant_aliases a "
        "JOIN merchants m ON m.id = a.merchant_id"
    ).fetchall()
    candidates = [(m["id"], m["canonical_name"], descriptor_key(m["canonical_name"])) for m in merchants]
    candidates += [(a["id"], a["canonical_name"], a["descriptor_key"]) for a in aliases]
    return [candidate for candidate in candidates if candidate[2]]


def _suggestion(merchant_id: str, name: str, confidence_pct: int) -> dict[str, Any]:
    return {"merchant_id": merchant_id, "merchant_name": name, "confidence_pct": confidence_pct}


def _alias_suggestion(index: MerchantIndex, key: str) -> dict[str, Any] | None:
    """Same whole-token rule as categorize: a known alias contained in the key scores as auto-approve."""
    entry = match_descriptor_alias(index, key)
    if entry is None:
        return None
    merchant = index.by_id[entry.merchant_id]
    return _suggestion(merchant["id"], merchant["canonical_name"], round(DESCRIPTOR_CONFIDENCE * 100))


def _fuzzy_suggestion(key: str, candidates: list[tuple[str, str, str]]) -> dict[str, Any] | None:
    best: tuple[str, str] | None = None
    best_ratio = 0.0
    for merchant_id, name, candidate_key in candidates:
        ratio = key_similarity(key, candidate_key, SUGGESTION_MIN_RATIO)
        if ratio >= SUGGESTION_MIN_RATIO and ratio > best_ratio:
            best, best_ratio = (merchant_id, name), ratio
    if best is None:
        return None
    return _suggestion(best[0], best[1], round(best_ratio * 100))


def _suggest(
    key: str, index: MerchantIndex, candidates: list[tuple[str, str, str]]
) -> dict[str, Any] | None:
    """Alias match first (97); only when none applies, the best fuzzy name or alias (>= 70%)."""
    alias = _alias_suggestion(index, key)
    if alias is not None:
        return alias
    return _fuzzy_suggestion(key, candidates)


def review_groups(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    """Unlinked expense descriptors, largest total first; suggestions only for the returned groups."""
    rows = conn.execute(
        "SELECT t.description, t.clean_description, t.user_share_minor, t.transaction_date "
        f"{_COUNTED_EXPENSE_SQL} AND t.merchant_id IS NULL "
        "ORDER BY t.transaction_date DESC, t.id DESC LIMIT ?",
        (REVIEW_SCAN_LIMIT,),
    ).fetchall()
    groups = sorted(_group_by_key(rows), key=lambda g: (-g["total_minor"], g["descriptor_key"]))[:limit]
    if not groups:
        return []
    index = load_merchants(conn)
    candidates = _suggestion_candidates(conn)
    return [{**group, "suggestion": _suggest(group["descriptor_key"], index, candidates)} for group in groups]


def _merchant_by_name(conn: sqlite3.Connection, name: str) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT id, canonical_name FROM merchants WHERE canonical_name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    return None if row is None else (row["id"], row["canonical_name"])


def _create_merchant(conn: sqlite3.Connection, name: str) -> tuple[str, str]:
    merchant_id = str(uuid.uuid4())
    conn.execute("INSERT INTO merchants (id, canonical_name) VALUES (?, ?)", (merchant_id, name))
    return merchant_id, name


def _backfill_merchant(conn: sqlite3.Connection, key: str, merchant_id: str) -> int:
    """Link unlinked counted expense debits whose descriptor key is ``key``. Metadata only."""
    rows = conn.execute(
        f"SELECT t.id, t.clean_description {_COUNTED_EXPENSE_SQL} AND t.merchant_id IS NULL"
    ).fetchall()
    matches = [(merchant_id, row["id"]) for row in rows if descriptor_key(row["clean_description"]) == key]
    conn.executemany(
        "UPDATE transactions SET merchant_id = ? WHERE id = ? AND merchant_id IS NULL", matches
    )
    return len(matches)


def assign_alias(conn: sqlite3.Connection, key: str, merchant_name: str) -> AliasAssignment:
    """Map a normalised descriptor key to a merchant (created if needed) and link matching rows."""
    with transaction(conn):
        existing = conn.execute(
            "SELECT merchant_id, source FROM merchant_aliases WHERE descriptor_key = ?", (key,)
        ).fetchone()
        named = _merchant_by_name(conn, merchant_name)
        if existing is not None and existing["source"] == "USER":
            if named is None or named[0] != existing["merchant_id"]:
                raise AliasConflictError(key)
            merchant = named
            created = False
        else:
            # A new key, or a bundled LIBRARY alias the user is correcting: point it at the user's merchant.
            merchant = named or _create_merchant(conn, merchant_name)
            if existing is None:
                conn.execute(
                    "INSERT INTO merchant_aliases (id, merchant_id, descriptor_key, source) "
                    "VALUES (?, ?, ?, 'USER')",
                    (str(uuid.uuid4()), merchant[0], key),
                )
            else:
                conn.execute(
                    "UPDATE merchant_aliases SET merchant_id = ?, source = 'USER' WHERE descriptor_key = ?",
                    (merchant[0], key),
                )
            created = True
        updated = _backfill_merchant(conn, key, merchant[0])
    return AliasAssignment(merchant[0], merchant[1], updated, created)
