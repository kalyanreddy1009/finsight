import { request } from "./client";
import type { Account, UserAccountSubtype } from "./types";

// Account endpoints (backend/app/api/v1/accounts.py). Money is integer paise.

// POST /accounts body. Optional keys are omitted, never sent as null.
export interface AccountCreateBody {
  name: string;
  account_subtype: UserAccountSubtype;
  institution?: string;
  credit_limit_minor?: number;
  billing_day?: number;
  due_day?: number;
  opening_balance_minor?: number;
  opening_date?: string;
}

// Shares the "accounts" loader cache key with listAccountsForPicker (api/transactions.ts). Keep the same shape.
export async function listAccounts(): Promise<Account[]> {
  const { data } = await request<Account[]>("GET", "/accounts");
  return data;
}

export async function createAccount(body: AccountCreateBody, idempotencyKey: string): Promise<Account> {
  const { data } = await request<Account>("POST", "/accounts", { body, idempotencyKey });
  return data;
}

// PATCH /accounts/{id} body. Only the keys that change are sent; null clears a value.
export interface AccountPatch {
  name?: string;
  institution?: string | null;
  credit_limit_minor?: number | null;
  billing_day?: number | null;
  due_day?: number | null;
  is_active?: boolean;
}

// The If-Match version makes the server refuse the change if the account changed since it was read.
export async function updateAccount(id: string, version: number, patch: AccountPatch): Promise<Account> {
  const { data } = await request<Account>("PATCH", `/accounts/${encodeURIComponent(id)}`, {
    body: patch,
    headers: { "If-Match": String(version) },
  });
  return data;
}

// The saved PDF password is reported as a flag only; the password itself is never returned.
export interface PdfPasswordStatus {
  saved: boolean;
}

export async function getPdfPasswordStatus(accountId: string): Promise<PdfPasswordStatus> {
  const { data } = await request<PdfPasswordStatus>("GET", `/accounts/${encodeURIComponent(accountId)}/pdf-password`);
  return data;
}

export async function forgetPdfPassword(accountId: string): Promise<PdfPasswordStatus> {
  const { data } = await request<PdfPasswordStatus>("DELETE", `/accounts/${encodeURIComponent(accountId)}/pdf-password`);
  return data;
}
