"""Review-time edits of a staged row's transfer and EMI classification."""

import sqlite3

from app.ingestion.card_emi import EMI_DIRECTION, EMI_KINDS
from app.ingestion.transfer_scoring import CARD_SUBTYPE

DECISION_ACCEPT = "ACCEPT"
DECISION_NOT_TRANSFER = "NOT_TRANSFER"
EMI_NONE = "NONE"
_NON_FUNDING_SUBTYPES = ("REIMBURSEMENT_CLEARING", "OPENING_EQUITY", "SYSTEM_CATEGORY")
_ACCEPTABLE_STATUSES = ("SUGGESTED", "AUTO", "CONFIRMED")


class InvalidTransferUpdateError(ValueError):
    pass


def apply_review_update(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    decision: str | None,
    transfer_account_id: str | None,
    emi_kind: str | None,
) -> bool:
    """Apply the transfer/EMI part of a row update; True when the row counts as user-approved.

    ``row`` needs id, direction, transfer_status, transfer_account_id and the statement's
    account_id and account_subtype (as ``statement_account_*``).
    """
    if emi_kind is not None and (decision is not None or transfer_account_id is not None):
        raise InvalidTransferUpdateError("A row is either a card EMI row or a transfer, not both.")
    if emi_kind is not None:
        return _set_emi_kind(conn, row, emi_kind)
    if decision == DECISION_NOT_TRANSFER:
        if transfer_account_id is not None:
            raise InvalidTransferUpdateError("A row marked 'not a transfer' cannot have a target account.")
        _write_transfer(conn, row["id"], "REJECTED", None, clear_counterpart=True)
        return False
    if decision == DECISION_ACCEPT and row["transfer_status"] not in _ACCEPTABLE_STATUSES:
        raise InvalidTransferUpdateError("This row has no suggested transfer to accept.")
    target = transfer_account_id or (row["transfer_account_id"] if decision == DECISION_ACCEPT else None)
    if decision is None and transfer_account_id is None:
        return False
    if target is None:
        raise InvalidTransferUpdateError("Pick the own account this transfer goes to or comes from.")
    _check_target(conn, row, target)
    _write_transfer(
        conn, row["id"], "CONFIRMED", target, clear_counterpart=target != row["transfer_account_id"]
    )
    return True


def _check_target(conn: sqlite3.Connection, row: sqlite3.Row, target_id: str) -> None:
    target = conn.execute(
        "SELECT id, account_class, account_subtype, is_active FROM accounts WHERE id = ?", (target_id,)
    ).fetchone()
    if (
        target is None
        or not target["is_active"]
        or target["account_class"] not in ("ASSET", "LIABILITY")
        or target["account_subtype"] in _NON_FUNDING_SUBTYPES
    ):
        raise InvalidTransferUpdateError("The transfer target must be one of your active accounts.")
    if target_id == row["statement_account_id"]:
        raise InvalidTransferUpdateError("A transfer needs a different account than the statement's own.")
    sender_subtype = (
        row["statement_account_subtype"] if row["direction"] == "DEBIT" else target["account_subtype"]
    )
    if sender_subtype == CARD_SUBTYPE:
        raise InvalidTransferUpdateError("Money cannot be sent out of a credit card account.")


def _write_transfer(
    conn: sqlite3.Connection, row_id: str, status: str, target: str | None, *, clear_counterpart: bool
) -> None:
    conn.execute(
        "UPDATE statement_rows SET transfer_status = ?, transfer_account_id = ?, emi_kind = NULL, "
        "transfer_counterpart_tx_id = CASE WHEN ? THEN NULL ELSE transfer_counterpart_tx_id END "
        "WHERE id = ?",
        (status, target, int(clear_counterpart), row_id),
    )


def _set_emi_kind(conn: sqlite3.Connection, row: sqlite3.Row, emi_kind: str) -> bool:
    if emi_kind == EMI_NONE:
        conn.execute("UPDATE statement_rows SET emi_kind = NULL WHERE id = ?", (row["id"],))
        return False
    if emi_kind not in EMI_KINDS:
        raise InvalidTransferUpdateError("Unknown EMI kind.")
    if row["statement_account_subtype"] != CARD_SUBTYPE:
        raise InvalidTransferUpdateError("EMI rows exist on credit card statements only.")
    if EMI_DIRECTION[emi_kind] != row["direction"]:
        raise InvalidTransferUpdateError(
            f"A {emi_kind.lower()} row must be a {EMI_DIRECTION[emi_kind].lower()}."
        )
    conn.execute(
        "UPDATE statement_rows SET emi_kind = ?, transfer_status = 'NONE', transfer_account_id = NULL, "
        "transfer_counterpart_tx_id = NULL WHERE id = ?",
        (emi_kind, row["id"]),
    )
    return True
