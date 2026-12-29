"""Saves what was read from a CAS into holdings and cash flows, through the holdings write path.

A holding is matched by account, ISIN and folio. An imported cash flow carries a fingerprint, so the
same or an overlapping statement never adds it twice; a flow typed in by hand with the same date, kind,
amount and units counts as already there. Folio numbers never go into a message.
"""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date

from app.database.session import transaction
from app.finance import holdings
from app.finance.holdings import CashflowDraft, HoldingDraft, Record, WealthError, round_half_up
from app.ingestion.cas.models import CasFlow, CasScheme, CasStatement

CAS_SUBTYPES = ("INVESTMENT_MF", "INVESTMENT_DEMAT")
SOURCE = "CAS_PDF"
# units_micro x nav_micro is rupees x 10^12; one paisa is 10^10 of that.
_VALUE_DIVISOR = 10**10
_NO_ISIN = "The statement gives no valid ISIN for this scheme."
# The class is not printed, so it is read from the scheme name. First match wins, else EQUITY_MF.
_CLASS_WORDS = (
    ("ETF", r"etf|exchange traded fund"),
    (
        "HYBRID_MF",
        r"hybrid|balanced|arbitrage|equity savings|multi[ -]asset|asset allocat\w*|equity (&|and) debt",
    ),
    (
        "DEBT_MF",
        r"debt|liquid|gilt|bond|overnight|money market|duration|credit risk|banking (&|and) psu|"
        r"short term|floater|floating rate|treasury|g-sec",
    ),
)
# An ETF fund of funds is an ordinary mutual fund.
_FUND_OF_FUNDS = re.compile(r"\bfund of funds?\b|\bfof\b", re.IGNORECASE)


@dataclass(frozen=True)
class _Plan:
    scheme: CasScheme
    holding: sqlite3.Row | None
    asset_class: str
    new_flows: tuple[CashflowDraft, ...]
    known: int
    status: str


def asset_class_of(name: str) -> str:
    for asset_class, words in _CLASS_WORDS:
        if asset_class == "ETF" and _FUND_OF_FUNDS.search(name):
            continue
        if re.search(rf"\b({words})\b", name, re.IGNORECASE):
            return asset_class
    return "EQUITY_MF"


def check_account(conn: sqlite3.Connection, account_id: str) -> None:
    account = holdings.require_open_account(conn, account_id)
    if account["account_subtype"] not in CAS_SUBTYPES:
        message = "A CAS can only be imported into a mutual fund or demat account."
        raise holdings.invalid(message, "CAS_ACCOUNT_NOT_SUPPORTED")


def _fingerprints(scheme: CasScheme, flows: tuple[CasFlow, ...], seen: Counter) -> list[str]:
    """Identical lines are told apart by the order in which they appear."""
    found = []
    for flow in flows:
        parts = [
            scheme.isin, scheme.folio, flow.flow_date.isoformat(), flow.kind,
            flow.amount_minor, flow.units_micro, flow.balance_micro,
        ]  # fmt: skip
        key = json.dumps(parts)
        found.append(hashlib.sha256(f"{key}#{seen[key]}".encode()).hexdigest())
        seen[key] += 1
    return found


def _find_holding(conn: sqlite3.Connection, account_id: str, scheme: CasScheme) -> sqlite3.Row | None:
    rows = conn.execute(
        "SELECT * FROM investment_holdings WHERE account_id = ? AND isin = ?", (account_id, scheme.isin)
    ).fetchall()
    for row in rows:
        if "".join(row["folio_number"].split()) == scheme.folio:
            return row
    if any(row["folio_number"] == holdings.NO_FOLIO for row in rows):
        # Adding a second holding beside it would count the same units twice.
        raise WealthError(
            409,
            "CAS_HOLDING_NEEDS_FOLIO",
            f"{scheme.name} is already saved without a folio number. Add the folio or delete it first.",
        )
    return None


def _split_flows(
    conn: sqlite3.Connection, scheme: CasScheme, holding_id: str | None
) -> tuple[tuple[CashflowDraft, ...], int]:
    """(flows still to add, number already saved)."""
    seen: Counter = Counter()
    prints = _fingerprints(scheme, scheme.flows, seen)
    saved = conn.execute(
        "SELECT flow_date, kind, amount_minor, units_micro, source, fingerprint FROM holding_cashflows "
        "WHERE holding_id = ?",
        (holding_id,),
    ).fetchall()
    imported = {row["fingerprint"] for row in saved if row["fingerprint"]}
    if imported.intersection(_fingerprints(scheme, scheme.reversed_flows, seen)):
        raise WealthError(
            409,
            "CAS_REVERSED_FLOW_SAVED",
            f"A transaction of {scheme.name} saved earlier was later reversed. Delete it and try again.",
        )
    by_hand = Counter(
        (row["flow_date"], row["kind"], row["amount_minor"], row["units_micro"])
        for row in saved
        if row["source"] == "MANUAL"
    )
    new: list[CashflowDraft] = []
    for flow, fingerprint in zip(scheme.flows, prints, strict=True):
        if fingerprint in imported:
            continue
        key = (flow.flow_date.isoformat(), flow.kind, flow.amount_minor, flow.units_micro)
        if by_hand[key]:
            by_hand[key] -= 1
            continue
        new.append(
            CashflowDraft(flow.flow_date, flow.kind, flow.amount_minor, flow.units_micro, SOURCE, fingerprint)
        )
    return tuple(new), len(scheme.flows) - len(new)


def _status(scheme: CasScheme, holding: sqlite3.Row | None, new_flows: int) -> str:
    if holding is None:
        return "NEW"
    saved_date = date.fromisoformat(holding["valuation_date"])
    if scheme.nav_date < saved_date:
        return "OLDER_THAN_SAVED"
    saved = (holding["units_micro"], holding["current_nav_micro"], holding["cost_basis_minor"], saved_date)
    stated = (scheme.closing_micro, scheme.nav_micro, scheme.cost_minor, scheme.nav_date)
    return "NO_CHANGE" if saved == stated and not new_flows else "UPDATE"


def _plan(conn: sqlite3.Connection, account_id: str, scheme: CasScheme) -> _Plan:
    holding = _find_holding(conn, account_id, scheme)
    new, known = _split_flows(conn, scheme, None if holding is None else holding["id"])
    asset_class = asset_class_of(scheme.name) if holding is None else holding["asset_class"]
    return _Plan(scheme, holding, asset_class, new, known, _status(scheme, holding, len(new)))


def _plans(
    conn: sqlite3.Connection, account_id: str, statement: CasStatement
) -> tuple[list[_Plan], list[Record]]:
    check_account(conn, account_id)
    plans, skipped = [], []
    for scheme in statement.schemes:
        if scheme.isin is None or not holdings.isin_is_valid(scheme.isin):
            skipped.append({"instrument_name": scheme.name, "reason": _NO_ISIN})
        else:
            plans.append(_plan(conn, account_id, scheme))
    return plans, skipped


def _view(plan: _Plan) -> Record:
    scheme = plan.scheme
    return {
        "instrument_name": scheme.name,
        "isin": scheme.isin,
        "folio_last4": scheme.folio.partition("/")[0][-4:],
        "asset_class": plan.asset_class,
        "units_micro": scheme.closing_micro,
        "nav_micro": scheme.nav_micro,
        "cost_basis_minor": scheme.cost_minor,
        "value_minor": round_half_up(scheme.closing_micro * scheme.nav_micro, _VALUE_DIVISOR),
        "valuation_date": scheme.nav_date.isoformat(),
        "new_cashflows": len(plan.new_flows),
        "known_cashflows": plan.known,
        "status": plan.status,
        "history_starts_after_purchase": scheme.opening_micro != 0,
    }


def preview(conn: sqlite3.Connection, account_id: str, statement: CasStatement) -> Record:
    """What an import would do. Writes nothing."""
    with transaction(conn):  # all reads see the same data
        plans, skipped = _plans(conn, account_id, statement)
    return {
        "period_start": statement.period_start.isoformat(),
        "period_end": statement.period_end.isoformat(),
        "schemes": [_view(plan) for plan in plans],
        "skipped": skipped,
    }


def _create(conn: sqlite3.Connection, account_id: str, plan: _Plan, today: date) -> str:
    scheme = plan.scheme
    draft = HoldingDraft(
        account_id=account_id,
        instrument_name=scheme.name,
        asset_class=plan.asset_class,
        cost_basis_minor=scheme.cost_minor,
        valuation_date=scheme.nav_date,
        isin=scheme.isin,
        folio_number=scheme.folio,
        units_micro=scheme.closing_micro,
        nav_micro=scheme.nav_micro,
        valuation_source=SOURCE,
    )
    return holdings.create_holding(conn, draft, today)


def _update(conn: sqlite3.Connection, plan: _Plan, today: date) -> None:
    scheme = plan.scheme
    changes = {
        "units_micro": scheme.closing_micro,
        "nav_micro": scheme.nav_micro,
        "cost_basis_minor": scheme.cost_minor,
        "valuation_date": scheme.nav_date,
        "valuation_source": SOURCE,
    }
    holdings.update_holding(conn, plan.holding["id"], plan.holding["version"], changes, today)


def apply(conn: sqlite3.Connection, account_id: str, statement: CasStatement, today: date) -> Record:
    """Write everything or, on any refusal, nothing."""
    counts = Counter()
    with transaction(conn):
        plans, _ = _plans(conn, account_id, statement)
        for plan in plans:
            if plan.status == "NEW":
                holding_id = _create(conn, account_id, plan, today)
                counts["holdings_added"] += 1
            else:
                holding_id = plan.holding["id"]
                if plan.status == "UPDATE":
                    _update(conn, plan, today)
                counts["holdings_updated" if plan.status == "UPDATE" else "holdings_unchanged"] += 1
            for flow in plan.new_flows:
                holdings.add_cashflow(conn, holding_id, flow, today)
            counts["cashflows_added"] += len(plan.new_flows)
    names = ("holdings_added", "holdings_updated", "holdings_unchanged", "cashflows_added")
    return {name: counts[name] for name in names}
