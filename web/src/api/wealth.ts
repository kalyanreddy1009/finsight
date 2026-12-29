import { ApiError, request } from "./client";

// Investment endpoints (backend/app/api/v1/wealth.py). Money is integer paise (*_minor); units and price per unit are
// integer micro-units (*_micro, x 1,000,000).

export type AssetClass = "EQUITY_MF" | "DEBT_MF" | "HYBRID_MF" | "STOCK" | "ETF" | "GOLD_SGB" | "FD" | "EPF_PPF";
export type FlowKind = "BUY" | "SELL" | "DIVIDEND_PAYOUT" | "DIVIDEND_REINVEST";
export type ReturnReason = "NO_HISTORY" | "HISTORY_INCOMPLETE" | "TOO_RECENT" | "NOT_COMPUTABLE";

export interface Holding {
  id: string;
  account_id: string;
  instrument_name: string;
  isin: string | null;
  folio_number: string | null;
  asset_class: AssetClass;
  units_micro: number;
  nav_micro: number | null;
  cost_basis_minor: number;
  value_minor: number;
  // Fully sold or matured: units and value are zero.
  is_closed: boolean;
  // For a closed holding this is the profit made, or null while its history is incomplete.
  gain_minor: number | null;
  // Null when there is no cost to compare with.
  gain_bps: number | null;
  xirr_bps: number | null;
  xirr_reason: ReturnReason | null;
  valuation_date: string;
  valuation_source: "MANUAL" | "CAS_PDF";
  version: number;
}

export interface AllocationPart {
  asset_class: AssetClass;
  value_minor: number;
  share_bps: number;
}

// Open accounts that have holdings.
export interface AccountTotal {
  account_id: string;
  name: string;
  holdings_value_minor: number;
  ledger_balance_minor: number;
}

export interface Portfolio {
  total_value_minor: number;
  // Cost and gain cover only what is held now.
  total_cost_minor: number;
  // Null when no cost is added to anything held.
  gain_minor: number | null;
  gain_bps: number | null;
  // The value of the holdings that have a cost, which is what the gain covers.
  gain_covered_value_minor: number;
  xirr_bps: number | null;
  xirr_reason: ReturnReason | null;
  xirr_covered_value_minor: number;
  as_of: string | null;
  allocation: AllocationPart[];
  accounts: AccountTotal[];
  holdings: Holding[];
}

// POST /wealth/holdings body. Unit holdings send units and price; deposits and provident funds send a value.
export interface HoldingBody {
  account_id: string;
  instrument_name: string;
  asset_class: AssetClass;
  cost_basis_minor: number;
  valuation_date: string;
  isin?: string;
  folio_number?: string;
  units_micro?: number;
  nav_micro?: number;
  current_value_minor?: number;
}

// PATCH body: only what changes. Only folio_number may be null.
export interface HoldingPatch extends Partial<Omit<HoldingBody, "account_id" | "folio_number">> {
  folio_number?: string | null;
}

export interface Cashflow {
  id: string;
  holding_id: string;
  flow_date: string;
  kind: FlowKind;
  amount_minor: number;
  units_micro: number;
  source: "MANUAL" | "CAS_PDF";
  created_at: string;
}

export interface CashflowBody {
  flow_date: string;
  kind: FlowKind;
  amount_minor: number;
  units_micro: number;
}

export interface MatchResult {
  account_id: string;
  holdings_value_minor: number;
  ledger_balance_minor: number;
  posted_minor: number;
  journal_entry_id: string | null;
}

const UNSAFE_MESSAGE = "Some figures are too large to show exactly.";
const holdingPath = (id: string) => `/wealth/holdings/${encodeURIComponent(id)}`;

// A whole number past 2^53 has already been rounded while parsing, so it is refused rather than shown.
export function assertExact(value: unknown): void {
  if (typeof value === "number") {
    if (!Number.isSafeInteger(value)) {
      throw new ApiError(200, "UNSAFE_NUMBER", UNSAFE_MESSAGE);
    }
  } else if (typeof value === "object" && value !== null) {
    Object.values(value).forEach(assertExact);
  }
}

function versionFrom(value: unknown): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value)) {
    throw new ApiError(200, "INVALID_RESPONSE", "Something went wrong. Try again.");
  }
  return value;
}

export async function getPortfolio(): Promise<Portfolio> {
  const { data } = await request<Portfolio>("GET", "/wealth/portfolio");
  assertExact(data);
  return data;
}

export async function createHolding(body: HoldingBody, idempotencyKey: string): Promise<Holding> {
  const { data } = await request<Holding>("POST", "/wealth/holdings", { body, idempotencyKey });
  return data;
}

export async function updateHolding(id: string, version: number, patch: HoldingPatch): Promise<Holding> {
  const { data } = await request<Holding>("PATCH", holdingPath(id), { body: patch, headers: { "If-Match": String(version) } });
  return data;
}

export async function deleteHolding(id: string, version: number): Promise<void> {
  await request<unknown>("DELETE", holdingPath(id), { headers: { "If-Match": String(version) } });
}

export async function listCashflows(holdingId: string): Promise<{ flows: Cashflow[]; holdingVersion: number }> {
  const { data, meta } = await request<Cashflow[]>("GET", `${holdingPath(holdingId)}/cashflows`);
  assertExact(data);
  return { flows: data, holdingVersion: versionFrom(meta?.holding_version) };
}

export async function addCashflow(
  holdingId: string,
  body: CashflowBody,
  idempotencyKey: string,
): Promise<{ flow: Cashflow; holdingVersion: number }> {
  const { data, meta } = await request<Cashflow>("POST", `${holdingPath(holdingId)}/cashflows`, { body, idempotencyKey });
  return { flow: data, holdingVersion: versionFrom(meta?.holding_version) };
}

// Returns the holding's new version.
export async function deleteCashflow(holdingId: string, flowId: string, version: number): Promise<number> {
  const { data } = await request<{ holding_version: number }>(
    "DELETE",
    `${holdingPath(holdingId)}/cashflows/${encodeURIComponent(flowId)}`,
    { headers: { "If-Match": String(version) } },
  );
  return versionFrom(data.holding_version);
}

export async function matchBalance(accountId: string, expectedValueMinor: number, idempotencyKey: string): Promise<MatchResult> {
  const { data } = await request<MatchResult>("POST", `/wealth/accounts/${encodeURIComponent(accountId)}/match-balance`, {
    body: { expected_value_minor: expectedValueMinor },
    idempotencyKey,
  });
  return data;
}
