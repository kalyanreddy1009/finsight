import type { Account, UserAccountSubtype } from "../../api/types";
import { formatMinor, formatWholeRupees } from "../../lib/money";

export const SUBTYPE_LABELS: Record<UserAccountSubtype, string> = {
  BANK_SAVINGS: "Savings account",
  BANK_CURRENT: "Current account",
  CASH: "Cash",
  WALLET: "Wallet",
  CREDIT_CARD: "Credit card",
  LOAN_HOME: "Home loan",
  LOAN_VEHICLE: "Vehicle loan",
  LOAN_PERSONAL: "Personal loan",
  INVESTMENT_DEMAT: "Demat account",
  INVESTMENT_MF: "Mutual funds",
  FIXED_DEPOSIT: "Fixed deposit",
  PF_EPF_PPF: "PF, EPF or PPF",
  PHYSICAL_ASSET: "Physical asset",
};

interface SubtypeGroup {
  title: string;
  subtypes: readonly UserAccountSubtype[];
}

const SUBTYPE_GROUPS: readonly SubtypeGroup[] = [
  { title: "Bank & cash", subtypes: ["BANK_SAVINGS", "BANK_CURRENT", "CASH", "WALLET"] },
  { title: "Cards", subtypes: ["CREDIT_CARD"] },
  { title: "Loans", subtypes: ["LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"] },
  {
    title: "Investments & other",
    subtypes: ["INVESTMENT_DEMAT", "INVESTMENT_MF", "FIXED_DEPOSIT", "PF_EPF_PPF", "PHYSICAL_ASSET"],
  },
];

// Subtypes in display order (the add-account select uses this order).
export const ACCOUNT_SUBTYPES: readonly UserAccountSubtype[] = SUBTYPE_GROUPS.flatMap((group) => group.subtypes);

const LIABILITY_SUBTYPES: readonly UserAccountSubtype[] = ["CREDIT_CARD", "LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"];
const LOAN_SUBTYPES: readonly UserAccountSubtype[] = ["LOAN_HOME", "LOAN_VEHICLE", "LOAN_PERSONAL"];
const ASSET_SUBTYPES: readonly UserAccountSubtype[] = ACCOUNT_SUBTYPES.filter((subtype) => !LIABILITY_SUBTYPES.includes(subtype));
const BANK_SUBTYPES: readonly UserAccountSubtype[] = ["BANK_SAVINGS", "BANK_CURRENT"];

export function isUserAccountSubtype(value: string): value is UserAccountSubtype {
  return (ACCOUNT_SUBTYPES as readonly string[]).includes(value);
}

export function isLiabilitySubtype(subtype: UserAccountSubtype): boolean {
  return LIABILITY_SUBTYPES.includes(subtype);
}

export function isCardSubtype(subtype: UserAccountSubtype): boolean {
  return subtype === "CREDIT_CARD";
}

export function isBankSubtype(subtype: UserAccountSubtype): boolean {
  return BANK_SUBTYPES.includes(subtype);
}

// The types an account may be changed to. Assets switch among asset types, loans among loan types,
// and a credit card has none: its type cannot change.
export function editableSubtypeOptions(subtype: UserAccountSubtype): readonly UserAccountSubtype[] {
  if (isCardSubtype(subtype)) {
    return [];
  }
  return LOAN_SUBTYPES.includes(subtype) ? LOAN_SUBTYPES : ASSET_SUBTYPES;
}

// Liabilities come back with negative balances; the screen shows them as the amount owed.
export function isOwed(account: Account): boolean {
  return account.account_class === "LIABILITY";
}

export function balanceText(account: Account): string {
  if (isOwed(account)) {
    return `${formatMinor(Math.abs(account.current_balance_minor))} owed`;
  }
  return formatMinor(account.current_balance_minor);
}

export function institutionOrType(account: Account): string {
  const typeLabel = SUBTYPE_LABELS[account.account_subtype];
  return account.institution ? `${account.institution} · ${typeLabel}` : typeLabel;
}

export interface AccountGroup {
  title: string;
  accounts: Account[];
}

export function groupAccounts(accounts: readonly Account[]): AccountGroup[] {
  return SUBTYPE_GROUPS.map((group) => ({
    title: group.title,
    accounts: accounts.filter((account) => account.is_active && group.subtypes.includes(account.account_subtype)),
  })).filter((group) => group.accounts.length > 0);
}

// Accounts a new entry may post to: a closed account takes no postings.
export function activeAccounts(accounts: readonly Account[]): Account[] {
  return accounts.filter((account) => account.is_active);
}

export function assetAccounts(accounts: readonly Account[]): Account[] {
  return accounts.filter((account) => account.account_class === "ASSET");
}

export interface Utilisation {
  // Owed as a share of the limit, rounded; it can pass 100.
  percent: number;
  barPercent: number;
  text: string;
  // The bar colour: accent, then warning from 30%, then negative from 75%.
  tone: "accent" | "warning" | "negative";
}

const UTILISATION_WARN_PERCENT = 30;
const UTILISATION_HIGH_PERCENT = 75;

// Card utilisation: owed as a share of the credit limit. The text carries the number; the bar is decoration.
export function utilisationFor(account: Account): Utilisation | null {
  const limit = account.credit_limit_minor;
  if (!isCardSubtype(account.account_subtype) || limit === null || limit <= 0) {
    return null;
  }
  const owed = Math.abs(account.current_balance_minor);
  const percent = Math.round((owed * 100) / limit);
  const tone = percent >= UTILISATION_HIGH_PERCENT ? "negative" : percent >= UTILISATION_WARN_PERCENT ? "warning" : "accent";
  return {
    percent,
    barPercent: Math.min(Math.max(percent, 0), 100),
    text: `${percent}% of ${formatWholeRupees(limit)} limit`,
    tone,
  };
}

export interface GroupTotal {
  minor: number;
  // True when every account in the group is a liability, so the total reads as an amount owed.
  owed: boolean;
}

// The group total shown beside its title: balances for assets, amounts owed for liabilities.
export function groupTotal(accounts: readonly Account[]): GroupTotal {
  const minor = accounts.reduce((sum, account) => sum + (isOwed(account) ? Math.abs(account.current_balance_minor) : account.current_balance_minor), 0);
  return { minor, owed: accounts.length > 0 && accounts.every(isOwed) };
}

// First letter of the institution, or of the account name when there is none: the institution chip.
export function institutionInitial(account: Account): string {
  const source = (account.institution ?? "").trim() || account.name.trim();
  return source.charAt(0).toUpperCase() || "?";
}

// Closed accounts, by name. They get their own section, apart from the groups.
export function closedAccounts(accounts: readonly Account[]): Account[] {
  return accounts.filter((account) => !account.is_active).sort((left, right) => left.name.localeCompare(right.name));
}
