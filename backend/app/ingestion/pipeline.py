"""Statement ingestion: validate, dedupe, parse, verify balances, categorize and stage rows."""

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from app.database.session import transaction
from app.ingestion.base_parser import ParsedStatement, StatementParser
from app.ingestion.card_emi import EmiClass, EmiRow, classify_card_rows
from app.ingestion.normalizer import (
    IndianBankingNormalizer,
    NormalizationResult,
    NormalizedTransactionCandidate,
)
from app.ingestion.rule_categorizer import categorize, load_merchants, uncategorized
from app.ingestion.statement_accounts import account_for_statement, held_by_another_account
from app.ingestion.transfer_matching import (
    RowMatch,
    StageRow,
    find_linked_duplicate,
    match_staged_rows,
)
from app.ingestion.transfer_review import InvalidTransferUpdateError, apply_review_update
from app.ingestion.transfer_scoring import masked_last4

MAX_FILE_BYTES = 25 * 1024 * 1024
AUTO_APPROVE_CONFIDENCE = 0.95
PROVISIONAL_WINDOW_DAYS = 3
CARD_SUBTYPE = "CREDIT_CARD"
MAX_OUTSTANDING_MINOR = 10**15
STATEMENT_KINDS = ("BANK_PDF", "CARD_PDF", "CSV", "CAS_PDF")
BANK_PDF_KIND = "BANK_PDF"
_PDF_SIGNATURE = b"%PDF-"
_EDITABLE_STATUSES = ("PENDING_REVIEW", "AUTO_APPROVED", "USER_APPROVED", "REJECTED", "DUPLICATE")
_DUPLICATE_OVERRIDE_TARGETS = ("PENDING_REVIEW", "USER_APPROVED")
_TARGET_STATUSES = ("PENDING_REVIEW", "USER_APPROVED", "REJECTED")


class StatementRejectedError(Exception):
    """The upload was refused; the message starts with an UPPER_SNAKE code."""


class DuplicateStatementError(Exception):
    def __init__(self, statement_id: str) -> None:
        super().__init__(f"DUPLICATE_STATEMENT: already imported as {statement_id}")
        self.statement_id = statement_id


class StatementNotFoundError(ValueError):
    pass


class RowNotFoundError(ValueError):
    pass


class InvalidRowUpdateError(ValueError):
    pass


@dataclass(frozen=True)
class IngestResult:
    statement_id: str
    processing_status: str
    row_count: int
    auto_approved_count: int
    pending_review_count: int
    duplicate_count: int
    mismatch_count: int
    reconciliation_diff_minor: int
    account_id: str
    account_created: bool


@dataclass(frozen=True)
class CheckedUpload:
    """An upload that passed every check that needs no parsing."""

    account_id: str | None
    filename: str
    content: bytes = field(repr=False)
    statement_kind: str
    opening_outstanding_minor: int | None
    closing_outstanding_minor: int | None
    sha256_hex: str


@dataclass(frozen=True)
class StatementReview:
    statement: dict[str, Any]
    rows: tuple[dict[str, Any], ...]
    import_errors: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class _StagedRow:
    candidate: NormalizedTransactionCandidate
    page_number: int
    stated_balance_minor: int | None
    merchant_id: str | None
    category_id: str
    confidence: float
    status: str
    duplicate_of: str | None
    provisional_match: str | None
    balance_verified: bool = False
    match: RowMatch | None = None
    emi: EmiClass | None = None


# ------------------------------------------------------------------ validation


def _validate_file(content: bytes, kind: str) -> None:
    if len(content) > MAX_FILE_BYTES:
        raise StatementRejectedError("FILE_TOO_LARGE: statement files are limited to 25 MB")
    if kind not in STATEMENT_KINDS:
        raise StatementRejectedError("UNSUPPORTED_STATEMENT_KIND: unknown statement kind")
    if not content.startswith(_PDF_SIGNATURE):
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise StatementRejectedError("UNSUPPORTED_FILE_TYPE: expected a PDF or UTF-8 text") from None


def _validate_account(conn: sqlite3.Connection, account_id: str, kind: str) -> str:
    account = conn.execute(
        "SELECT is_active, account_subtype FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    if account is None:
        raise StatementRejectedError("ACCOUNT_NOT_FOUND: unknown account")
    if not account["is_active"]:
        raise StatementRejectedError("ACCOUNT_INACTIVE: account is not active")
    # A card owes its balance, so a bank statement's amounts would be booked the wrong way round.
    if kind == BANK_PDF_KIND and account["account_subtype"] == CARD_SUBTYPE:
        raise StatementRejectedError(
            "STATEMENT_KIND_MISMATCH: a bank statement cannot be imported into a credit card account"
        )
    return account["account_subtype"]


def _validate_outstanding(subtype: str | None, opening: int | None, closing: int | None) -> None:
    supplied = [v for v in (opening, closing) if v is not None]
    if not supplied:
        return
    if subtype != CARD_SUBTYPE:
        raise StatementRejectedError(
            "OUTSTANDING_NOT_APPLICABLE: outstanding amounts apply to credit cards only"
        )
    for value in supplied:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_OUTSTANDING_MINOR:
            raise StatementRejectedError(
                "INVALID_OUTSTANDING: outstanding must be a non-negative integer in paise"
            )


def _card_balances(
    subtype: str, parsed: ParsedStatement, opening: int | None, closing: int | None
) -> tuple[ParsedStatement, str]:
    """Apply user-supplied card outstanding amounts and report where the balances came from.

    The ledger keeps a liability as a NEGATIVE balance equal to what is owed, so an outstanding of
    N paise is the statement balance -N; purchases (debits) then lower it and payments raise it.
    Per-row stated balances are dropped when outstanding amounts are supplied: card exports state
    them in the owed-is-positive convention, and the opening/closing check already covers them.
    """
    if subtype != CARD_SUBTYPE or (opening is None and closing is None):
        return parsed, "STATEMENT" if parsed.closing_is_stated else "UNVERIFIED"
    rows = tuple(replace(r, stated_running_balance_minor=None) for r in parsed.rows)
    return (
        replace(
            parsed,
            rows=rows,
            opening_balance_minor=parsed.opening_balance_minor if opening is None else -opening,
            closing_balance_minor=parsed.closing_balance_minor if closing is None else -closing,
        ),
        "USER_SUPPLIED",
    )


def _existing_statement_id(conn: sqlite3.Connection, sha256_hex: str) -> str | None:
    row = conn.execute("SELECT id FROM statements WHERE file_hash_sha256 = ?", (sha256_hex,)).fetchone()
    return None if row is None else row["id"]


def _known_fingerprint(conn: sqlite3.Connection, account_id: str, parser_name: str) -> str | None:
    row = conn.execute(
        "SELECT layout_fingerprint FROM statements WHERE account_id = ? AND parser_name = ? "
        "AND processing_status = 'APPROVED' AND read_from_scan = 0 "
        "ORDER BY statement_end_date DESC, approved_at DESC, id DESC LIMIT 1",
        (account_id, parser_name),
    ).fetchone()
    return None if row is None else row["layout_fingerprint"]


# ------------------------------------------------------------- row classification


def find_duplicate_transaction(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    direction: str,
    amount_minor: int,
    external_reference: str | None,
    dedup_fingerprint: str,
    exclude_statement_id: str | None = None,
) -> str | None:
    """Id of an existing live transaction that this row repeats, or None.

    A reference match must also agree on amount and direction. Transactions that came from
    ``exclude_statement_id`` are ignored, so rows of one statement never duplicate each other.
    """
    row = conn.execute(
        "SELECT id FROM transactions WHERE account_id = ? "
        "AND review_status NOT IN ('SUPERSEDED', 'PROVISIONAL') "
        "AND (statement_id IS NULL OR statement_id IS NOT ?) "
        "AND ((? IS NOT NULL AND external_reference = ? AND amount_minor = ? AND direction = ?) "
        "OR dedup_fingerprint = ?) "
        "ORDER BY transaction_date, id LIMIT 1",
        (
            account_id,
            exclude_statement_id,
            external_reference,
            external_reference,
            amount_minor,
            direction,
            dedup_fingerprint,
        ),
    ).fetchone()
    return None if row is None else row["id"]


def find_provisional_match(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    direction: str,
    amount_minor: int,
    tx_date: date,
    external_reference: str | None,
    claimed: set[str],
    refunds_only: bool = False,
) -> str | None:
    rows = conn.execute(
        "SELECT id, transaction_date, external_reference FROM transactions WHERE account_id = ? "
        "AND review_status = 'PROVISIONAL' AND direction = ? AND amount_minor = ? "
        "AND (? = 0 OR transaction_type = 'REFUND')",
        (account_id, direction, amount_minor, int(refunds_only)),
    ).fetchall()
    best: tuple[int, str] | None = None
    for row in rows:
        if row["id"] in claimed:
            continue
        gap = abs((date.fromisoformat(row["transaction_date"]) - tx_date).days)
        same_ref = external_reference is not None and row["external_reference"] == external_reference
        if (gap <= PROVISIONAL_WINDOW_DAYS or same_ref) and (best is None or (gap, row["id"]) < best):
            best = (gap, row["id"])
    return None if best is None else best[1]


def find_any_duplicate(
    conn: sqlite3.Connection,
    account_id: str,
    *,
    direction: str,
    amount_minor: int,
    external_reference: str | None,
    dedup_fingerprint: str,
    exclude_statement_id: str | None = None,
) -> str | None:
    """A live transaction, or the transfer/reversal a committed row of this account links to."""
    kwargs: dict[str, Any] = {
        "direction": direction,
        "amount_minor": amount_minor,
        "external_reference": external_reference,
        "dedup_fingerprint": dedup_fingerprint,
        "exclude_statement_id": exclude_statement_id,
    }
    return find_duplicate_transaction(conn, account_id, **kwargs) or find_linked_duplicate(
        conn, account_id, **kwargs
    )


def _account_subtype(conn: sqlite3.Connection, account_id: str) -> str:
    return conn.execute("SELECT account_subtype FROM accounts WHERE id = ?", (account_id,)).fetchone()[0]


def _row_status(
    duplicate_of: str | None,
    emi: EmiClass | None,
    match: RowMatch | None,
    ready: bool,
    category_auto: bool,
) -> str:
    """Staging status; ``ready`` means the row's balance is verified and the statement reconciles."""
    if duplicate_of:
        return "DUPLICATE"
    approved, pending = "AUTO_APPROVED", "PENDING_REVIEW"
    if emi is not None:
        return approved if emi.kind and ready else pending
    if match is not None and match.status == "SUGGESTED":
        return pending
    if match is not None and (match.status == "AUTO" or match.reversal_role == "REVERSAL"):
        return approved if ready else pending
    return approved if category_auto and ready else pending


def _stage_rows(
    conn: sqlite3.Connection,
    account_id: str,
    parsed: ParsedStatement,
    result: NormalizationResult,
    reconciled: bool,
    trust_total: bool = False,
    suggestions: Mapping[str, str] | None = None,
) -> list[_StagedRow]:
    pairs = list(zip(parsed.rows, result.candidates, strict=True))
    duplicates = {
        c.row_index: find_any_duplicate(
            conn, account_id, direction=c.direction, amount_minor=c.amount_minor,
            external_reference=c.external_utr, dedup_fingerprint=c.dedup_fingerprint,
        )
        for _, c in pairs
    }  # fmt: skip
    emi = _emi_classes(conn, account_id, result.candidates, duplicates)
    stage_rows = [
        StageRow(c.row_index, c.tx_date, c.direction, c.amount_minor, c.raw_description, c.extracted_vpa)
        for c in result.candidates
        if duplicates[c.row_index] is None and c.row_index not in emi
    ]
    matches = match_staged_rows(conn, account_id, stage_rows)
    claimed: set[str] = set()
    staged: list[_StagedRow] = []
    merchants = load_merchants(conn)
    for raw, c in pairs:
        duplicate_of, row_emi, match = duplicates[c.row_index], emi.get(c.row_index), matches.get(c.row_index)
        cat = categorize(
            conn, clean_description=c.clean_description, extracted_vpa=c.extracted_vpa,
            direction=c.direction, merchants=merchants, suggestions=suggestions,
        )  # fmt: skip
        provisional = None
        if duplicate_of is None:
            provisional = find_provisional_match(
                conn, account_id, direction=c.direction, amount_minor=c.amount_minor,
                tx_date=c.tx_date, external_reference=c.external_utr, claimed=claimed,
            )  # fmt: skip
        if provisional:
            claimed.add(provisional)
        verified = c.balance_verified or (trust_total and reconciled)
        status = _row_status(
            duplicate_of, row_emi, match, verified and reconciled, cat.confidence >= AUTO_APPROVE_CONFIDENCE
        )
        if parsed.from_scan and status == "AUTO_APPROVED":
            status = "PENDING_REVIEW"
        if status == "AUTO_APPROVED" and cat.stage == "SIMILAR":
            cat = uncategorized(c.direction)  # approved as a transfer or EMI, so nobody would see the guess
        staged.append(
            _StagedRow(
                c,
                raw.page_number,
                raw.stated_running_balance_minor,
                cat.merchant_id,
                cat.category_id,
                cat.confidence,
                status,
                duplicate_of,
                provisional,
                verified,
                match,
                row_emi,
            )  # fmt: skip
        )
    return staged


def _emi_classes(
    conn: sqlite3.Connection,
    account_id: str,
    candidates: Sequence[NormalizedTransactionCandidate],
    duplicates: dict[int, str | None],
) -> dict[int, EmiClass]:
    if _account_subtype(conn, account_id) != "CREDIT_CARD":
        return {}
    rows = [
        EmiRow(c.row_index, c.direction, c.amount_minor, c.raw_description)
        for c in candidates
        if duplicates[c.row_index] is None
    ]
    return classify_card_rows(conn, account_id, rows)


# ----------------------------------------------------------------------- writes


def _insert_statement(
    conn: sqlite3.Connection,
    ids: tuple[str, str],
    kind: str,
    filename: str,
    file_info: tuple[str, str],
    parsed: ParsedStatement,
    computed: int,
    balance_source: str,
) -> None:
    statement_id, account_id = ids
    sha, path = file_info
    conn.execute(
        "INSERT INTO statements (id, account_id, statement_kind, original_filename, file_hash_sha256, "
        "layout_fingerprint, parser_name, parser_version, storage_path, statement_start_date, "
        "statement_end_date, opening_balance_minor, closing_balance_minor, computed_closing_minor, "
        "reconciliation_diff_minor, balance_source, read_from_scan, account_number_masked, "
        "processing_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'REVIEW_REQUIRED')",
        (
            statement_id, account_id, kind, filename, sha, parsed.layout_fingerprint, parsed.parser_name,
            parsed.parser_version, path, parsed.statement_start_date.isoformat(),
            parsed.statement_end_date.isoformat(), parsed.opening_balance_minor,
            parsed.closing_balance_minor, computed, computed - parsed.closing_balance_minor,
            balance_source, int(parsed.from_scan),
            None if parsed.from_scan or kind != BANK_PDF_KIND else parsed.account_number_masked,
        ),
    )  # fmt: skip


_ROW_COLUMNS = (
    "id, statement_id, row_index, page_number, tx_date, raw_description, clean_description, channel, "
    "extracted_vpa, external_reference, dedup_fingerprint, amount_minor, direction, stated_balance_minor, "
    "balance_verified, merchant_id, suggested_category_id, confidence_score, row_status, "
    "duplicate_of_transaction_id, provisional_match_transaction_id, transfer_status, transfer_account_id, "
    "transfer_counterpart_tx_id, transfer_score, transfer_reasons, reversal_role, emi_kind, review_hint"
)


def _insert_rows(conn: sqlite3.Connection, statement_id: str, staged: Sequence[_StagedRow]) -> None:
    placeholders = ", ".join("?" * len(_ROW_COLUMNS.split(",")))
    for s in staged:
        c, m = s.candidate, s.match or RowMatch()
        emi_kind = s.emi.kind if s.emi else None
        hint = (s.emi.hint if s.emi else None) or m.hint
        conn.execute(
            f"INSERT INTO statement_rows ({_ROW_COLUMNS}) VALUES ({placeholders})",  # noqa: S608
            (
                str(uuid.uuid4()), statement_id, c.row_index, s.page_number, c.tx_date.isoformat(),
                c.raw_description, c.clean_description, c.channel, c.extracted_vpa, c.external_utr,
                c.dedup_fingerprint, c.amount_minor, c.direction, s.stated_balance_minor,
                int(s.balance_verified), s.merchant_id, s.category_id, s.confidence, s.status,
                s.duplicate_of, s.provisional_match, m.status or "NONE", m.account_id,
                m.counterpart_tx_id, m.score, m.reasons_json(), m.reversal_role, emi_kind, hint,
            ),
        )  # fmt: skip


def _insert_mismatches(
    conn: sqlite3.Connection, statement_id: str, parsed: ParsedStatement, result: NormalizationResult
) -> None:
    raws = {r.row_index: r for r in parsed.rows}
    for m in result.mismatches:
        raw = raws[m.row_index]
        conn.execute(
            "INSERT INTO import_errors (id, statement_id, page_number, row_index, raw_row_text, "
            "error_code, error_message, expected_running_balance_minor, actual_running_balance_minor) "
            "VALUES (?, ?, ?, ?, ?, 'RUNNING_BALANCE_MISMATCH', ?, ?, ?)",
            (
                str(uuid.uuid4()), statement_id, raw.page_number, m.row_index, raw.raw_description,
                f"Running balance does not match the stated balance at row {m.row_index + 1}",
                m.expected_minor, m.stated_minor,
            ),
        )  # fmt: skip


def _audit(conn: sqlite3.Connection, statement_id: str, metadata: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO audit_events (id, event_type, target_object_type, target_object_id, metadata_json) "
        "VALUES (?, 'STATEMENT_UPLOADED', 'statement', ?, ?)",
        (str(uuid.uuid4()), statement_id, json.dumps(metadata, sort_keys=True)),
    )


def _count(staged: Sequence[_StagedRow], status: str) -> int:
    return sum(1 for r in staged if r.status == status)


def _check(conn: sqlite3.Connection, upload: CheckedUpload) -> None:
    """Refuses what can be refused without opening the file; account checks apply when one is given."""
    _validate_file(upload.content, upload.statement_kind)
    subtype = None
    if upload.account_id is not None:
        subtype = _validate_account(conn, upload.account_id, upload.statement_kind)
    _validate_outstanding(subtype, upload.opening_outstanding_minor, upload.closing_outstanding_minor)
    if (existing := _existing_statement_id(conn, upload.sha256_hex)) is not None:
        raise DuplicateStatementError(existing)


def check_statement_upload(
    conn: sqlite3.Connection,
    *,
    account_id: str | None,
    filename: str,
    content: bytes,
    statement_kind: str,
    opening_outstanding_minor: int | None = None,
    closing_outstanding_minor: int | None = None,
) -> CheckedUpload:
    upload = CheckedUpload(
        account_id,
        filename,
        content,
        statement_kind,
        opening_outstanding_minor,
        closing_outstanding_minor,
        hashlib.sha256(content).hexdigest(),
    )
    _check(conn, upload)
    return upload


def store_parsed_statement(
    conn: sqlite3.Connection,
    upload: CheckedUpload,
    parsed: ParsedStatement,
    *,
    document_store: Any,
    verify_layout: Callable[[str | None, str], None],
    suggestions: Mapping[str, str] | None = None,
) -> IngestResult:
    statement_id = str(uuid.uuid4())
    try:
        # One transaction: a new account is created with the statement, so a refusal leaves none behind.
        with transaction(conn):
            account_id, created = _resolve_account(conn, upload, parsed)
            resolved = replace(upload, account_id=account_id)
            result = _store_in_account(
                conn, statement_id, resolved, parsed, created,
                document_store=document_store, verify_layout=verify_layout, suggestions=suggestions,
            )  # fmt: skip
    except sqlite3.IntegrityError:
        if (existing := _existing_statement_id(conn, upload.sha256_hex)) is not None:
            raise DuplicateStatementError(existing) from None
        raise
    return result


def _resolve_account(
    conn: sqlite3.Connection, upload: CheckedUpload, parsed: ParsedStatement
) -> tuple[str, bool]:
    if upload.account_id is None:
        return account_for_statement(conn, parsed)
    if upload.statement_kind == BANK_PDF_KIND and not parsed.from_scan:
        _check_account_number(conn, upload.account_id, parsed)
    return upload.account_id, False


def _check_account_number(conn: sqlite3.Connection, account_id: str, parsed: ParsedStatement) -> None:
    row = conn.execute("SELECT account_number_masked FROM accounts WHERE id = ?", (account_id,)).fetchone()
    statement_last4 = masked_last4(parsed.account_number_masked)
    if row is None or statement_last4 is None:
        return
    account_last4 = masked_last4(row["account_number_masked"])
    if account_last4 is not None and account_last4 != statement_last4:
        raise StatementRejectedError(
            f"ACCOUNT_NUMBER_MISMATCH: the statement belongs to an account ending in {statement_last4}"
        )
    bank = (parsed.institution or "").strip()
    if account_last4 is None and bank and held_by_another_account(conn, bank, statement_last4, account_id):
        raise StatementRejectedError(
            f"ACCOUNT_NUMBER_MISMATCH: the statement belongs to another account ending in {statement_last4}"
        )


def _store_in_account(
    conn: sqlite3.Connection,
    statement_id: str,
    upload: CheckedUpload,
    parsed: ParsedStatement,
    created: bool,
    *,
    document_store: Any,
    verify_layout: Callable[[str | None, str], None],
    suggestions: Mapping[str, str] | None = None,
) -> IngestResult:
    _check(conn, upload)
    account_id, sha = upload.account_id, upload.sha256_hex
    # A scan's measured column positions wobble between scans, so only the strict header match applies.
    if not parsed.from_scan:
        verify_layout(_known_fingerprint(conn, account_id, parsed.parser_name), parsed.layout_fingerprint)
    parsed, balance_source = _card_balances(
        _account_subtype(conn, account_id),
        parsed,
        upload.opening_outstanding_minor,
        upload.closing_outstanding_minor,
    )
    result = IndianBankingNormalizer.normalize_and_verify_rows(
        account_id, parsed.opening_balance_minor, parsed.closing_balance_minor, list(parsed.rows)
    )
    diff = result.final_computed_balance_minor - parsed.closing_balance_minor
    reconciled = not result.mismatches and diff == 0
    staged = _stage_rows(
        conn, account_id, parsed, result, reconciled, balance_source == "USER_SUPPLIED", suggestions
    )
    path = document_store.save(upload.content, sha)
    _insert_statement(
        conn, (statement_id, account_id), upload.statement_kind, upload.filename, (sha, path), parsed,
        result.final_computed_balance_minor, balance_source,
    )  # fmt: skip
    _insert_rows(conn, statement_id, staged)
    _insert_mismatches(conn, statement_id, parsed, result)
    _audit(conn, statement_id, {"rows": len(staged), "kind": upload.statement_kind})
    return IngestResult(
        statement_id, "REVIEW_REQUIRED", len(staged), _count(staged, "AUTO_APPROVED"),
        _count(staged, "PENDING_REVIEW"), _count(staged, "DUPLICATE"), len(result.mismatches), diff,
        account_id, created,
    )  # fmt: skip


def ingest_statement(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    filename: str,
    content: bytes,
    statement_kind: str,
    parsers: Sequence[StatementParser],
    document_store: Any,
    verify_layout: Callable[[str | None, str], None],
    opening_outstanding_minor: int | None = None,
    closing_outstanding_minor: int | None = None,
    unlock: Callable[[bytes], bytes] | None = None,
) -> IngestResult:
    upload = check_statement_upload(
        conn,
        account_id=account_id,
        filename=filename,
        content=content,
        statement_kind=statement_kind,
        opening_outstanding_minor=opening_outstanding_minor,
        closing_outstanding_minor=closing_outstanding_minor,
    )
    parsed = parse_statement(upload, parsers, unlock)
    return store_parsed_statement(
        conn, upload, parsed, document_store=document_store, verify_layout=verify_layout
    )


def parse_statement(
    upload: CheckedUpload,
    parsers: Sequence[StatementParser],
    unlock: Callable[[bytes], bytes] | None = None,
) -> ParsedStatement:
    """Parse a checked upload with the first parser that recognises it; nothing is stored."""
    # Only the readable copy is parsed; the original bytes are what gets stored.
    readable = upload.content if unlock is None else unlock(upload.content)
    parser = next((p for p in parsers if p.can_parse(readable, upload.filename)), None)
    if parser is None:
        raise StatementRejectedError("NO_PARSER: no parser recognises this statement")
    return parser.parse(readable, upload.filename)


# ------------------------------------------------------------------ review API

_BALANCE_NOTES = {
    "UNVERIFIED": "This file does not state its closing balance, so FinSight could not check that "
    "every row is present.",
}
_SUMMARY_SQL = (
    "SELECT s.id, s.account_id, s.statement_kind, s.original_filename, s.parser_name, s.parser_version, "
    "s.statement_start_date, s.statement_end_date, s.opening_balance_minor, s.closing_balance_minor, "
    "s.computed_closing_minor, s.reconciliation_diff_minor, s.balance_source, s.processing_status, "
    "s.uploaded_at, s.approved_at, s.read_from_scan, a.name AS account_name FROM statements s "
    "JOIN accounts a ON a.id = s.account_id WHERE s.id = ?"
)


def get_review(conn: sqlite3.Connection, statement_id: str) -> StatementReview:
    stmt = conn.execute(_SUMMARY_SQL, (statement_id,)).fetchone()
    if stmt is None:
        raise StatementNotFoundError("Unknown statement.")
    rows = conn.execute(
        "SELECT * FROM statement_rows WHERE statement_id = ? ORDER BY row_index", (statement_id,)
    ).fetchall()
    errors = conn.execute(
        "SELECT * FROM import_errors WHERE statement_id = ? ORDER BY row_index, id", (statement_id,)
    ).fetchall()
    summary = dict(stmt)
    summary["balance_note"] = _BALANCE_NOTES.get(summary["balance_source"])
    summary["read_from_scan"] = bool(summary["read_from_scan"])
    return StatementReview(summary, tuple(_row_dict(r) for r in rows), tuple(dict(e) for e in errors))


def _row_dict(row: sqlite3.Row) -> dict[str, Any]:
    """A staged row as a dict; the reason codes are decoded from their JSON column."""
    out = dict(row)
    out.pop("original_category_id", None)  # internal bookkeeping for the commit, not part of the API
    out["transfer_reasons"] = json.loads(out["transfer_reasons"]) if out["transfer_reasons"] else []
    return out


def get_statement_row(conn: sqlite3.Connection, row_id: str) -> dict[str, Any]:
    """One staged row in the same shape ``get_review`` returns for each row."""
    row = conn.execute("SELECT * FROM statement_rows WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        raise RowNotFoundError("Unknown statement row.")
    return _row_dict(row)


def update_row(
    conn: sqlite3.Connection,
    row_id: str,
    *,
    row_status: str | None = None,
    suggested_category_id: str | None = None,
    transfer_decision: str | None = None,
    transfer_account_id: str | None = None,
    emi_kind: str | None = None,
) -> None:
    """Review a staged row: approve, reject or re-queue it, change its category, or settle whether
    it is a transfer (accept the suggestion, pick another own account, or "not a transfer") or a
    card EMI row. Accepting a transfer or EMI kind approves a pending row unless a status is given.
    """
    changes = (row_status, suggested_category_id, transfer_decision, transfer_account_id, emi_kind)
    if all(change is None for change in changes):
        raise InvalidRowUpdateError("Nothing to update.")
    if row_status is not None and row_status not in _TARGET_STATUSES:
        raise InvalidRowUpdateError("Row status cannot be set to that value.")
    with transaction(conn):
        row = conn.execute(_ROW_EDIT_SQL, (row_id,)).fetchone()
        if row is None:
            raise RowNotFoundError("Unknown statement row.")
        if row["processing_status"] != "REVIEW_REQUIRED" or row["row_status"] not in _EDITABLE_STATUSES:
            raise InvalidRowUpdateError("This row can no longer be changed.")
        is_duplicate = row["row_status"] == "DUPLICATE"
        if is_duplicate and row_status not in _DUPLICATE_OVERRIDE_TARGETS:
            raise InvalidRowUpdateError("A duplicate row can only be overridden to pending or approved.")
        if suggested_category_id is not None:
            _check_category(conn, suggested_category_id, row["direction"])
            conn.execute(
                "UPDATE statement_rows SET suggested_category_id = ?, original_category_id = "
                "CASE WHEN suggested_category_id IS ? THEN original_category_id "
                "ELSE COALESCE(original_category_id, suggested_category_id) END WHERE id = ?",
                (suggested_category_id, suggested_category_id, row_id),
            )
        try:
            approves = apply_review_update(
                conn, row, decision=transfer_decision, transfer_account_id=transfer_account_id,
                emi_kind=emi_kind,
            )  # fmt: skip
        except InvalidTransferUpdateError as exc:
            raise InvalidRowUpdateError(str(exc)) from None
        if row_status is None and approves and row["row_status"] == "PENDING_REVIEW":
            row_status = "USER_APPROVED"
        if row_status is not None:
            conn.execute(
                "UPDATE statement_rows SET row_status = ?, duplicate_override = ? WHERE id = ?",
                (row_status, 1 if is_duplicate else row["duplicate_override"], row_id),
            )


_ROW_EDIT_SQL = (
    "SELECT r.id, r.row_status, r.direction, r.duplicate_override, r.transfer_status, "
    "r.transfer_account_id, s.processing_status, s.account_id AS statement_account_id, "
    "a.account_subtype AS statement_account_subtype FROM statement_rows r "
    "JOIN statements s ON s.id = r.statement_id JOIN accounts a ON a.id = s.account_id WHERE r.id = ?"
)


def _check_category(conn: sqlite3.Connection, category_id: str, direction: str) -> None:
    cat = conn.execute("SELECT category_type FROM categories WHERE id = ?", (category_id,)).fetchone()
    expected = "INCOME" if direction == "CREDIT" else "EXPENSE"
    if cat is None or cat["category_type"] != expected:
        raise InvalidRowUpdateError(f"Category must exist and be of type {expected}.")
