import type { NewTransactionBody, SplitShareBody } from "../../api/transactions";
import { formatMinor, parseRupeesToMinor } from "../../lib/money";

export type EntryKind = "expense" | "income" | "transfer";

export interface SplitRowDraft {
  id: string;
  name: string;
  owed: string;
  // Set on people already saved on the expense (the split id). Absent on rows added in this form.
  splitId?: string;
  vpa?: string;
  // The name as saved. A UPI ID belongs to this name only (see keepsUpiId).
  savedName?: string;
  settledMinor?: number;
}

export type SplitField = "name" | "owed";

// A split problem. rowId and field point at the input to fix; total and count problems have no row.
export interface SplitProblem {
  message: string;
  rowId?: string;
  field?: SplitField;
}

export const MAX_SPLIT_PEOPLE = 20;

export interface EntryDraft {
  kind: EntryKind;
  amount: string;
  date: string;
  accountId: string;
  toAccountId: string;
  categoryId: string;
  description: string;
  splits: SplitRowDraft[];
  provisional: boolean;
}

export type EntryField = "amount" | "date" | "accountId" | "toAccountId" | "categoryId" | "splits";
export type EntryErrors = Partial<Record<EntryField, string>>;

export interface ValidationResult {
  errors: EntryErrors;
  body: NewTransactionBody | null;
}

export const KIND_LABELS: Record<EntryKind, string> = {
  expense: "Expense",
  income: "Income",
  transfer: "Transfer",
};

export const AMOUNT_ERROR = "Enter the amount in rupees, for example 450 or 1,250.50.";
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

export function toIsoDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

export function emptyDraft(today: string): EntryDraft {
  return {
    kind: "expense",
    amount: "",
    date: today,
    accountId: "",
    toAccountId: "",
    categoryId: "",
    description: "",
    splits: [],
    provisional: false,
  };
}

export function newSplitRow(): SplitRowDraft {
  return { id: crypto.randomUUID(), name: "", owed: "" };
}

// Rupee text to positive paise, or null when the text is not a positive amount.
export function parsePositive(text: string): number | null {
  const minor = parseRupeesToMinor(text);
  return minor === null || minor <= 0 ? null : minor;
}

// A split row counts once it has a name or an amount, or once it is saved. Blank rows that were never saved are ignored.
export function activeSplits(rows: SplitRowDraft[]): SplitRowDraft[] {
  return rows.filter((row) => row.splitId !== undefined || row.name.trim() !== "" || row.owed.trim() !== "");
}

export function owedTotalMinor(rows: SplitRowDraft[]): number {
  return activeSplits(rows).reduce((sum, row) => sum + (parsePositive(row.owed) ?? 0), 0);
}

export function yourShareMinor(totalMinor: number, rows: SplitRowDraft[]): number {
  return totalMinor - owedTotalMinor(rows);
}

// The first problem with the people in a split, or null, and where it is. Also used on create.
export function findSplitProblem(rows: SplitRowDraft[], totalMinor: number): SplitProblem | null {
  const inUse = activeSplits(rows);
  if (inUse.length > MAX_SPLIT_PEOPLE) {
    return { message: `You can split with up to ${MAX_SPLIT_PEOPLE} people.` };
  }
  const blankName = inUse.find((row) => row.name.trim() === "");
  if (blankName !== undefined) {
    return { message: "Enter a name for each person you split with.", rowId: blankName.id, field: "name" };
  }
  const badAmount = inUse.find((row) => parsePositive(row.owed) === null);
  if (badAmount !== undefined) {
    return { message: "Enter what each person owes, in rupees.", rowId: badAmount.id, field: "owed" };
  }
  const underPaid = inUse.find((row) => row.settledMinor !== undefined && (parsePositive(row.owed) ?? 0) < row.settledMinor);
  if (underPaid !== undefined) {
    const settled = formatMinor(underPaid.settledMinor ?? 0);
    return {
      message: `${underPaid.name.trim()} has already paid back ${settled}. Enter that amount or more.`,
      rowId: underPaid.id,
      field: "owed",
    };
  }
  const over = owedTotalMinor(inUse) - totalMinor;
  return over > 0
    ? { message: `Friends' shares add up to more than the total. Reduce them by ${formatMinor(over)}.` }
    : null;
}

export function splitProblem(rows: SplitRowDraft[], totalMinor: number): string | null {
  return findSplitProblem(rows, totalMinor)?.message ?? null;
}

function checkTransferAccounts(draft: EntryDraft, errors: EntryErrors): void {
  if (draft.accountId === "") {
    errors.accountId = "Choose the account the money leaves.";
  }
  if (draft.toAccountId === "") {
    errors.toAccountId = "Choose the account the money goes to.";
  } else if (draft.toAccountId === draft.accountId) {
    errors.toAccountId = "Choose two different accounts.";
  }
}

function descriptionPart(text: string): { description?: string } {
  const trimmed = text.trim();
  return trimmed === "" ? {} : { description: trimmed };
}

function splitBodies(rows: SplitRowDraft[]): SplitShareBody[] {
  return activeSplits(rows).map((row) => ({
    counterparty_name: row.name.trim(),
    owed_amount_minor: parsePositive(row.owed) ?? 0,
  }));
}

function buildBody(draft: EntryDraft, amountMinor: number): NewTransactionBody {
  const common = {
    amount_minor: amountMinor,
    transaction_date: draft.date,
    ...descriptionPart(draft.description),
  };
  if (draft.kind === "transfer") {
    return { ...common, kind: "transfer", from_account_id: draft.accountId, to_account_id: draft.toAccountId };
  }
  if (draft.kind === "income") {
    return { ...common, kind: "income", account_id: draft.accountId, category_id: draft.categoryId };
  }
  return {
    ...common,
    kind: "expense",
    account_id: draft.accountId,
    category_id: draft.categoryId,
    splits: splitBodies(draft.splits),
    is_provisional: draft.provisional,
  };
}

export function validateDraft(draft: EntryDraft): ValidationResult {
  const errors: EntryErrors = {};
  const amountMinor = parsePositive(draft.amount);
  if (amountMinor === null) {
    errors.amount = AMOUNT_ERROR;
  }
  if (!ISO_DATE_PATTERN.test(draft.date)) {
    errors.date = "Choose a date.";
  }
  if (draft.kind === "transfer") {
    checkTransferAccounts(draft, errors);
  } else {
    if (draft.accountId === "") {
      errors.accountId = "Choose an account.";
    }
    if (draft.categoryId === "") {
      errors.categoryId = "Choose a category.";
    }
  }
  if (draft.kind === "expense" && amountMinor !== null) {
    const problem = splitProblem(draft.splits, amountMinor);
    if (problem !== null) {
      errors.splits = problem;
    }
  }
  if (amountMinor === null || Object.keys(errors).length > 0) {
    return { errors, body: null };
  }
  return { errors, body: buildBody(draft, amountMinor) };
}
