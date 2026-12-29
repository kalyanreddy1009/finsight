import { request } from "./client";
import { assertExact, type AssetClass } from "./wealth";

// Import from a consolidated account statement (backend/app/api/v1/wealth.py, /wealth/cas). The file and its password
// are sent with each call and are not kept by the server.

export type CasStatus = "NEW" | "UPDATE" | "NO_CHANGE" | "OLDER_THAN_SAVED";

export interface CasScheme {
  instrument_name: string;
  isin: string;
  folio_last4: string;
  asset_class: AssetClass;
  units_micro: number;
  nav_micro: number;
  cost_basis_minor: number;
  value_minor: number;
  valuation_date: string;
  new_cashflows: number;
  known_cashflows: number;
  status: CasStatus;
  // The statement starts after the first purchase, so the history is incomplete.
  history_starts_after_purchase: boolean;
}

export interface CasPreview {
  file_hash: string;
  period_start: string;
  period_end: string;
  schemes: CasScheme[];
  skipped: { instrument_name: string; reason: string }[];
}

export interface CasImportResult {
  holdings_added: number;
  holdings_updated: number;
  holdings_unchanged: number;
  cashflows_added: number;
}

export interface CasChoice {
  accountId: string;
  file: File;
  // Blank when the file has none; it is then left out.
  password: string;
}

function casForm({ accountId, file, password }: CasChoice): FormData {
  const form = new FormData();
  form.append("file", file, file.name);
  form.append("account_id", accountId);
  if (password !== "") {
    form.append("password", password);
  }
  return form;
}

export async function previewCas(accountId: string, file: File, password: string): Promise<CasPreview> {
  const { data } = await request<CasPreview>("POST", "/wealth/cas/preview", {
    body: casForm({ accountId, file, password }),
  });
  assertExact(data);
  return data;
}

export async function importCas(choice: CasChoice, fileHash: string, idempotencyKey: string): Promise<CasImportResult> {
  const form = casForm(choice);
  form.append("file_hash", fileHash);
  const { data } = await request<CasImportResult>("POST", "/wealth/cas/import", { body: form, idempotencyKey });
  return data;
}
