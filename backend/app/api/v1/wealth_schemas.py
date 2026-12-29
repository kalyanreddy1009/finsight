"""Request models for /wealth. Money is paise; units and NAV are micro-units; all strict ints."""

from typing import Annotated, Literal

from pydantic import Field, StrictInt, StrictStr

from app.api.v1.schemas import Body, Id, IsoDate
from app.finance import holdings

AssetClass = Literal["EQUITY_MF", "DEBT_MF", "HYBRID_MF", "STOCK", "ETF", "GOLD_SGB", "FD", "EPF_PPF"]
FlowKind = Literal["BUY", "SELL", "DIVIDEND_PAYOUT", "DIVIDEND_REINVEST"]
InstrumentName = Annotated[StrictStr, Field(min_length=1, max_length=holdings.MAX_NAME_LENGTH)]
Folio = Annotated[StrictStr, Field(min_length=1, max_length=holdings.MAX_FOLIO_LENGTH)]
Isin = Annotated[StrictStr, Field(min_length=12, max_length=12)]
UnitsMicro = Annotated[StrictInt, Field(ge=0, le=holdings.MAX_UNITS_MICRO)]
NavMicro = Annotated[StrictInt, Field(ge=0, le=holdings.MAX_NAV_MICRO)]
Value = Annotated[StrictInt, Field(ge=0, le=holdings.MAX_AMOUNT_MINOR)]
FlowAmount = Annotated[StrictInt, Field(gt=0, le=holdings.MAX_AMOUNT_MINOR)]
# A total over many holdings can pass the single-amount limit, but must still fit 64 bits.
TotalValue = Annotated[StrictInt, Field(ge=0, le=2**63 - 1)]


class HoldingIn(Body):
    account_id: Id
    instrument_name: InstrumentName
    asset_class: AssetClass
    cost_basis_minor: Value
    valuation_date: IsoDate
    isin: Isin | None = None
    folio_number: Folio | None = None
    units_micro: UnitsMicro | None = None
    nav_micro: NavMicro | None = None
    current_value_minor: Value | None = None


class HoldingPatchIn(Body):
    """Only fields present in the body change. The router rejects nulls except folio_number."""

    instrument_name: InstrumentName | None = None
    asset_class: AssetClass | None = None
    cost_basis_minor: Value | None = None
    valuation_date: IsoDate | None = None
    isin: Isin | None = None
    folio_number: Folio | None = None
    units_micro: UnitsMicro | None = None
    nav_micro: NavMicro | None = None
    current_value_minor: Value | None = None


class CashflowIn(Body):
    flow_date: IsoDate
    kind: FlowKind
    amount_minor: FlowAmount
    units_micro: UnitsMicro = 0


class MatchBalanceIn(Body):
    expected_value_minor: TotalValue
