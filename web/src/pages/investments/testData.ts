import type { Holding, Portfolio } from "../../api/wealth";
import type { Account } from "../../api/types";

// Shared fixtures for the investments tests.
export function fund(overrides: Partial<Holding> = {}): Holding {
  return {
    id: "h1",
    account_id: "a1",
    instrument_name: "Nifty Index Fund",
    isin: null,
    folio_number: null,
    asset_class: "EQUITY_MF",
    units_micro: 10_000_000,
    nav_micro: 120_000_000,
    cost_basis_minor: 100_000,
    value_minor: 120_000,
    gain_minor: 20_000,
    gain_bps: 2000,
    xirr_bps: 1234,
    xirr_reason: null,
    valuation_date: "2026-12-01",
    valuation_source: "MANUAL",
    is_closed: false,
    version: 1,
    ...overrides,
  };
}

export function portfolio(overrides: Partial<Portfolio> = {}): Portfolio {
  return {
    total_value_minor: 120_000,
    total_cost_minor: 100_000,
    gain_minor: 20_000,
    gain_bps: 2000,
    gain_covered_value_minor: 120_000,
    xirr_bps: 1234,
    xirr_reason: null,
    xirr_covered_value_minor: 120_000,
    as_of: "2026-12-01",
    allocation: [{ asset_class: "EQUITY_MF", value_minor: 120_000, share_bps: 10000 }],
    accounts: [{ account_id: "a1", name: "Zerodha", holdings_value_minor: 120_000, ledger_balance_minor: 120_000 }],
    holdings: [fund()],
    ...overrides,
  };
}

export function demat(overrides: Partial<Account> = {}): Account {
  return {
    id: "a1",
    name: "Zerodha",
    account_class: "ASSET",
    account_subtype: "INVESTMENT_DEMAT",
    institution: null,
    account_last4: null,
    currency: "INR",
    opening_balance_minor: null,
    current_balance_minor: 120_000,
    credit_limit_minor: null,
    billing_day: null,
    due_day: null,
    is_liquid: false,
    is_active: true,
    version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}
