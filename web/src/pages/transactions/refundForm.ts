import type { RefundBody } from "../../api/transactions";
import type { Transaction } from "../../api/types";
import { formatMinor } from "../../lib/money";
import { AMOUNT_ERROR, parsePositive } from "./transactionForm";

export interface RefundDraft {
  amount: string;
  date: string;
  accountId: string;
  provisional: boolean;
}

export type RefundField = "amount" | "date" | "accountId";
export type RefundErrors = Partial<Record<RefundField, string>>;

export interface RefundValidation {
  errors: RefundErrors;
  body: RefundBody | null;
}

const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
const PAISE_PER_RUPEE = 100;
const PAISE_DIGITS = 2;

// Paise to the text typed in the amount field: 45000 becomes "450", 45050 becomes "450.50". Integer maths only.
export function minorToInput(minor: number): string {
  const paise = minor % PAISE_PER_RUPEE;
  const rupees = (minor - paise) / PAISE_PER_RUPEE;
  if (paise === 0) {
    return String(rupees);
  }
  return `${rupees}.${String(paise).padStart(PAISE_DIGITS, "0")}`;
}

// Checks a refund against the amount still refundable. ISO dates compare correctly as strings.
export function validateRefund(
  draft: RefundDraft,
  transaction: Transaction,
  refundableMinor: number,
): RefundValidation {
  const errors: RefundErrors = {};
  const amountMinor = parsePositive(draft.amount);
  if (amountMinor === null) {
    errors.amount = AMOUNT_ERROR;
  } else if (amountMinor > refundableMinor) {
    errors.amount = `Enter ${formatMinor(refundableMinor)} or less.`;
  }
  if (!ISO_DATE_PATTERN.test(draft.date)) {
    errors.date = "Choose a date.";
  } else if (draft.date < transaction.transaction_date) {
    errors.date = "Choose the purchase date or later.";
  }
  if (draft.accountId === "") {
    errors.accountId = "Choose an account.";
  }
  if (amountMinor === null || Object.keys(errors).length > 0) {
    return { errors, body: null };
  }
  return {
    errors,
    body: {
      kind: "refund",
      amount_minor: amountMinor,
      transaction_date: draft.date,
      account_id: draft.accountId,
      original_transaction_id: transaction.id,
      is_provisional: draft.provisional,
    },
  };
}
