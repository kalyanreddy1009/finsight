import type { AssetClass, FlowKind, ReturnReason } from "../../api/wealth";
import type { Account, UserAccountSubtype } from "../../api/types";
import type { SelectOption } from "../../components/SelectField";

export const CLASS_LABELS: Record<AssetClass, string> = {
  EQUITY_MF: "Equity fund",
  DEBT_MF: "Debt fund",
  HYBRID_MF: "Hybrid fund",
  STOCK: "Share",
  ETF: "ETF",
  GOLD_SGB: "Gold bond",
  FD: "Fixed deposit",
  EPF_PPF: "EPF or PPF",
};

export const KIND_LABELS: Record<FlowKind, string> = {
  BUY: "Bought",
  SELL: "Sold",
  DIVIDEND_PAYOUT: "Payout received",
  DIVIDEND_REINVEST: "Dividend reinvested",
};

const REASON_TEXT: Record<ReturnReason, string> = {
  NO_HISTORY: "Add your purchases to see the yearly return.",
  HISTORY_INCOMPLETE: "Your entries do not match this holding's units or value date.",
  TOO_RECENT: "Shown after 90 days of history.",
  NOT_COMPUTABLE: "Cannot be worked out from these entries.",
};

// Deposits and provident funds have no units: their history is checked against the money put in.
const UNITLESS_HISTORY_TEXT = "Your entries do not match this holding's cost or value date.";

export function reasonText(reason: ReturnReason | null, unitless: boolean): string {
  if (reason === "HISTORY_INCOMPLETE" && unitless) {
    return UNITLESS_HISTORY_TEXT;
  }
  return REASON_TEXT[reason ?? "NOT_COMPUTABLE"];
}

const toOptions = (labels: Record<string, string>): SelectOption[] =>
  Object.entries(labels).map(([value, label]) => ({ value, label }));

export const CLASS_OPTIONS = toOptions(CLASS_LABELS);
export const KIND_OPTIONS = toOptions(KIND_LABELS);

// Deposits and provident funds have a value, not units and a price.
export function isUnitless(assetClass: AssetClass): boolean {
  return assetClass === "FD" || assetClass === "EPF_PPF";
}

const INVESTMENT_SUBTYPES: readonly UserAccountSubtype[] = ["INVESTMENT_DEMAT", "INVESTMENT_MF", "FIXED_DEPOSIT", "PF_EPF_PPF"];

export function openInvestmentAccounts(accounts: readonly Account[]): Account[] {
  return accounts.filter(
    (account) => account.is_active && account.account_class === "ASSET" && INVESTMENT_SUBTYPES.includes(account.account_subtype),
  );
}

// A CAS lists mutual fund holdings, so it goes into a mutual fund or demat account.
export function casAccounts(accounts: readonly Account[]): Account[] {
  return openInvestmentAccounts(accounts).filter(
    (account) => account.account_subtype === "INVESTMENT_MF" || account.account_subtype === "INVESTMENT_DEMAT",
  );
}

const BPS_PER_PERCENT = 100;

// Basis points to text with integer maths: 1234 -> "12.34%", -50 -> "−0.5%". With sign, gains get a plus.
export function bpsText(bps: number, options: { sign?: boolean } = {}): string {
  const magnitude = Math.abs(bps);
  const rest = String(magnitude % BPS_PER_PERCENT).padStart(2, "0").replace(/0+$/, "");
  const number = `${Math.trunc(magnitude / BPS_PER_PERCENT)}${rest === "" ? "" : `.${rest}`}%`;
  if (bps < 0) {
    return `−${number}`;
  }
  return bps > 0 && options.sign === true ? `+${number}` : number;
}
