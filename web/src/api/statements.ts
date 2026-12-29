import { request, requestFile } from "./client";

// Statement endpoints (backend/app/api/v1/statements.py) and GET /categories.
// Money is integer paise.

export type StatementKind = "BANK_PDF" | "CARD_PDF" | "CSV" | "CAS_PDF";
export type StatementProcessingStatus = "UPLOADED" | "PARSING" | "REVIEW_REQUIRED" | "APPROVED" | "FAILED";
export type StatementRowStatus =
  | "PENDING_REVIEW"
  | "AUTO_APPROVED"
  | "USER_APPROVED"
  | "REJECTED"
  | "DUPLICATE"
  | "COMMITTED";
export type ReviewableRowStatus = "USER_APPROVED" | "REJECTED" | "PENDING_REVIEW";

// GET /statements (items) and the statement block of GET /statements/{id}/review
export interface Statement {
  id: string;
  account_id: string;
  statement_kind: StatementKind;
  original_filename: string;
  statement_start_date: string;
  statement_end_date: string;
  opening_balance_minor: number;
  closing_balance_minor: number;
  reconciliation_diff_minor: number | null;
  processing_status: StatementProcessingStatus;
  uploaded_at: string;
  approved_at: string | null;
}

// The statement block of GET /statements/{id}/review. The list endpoint does not send read_from_scan or account_name.
export interface ReviewStatement extends Statement {
  account_name: string;
  read_from_scan: boolean;
  // UNVERIFIED: the file states no closing balance, so FinSight could not check that every row is present.
  balance_source: "STATEMENT" | "USER_SUPPLIED" | "UNVERIFIED";
  balance_note: string | null;
}

// statement_rows (the fields the review screen reads)
export interface StatementRow {
  id: string;
  statement_id: string;
  row_index: number;
  page_number: number;
  tx_date: string;
  raw_description: string;
  clean_description: string;
  direction: "DEBIT" | "CREDIT";
  amount_minor: number;
  stated_balance_minor: number | null;
  suggested_category_id: string | null;
  row_status: StatementRowStatus;
  duplicate_of_transaction_id: string | null;
}

// import_errors
export interface StatementImportError {
  id: string;
  page_number: number | null;
  row_index: number | null;
  raw_row_text: string | null;
  error_code: string;
  error_message: string;
  expected_running_balance_minor: number | null;
  actual_running_balance_minor: number | null;
}

// GET /statements/{id}/review
export interface StatementReview {
  statement: ReviewStatement;
  rows: StatementRow[];
  import_errors: StatementImportError[];
}

// POST /statements/upload (IngestResult)
export interface UploadResult {
  statement_id: string;
  account_id: string;
  account_created: boolean;
  processing_status: StatementProcessingStatus;
  row_count: number;
  auto_approved_count: number;
  pending_review_count: number;
  duplicate_count: number;
  mismatch_count: number;
  reconciliation_diff_minor: number;
  pdf_password_saved: boolean;
}

// POST /statements/{id}/commit (CommitResult)
export interface CommitResult {
  statement_id: string;
  committed_count: number;
  skipped_count: number;
  already_committed: boolean;
  snapshot_written: boolean;
}

// PATCH /statements/rows/{id} body
export interface RowPatch {
  row_status?: ReviewableRowStatus;
  suggested_category_id?: string;
}

// Optional PDF password for a locked bank statement. Sent only when typed; remember only when ticked.
export interface UploadOptions {
  password?: string;
  remember?: boolean;
}

// Multipart upload through request(), so the Bearer token and 401 refresh retry apply.
// A null accountId leaves account_id out, so the server creates the account from the statement.
export async function uploadStatement(
  file: File,
  accountId: string | null,
  kind: StatementKind,
  options?: UploadOptions,
): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file, file.name);
  if (accountId !== null) {
    form.append("account_id", accountId);
  }
  form.append("statement_kind", kind);
  if (options?.password !== undefined && options.password !== "") {
    form.append("pdf_password", options.password);
  }
  if (options?.remember === true) {
    form.append("remember_pdf_password", "true");
  }
  const { data } = await request<UploadResult>("POST", "/statements/upload", { body: form });
  return data;
}

export async function listStatements(accountId?: string): Promise<Statement[]> {
  const query = accountId === undefined ? "" : `?account_id=${encodeURIComponent(accountId)}`;
  const { data } = await request<Statement[]>("GET", `/statements${query}`);
  return data;
}

export async function getStatementReview(statementId: string): Promise<StatementReview> {
  const { data } = await request<StatementReview>("GET", `/statements/${encodeURIComponent(statementId)}/review`);
  return data;
}

export async function patchStatementRow(rowId: string, patch: RowPatch): Promise<StatementRow> {
  const { data } = await request<StatementRow>("PATCH", `/statements/rows/${encodeURIComponent(rowId)}`, { body: patch });
  return data;
}

// GET /statements/{id}/document: the uploaded file, unchanged. The server names it; the fallback covers a missing name.
export async function downloadStatementOriginal(
  statement: Pick<Statement, "id" | "statement_kind">,
): Promise<{ blob: Blob; filename: string }> {
  const { blob, filename } = await requestFile(`/statements/${encodeURIComponent(statement.id)}/document`);
  return { blob, filename: filename ?? (statement.statement_kind === "CSV" ? "statement.csv" : "statement.pdf") };
}

// GET /statements/{id}/import-errors/{errorId}/picture: a PNG of the printed PDF row. Failures arrive as ApiError codes.
export async function fetchPrintedRow(statementId: string, errorId: string): Promise<Blob> {
  const path = `/statements/${encodeURIComponent(statementId)}/import-errors/${encodeURIComponent(errorId)}/picture`;
  const { blob } = await requestFile(path);
  return blob;
}

// DELETE /statements/{id}: removes an uploaded statement before it is committed.
export async function discardStatement(statementId: string): Promise<void> {
  await request<{ deleted: boolean }>("DELETE", `/statements/${encodeURIComponent(statementId)}`);
}

export async function commitStatement(statementId: string): Promise<CommitResult> {
  const path = `/statements/${encodeURIComponent(statementId)}/commit`;
  const { data } = await request<CommitResult>("POST", path, { idempotent: true });
  return data;
}
