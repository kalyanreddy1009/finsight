import { request } from "./client";

// Recurring bill endpoints (/api/v1/recurring). Money is integer paise (*_minor).

export type RecurringFrequency = "WEEKLY" | "MONTHLY" | "QUARTERLY" | "YEARLY";

export interface RecurringRule {
  id: string;
  merchant_id: string;
  merchant_name: string;
  category_id: string;
  category_name: string;
  account_id: string | null;
  expected_amount_minor: number;
  frequency: RecurringFrequency;
  next_expected_date: string;
  is_mandatory: boolean;
  is_active: boolean;
  // Price creep. Optional: an older backend omits them, and absent means no badge.
  latest_charge_minor?: number | null;
  // YYYY-MM-DD.
  latest_charge_date?: string | null;
  // Integer basis points, e.g. 1200 is +12%.
  price_change_bps?: number | null;
  is_price_creep?: boolean;
}

// POST /recurring body. account_id is omitted when not chosen.
export interface RecurringBody {
  merchant_name: string;
  category_id: string;
  account_id?: string;
  expected_amount_minor: number;
  frequency: RecurringFrequency;
  next_expected_date: string;
  is_mandatory: boolean;
}

export interface RecurringPatch {
  expected_amount_minor?: number;
  frequency?: RecurringFrequency;
  next_expected_date?: string;
  is_mandatory?: boolean;
  is_active?: boolean;
  category_id?: string;
}

export async function listRecurring(): Promise<RecurringRule[]> {
  const { data } = await request<RecurringRule[]>("GET", "/recurring");
  return data;
}

export async function createRecurring(body: RecurringBody): Promise<RecurringRule> {
  const { data } = await request<RecurringRule>("POST", "/recurring", { body });
  return data;
}

export async function updateRecurring(id: string, patch: RecurringPatch): Promise<RecurringRule> {
  const { data } = await request<RecurringRule>("PATCH", `/recurring/${id}`, { body: patch });
  return data;
}

// Moves the next expected date one period forward and returns the updated rule.
export async function advanceRecurring(id: string, dueDate: string): Promise<RecurringRule> {
  // The date the owner saw: the server leaves a bill alone that a payment has already moved on.
  const { data } = await request<RecurringRule>("POST", `/recurring/${id}/advance`, { body: { due_date: dueDate } });
  return data;
}

export async function deleteRecurring(id: string): Promise<void> {
  await request<unknown>("DELETE", `/recurring/${id}`);
}

// A repeating charge the backend found, offered as a bill. Already sorted by the backend.
export interface RecurringSuggestion {
  merchant_id: string;
  merchant_name: string;
  category_id: string;
  category_name: string;
  expected_amount_minor: number;
  frequency: RecurringFrequency;
  occurrences: number;
  // YYYY-MM-DD.
  last_charge_date: string;
  next_expected_date: string;
}

export async function listRecurringSuggestions(): Promise<RecurringSuggestion[]> {
  const { data } = await request<RecurringSuggestion[]>("GET", "/recurring/suggestions");
  return data;
}

// Hides a suggestion. Adding one goes through createRecurring instead.
export async function dismissRecurringSuggestion(merchantId: string): Promise<void> {
  await request<unknown>("POST", `/recurring/suggestions/${encodeURIComponent(merchantId)}/dismiss`);
}

// One due date of a bill. A weekly bill appears once per week, so an occurrence is keyed by rule_id and due_date.
export interface BillOccurrence {
  rule_id: string;
  merchant_name: string;
  amount_minor: number;
  frequency: RecurringFrequency;
  // YYYY-MM-DD.
  due_date: string;
  is_overdue: boolean;
  is_mandatory: boolean;
  is_price_creep: boolean;
  // Integer basis points, e.g. 1200 is +12%.
  price_change_bps: number | null;
}

// Bills due in one month, plus bills from earlier that are still overdue. Items are already sorted by the backend.
export interface BillCalendarResponse {
  // YYYY-MM.
  month: string;
  // YYYY-MM-DD, the server's local today.
  today: string;
  total_minor: number;
  items: BillOccurrence[];
  overdue_items: BillOccurrence[];
}

// month is YYYY-MM. Omitted, the server returns the current month.
export async function getBillCalendar(month?: string): Promise<BillCalendarResponse> {
  const path = month === undefined ? "/recurring/calendar" : `/recurring/calendar?month=${encodeURIComponent(month)}`;
  const { data } = await request<BillCalendarResponse>("GET", path);
  return data;
}
