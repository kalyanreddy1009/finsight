import type { ReviewStatus, TaxSection, Transaction } from "../../api/types";
import { formatMinor } from "../../lib/money";

export const TAX_SECTIONS: readonly TaxSection[] = ["NONE", "80C", "80D", "80CCD", "HRA", "24B", "LTCG", "STCG"];

export function parseTaxSection(value: string): TaxSection | null {
  return TAX_SECTIONS.find((section) => section === value) ?? null;
}

export function taxSectionLabel(section: TaxSection): string {
  return section === "NONE" ? "None" : section;
}

// `direction` is from the account's statement point of view: DEBIT = money out of the account
// (expenses, transfers out), CREDIT = money into it (income, refunds, repayments).
export function isMoneyIn(transaction: Transaction): boolean {
  return transaction.direction === "CREDIT";
}

export function signedAmountText(transaction: Transaction): string {
  return isMoneyIn(transaction)
    ? formatMinor(transaction.amount_minor, { sign: true })
    : formatMinor(-transaction.amount_minor);
}

export function displayTitle(transaction: Transaction): string {
  return transaction.clean_description || transaction.description || "Untitled transaction";
}

const STATUS_LABELS: Record<ReviewStatus, string> = {
  PROVISIONAL: "Provisional",
  PENDING_REVIEW: "Needs review",
  AUTO_APPROVED: "Approved",
  USER_APPROVED: "Approved",
  SUPERSEDED: "Reversed",
};

export function statusLabel(status: ReviewStatus): string {
  return STATUS_LABELS[status];
}

const TYPE_LABELS: Readonly<Record<string, string>> = {
  EXPENSE: "Expense",
  INCOME: "Income",
  TRANSFER: "Transfer",
  CARD_SETTLEMENT: "Card payment",
  REFUND: "Refund",
};

// The ledger's transaction type in words. Unknown types read as sentence case ("SOME_TYPE" -> "Some type").
export function transactionTypeLabel(type: string): string {
  const known = TYPE_LABELS[type];
  if (known !== undefined) {
    return known;
  }
  const words = type.toLowerCase().replace(/_/g, " ").trim();
  return words === "" ? "Other" : words.charAt(0).toUpperCase() + words.slice(1);
}

// Expenses and income post against their category's ledger account, which the Category field already
// shows. Only account-to-account entries (transfers, card payments) have another account worth naming.
export function otherAccountName(transaction: Transaction): string | null {
  const type = transaction.transaction_type;
  return type === "EXPENSE" || type === "INCOME" ? null : transaction.counterparty_account_name;
}

// Transfers and card payments with no category name both accounts, so the row shows the route instead of "No category".
const ROUTED_TYPES: ReadonlySet<string> = new Set(["TRANSFER", "CARD_SETTLEMENT"]);

// The ledger also stores these as transfers, but their other side is an internal account that must not be shown.
const INTERNAL_ENTRY_LABELS: ReadonlyMap<string, string> = new Map([
  ["OPENING_BALANCE", "Opening balance"],
  ["REIMBURSEMENT_SETTLEMENT", "Repayment"],
]);

// What a row without a category is called: "Opening balance", "Repayment" or "No category".
export function uncategorisedLabel(transaction: Transaction): string {
  return INTERNAL_ENTRY_LABELS.get(transaction.entry_type) ?? "No category";
}

// "Salary account to Everyday card": money out goes from this account, money in comes to it.
export function transferRoute(transaction: Transaction): string | null {
  if (
    !ROUTED_TYPES.has(transaction.transaction_type) ||
    INTERNAL_ENTRY_LABELS.has(transaction.entry_type) ||
    transaction.category_name !== null
  ) {
    return null;
  }
  const [from, to] = isMoneyIn(transaction)
    ? [transaction.counterparty_account_name, transaction.account_name]
    : [transaction.account_name, transaction.counterparty_account_name];
  return `${from} to ${to}`;
}

// Text badges shown on a row. Status never relies on color alone.
export function badgesFor(transaction: Transaction): string[] {
  switch (transaction.review_status) {
    case "SUPERSEDED":
      return ["Reversed"];
    case "PROVISIONAL":
      return ["Provisional"];
    case "PENDING_REVIEW":
      return ["Needs review"];
    default:
      return [];
  }
}

// A split expense is one where the user's share differs from the full amount.
export function isSplitExpense(transaction: Transaction): boolean {
  return transaction.transaction_type === "EXPENSE" && transaction.user_share_minor !== transaction.amount_minor;
}

export function yourShareText(transaction: Transaction): string | null {
  return isSplitExpense(transaction) ? `Your share ${formatMinor(transaction.user_share_minor)}` : null;
}
