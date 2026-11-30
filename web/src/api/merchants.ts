import { request } from "./client";

// Merchant endpoints (/api/v1/merchants). Money is integer paise (*_minor). Dates are YYYY-MM-DD.

export interface Merchant {
  id: string;
  name: string;
  alias_count: number;
  transaction_count: number;
}

export interface MerchantSuggestion {
  merchant_id: string;
  merchant_name: string;
  confidence_pct: number;
}

// One unrecognised statement descriptor, with the transactions that carry it.
export interface MerchantReviewItem {
  descriptor_key: string;
  sample_description: string;
  transaction_count: number;
  total_minor: number;
  last_seen: string;
  suggestion: MerchantSuggestion | null;
}

export interface AliasBody {
  descriptor_key: string;
  merchant_name: string;
}

export interface AliasResult {
  merchant_id: string;
  merchant_name: string;
  updated_transactions: number;
}

export async function listMerchants(): Promise<Merchant[]> {
  const { data } = await request<Merchant[]>("GET", "/merchants");
  return data;
}

export async function listMerchantReview(limit: number): Promise<MerchantReviewItem[]> {
  const { data } = await request<MerchantReviewItem[]>("GET", `/merchants/review?limit=${limit}`);
  return data;
}

// Links a statement descriptor to a merchant name and updates the matching transactions.
export async function linkMerchantAlias(body: AliasBody): Promise<AliasResult> {
  const { data } = await request<AliasResult>("POST", "/merchants/aliases", { body });
  return data;
}
