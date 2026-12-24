import type { RecurringBody, RecurringFrequency, RecurringPatch, RecurringRule, RecurringSuggestion } from "../../api/recurring";
import type { Category } from "../../api/types";
import { parseRupeesToMinor } from "../../lib/money";
import { isIsoDate, minorToRupeesText } from "../accounts/format";

export interface BillFormValues {
  merchant: string;
  amount: string;
  categoryId: string;
  frequency: RecurringFrequency;
  nextDate: string;
  mandatory: boolean;
}

export type BillFormField = "merchant" | "amount" | "category" | "nextDate";
export type BillFormErrors = Partial<Record<BillFormField, string>>;

export interface BillFormResult {
  errors: BillFormErrors;
  body: RecurringBody | null;
}

export function emptyBillForm(categoryId: string, today: string): BillFormValues {
  return { merchant: "", amount: "", categoryId, frequency: "MONTHLY", nextDate: today, mandatory: true };
}

// Prefills a new bill from a suggested charge. Mandatory starts off, so safe-to-spend changes only when the owner turns
// it on. The category is kept only if it is one of the expense categories; otherwise validation asks for one.
export function billFormForSuggestion(suggestion: RecurringSuggestion, expenses: readonly Category[]): BillFormValues {
  const known = expenses.some((category) => category.id === suggestion.category_id);
  return {
    merchant: suggestion.merchant_name,
    amount: minorToRupeesText(suggestion.expected_amount_minor),
    categoryId: known ? suggestion.category_id : "",
    frequency: suggestion.frequency,
    nextDate: suggestion.next_expected_date,
    mandatory: false,
  };
}

// The starting values of the bill dialog: a saved bill, a suggestion, or an empty new bill.
export function initialBillForm(
  rule: RecurringRule | null,
  suggestion: RecurringSuggestion | undefined,
  expenses: readonly Category[],
  today: string,
): BillFormValues {
  if (rule !== null) {
    return billFormFor(rule);
  }
  return suggestion === undefined ? emptyBillForm("", today) : billFormForSuggestion(suggestion, expenses);
}

// Prefills the form from a saved bill. Amounts are shown in rupees.
export function billFormFor(rule: RecurringRule): BillFormValues {
  return {
    merchant: rule.merchant_name,
    amount: minorToRupeesText(rule.expected_amount_minor),
    categoryId: rule.category_id,
    frequency: rule.frequency,
    nextDate: rule.next_expected_date,
    mandatory: rule.is_mandatory,
  };
}

// PATCH body for an edit: only the fields that differ from the saved bill, so an unchanged date is not re-sent.
// The merchant and account are not editable through the API. An empty object means nothing changed.
export function billPatchBody(rule: RecurringRule, body: RecurringBody): RecurringPatch {
  const patch: RecurringPatch = {};
  if (body.expected_amount_minor !== rule.expected_amount_minor) {
    patch.expected_amount_minor = body.expected_amount_minor;
  }
  if (body.frequency !== rule.frequency) {
    patch.frequency = body.frequency;
  }
  if (body.next_expected_date !== rule.next_expected_date) {
    patch.next_expected_date = body.next_expected_date;
  }
  if (body.is_mandatory !== rule.is_mandatory) {
    patch.is_mandatory = body.is_mandatory;
  }
  if (body.category_id !== rule.category_id) {
    patch.category_id = body.category_id;
  }
  return patch;
}

export function validateBillForm(values: BillFormValues): BillFormResult {
  const merchant = values.merchant.trim();
  const amount = parseRupeesToMinor(values.amount.trim());
  const errors: BillFormErrors = {};
  if (merchant === "") {
    errors.merchant = "Enter the merchant or payee name.";
  }
  if (amount === null || amount <= 0) {
    errors.amount = "Enter an amount above ₹0.00, such as 499 or 499.50.";
  }
  if (values.categoryId === "") {
    errors.category = "Choose a spending category.";
  }
  if (!isIsoDate(values.nextDate)) {
    errors.nextDate = "Choose the date of the next payment.";
  }
  if (Object.keys(errors).length > 0 || amount === null) {
    return { errors, body: null };
  }
  return {
    errors,
    body: {
      merchant_name: merchant,
      category_id: values.categoryId,
      expected_amount_minor: amount,
      frequency: values.frequency,
      next_expected_date: values.nextDate,
      is_mandatory: values.mandatory,
    },
  };
}

// Active bills first, then paused ones. Each group is ordered by its next due date.
export function groupBills(rules: readonly RecurringRule[]): { active: RecurringRule[]; paused: RecurringRule[] } {
  const sorted = [...rules].sort(
    (a, b) => a.next_expected_date.localeCompare(b.next_expected_date) || a.merchant_name.localeCompare(b.merchant_name),
  );
  return {
    active: sorted.filter((rule) => rule.is_active),
    paused: sorted.filter((rule) => !rule.is_active),
  };
}
