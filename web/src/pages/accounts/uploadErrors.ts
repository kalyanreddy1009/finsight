import { ApiError } from "../../api/client";
import type { ApiMeta } from "../../api/types";
import { messageFor } from "./format";

export interface UploadFailure {
  message: string;
  statementId: string | null;
}

const DUPLICATE_MESSAGE = "This file was already uploaded.";

const KNOWN_MESSAGES: Readonly<Record<string, string>> = {
  ACCOUNT_CHOOSE:
    "This statement may belong to an account you already have. Choose that account, or reopen it first if it is closed. If it is a different one, add it first, then choose it.",
  ACCOUNT_INACTIVE: "This statement belongs to an account you closed. Reopen the account, then upload it again.",
  ACCOUNT_NOT_RECOGNISED:
    "The account number in this statement could not be read. Add the account yourself, then upload the statement to it.",
  ACCOUNT_NUMBER_MISMATCH:
    "This statement belongs to a different account number than the account you chose. Choose the right account, or New account from this statement. If another account got this number by mistake, close it first.",
  ACCOUNT_REQUIRED: "Choose the account this statement belongs to.",
  FILE_TOO_LARGE: "Statement files are limited to 25 MB. Choose a smaller file.",
  LAYOUT_DRIFT: "This statement's layout differs from the last one for this account, so it was not imported.",
  PDF_READER_BUSY: "FinSight is still reading other statements. Wait a minute, then upload this one again.",
  PDF_READ_TIMEOUT:
    "This PDF took too long to read, so nothing was imported. Try once more, or upload the CSV from your bank instead.",
  PDF_SCAN_MISMATCH:
    "Some amounts in this scan do not add up with the running balance, so nothing was imported. Scan it again more sharply, or upload the CSV from your bank instead.",
  PDF_SCAN_TOO_LONG: "A scanned statement can have at most 10 pages. Split it into shorter files, or upload the CSV from your bank instead.",
  PDF_SCAN_UNREADABLE:
    "This scan could not be read. Check that it is a sharp, upright SBI, HDFC, ICICI or Axis account statement, or upload the CSV from your bank instead.",
  PDF_UNKNOWN_LAYOUT:
    "This PDF is not a statement layout FinSight knows. It reads SBI, HDFC, ICICI and Axis account statements. Upload the CSV from your bank instead.",
  STATEMENT_KIND_MISMATCH: "A bank statement cannot be imported into a credit card account. Choose the bank account it belongs to.",
  STORAGE_NOT_CONFIGURED: "The server's document storage is not configured (FINSIGHT_MASTER_KEY).",
};

// Shown under the PDF password field, not in the notice card.
const PDF_PASSWORD_MESSAGES: Readonly<Record<string, string>> = {
  PDF_PASSWORD_REQUIRED: "This PDF is locked. Enter its password, then upload again.",
  PDF_PASSWORD_WRONG: "That password does not open this PDF. Check it and try again.",
  PDF_SAVED_PASSWORD_WRONG: "The saved password does not open this PDF. Enter the right one.",
};

function statementIdFrom(meta: ApiMeta): string | null {
  const id = meta?.statement_id;
  return typeof id === "string" ? id : null;
}

// Server messages for refused files read "CODE: detail".
const CODE_PREFIX = /^[A-Z][A-Z0-9_]*: */;
const PDF_CODE = /^PDF_/;

function serverMessage(error: ApiError): string {
  const detail = error.message.replace(CODE_PREFIX, "");
  if (PDF_CODE.test(error.code)) {
    return `This PDF could not be read with certainty, so nothing was imported (${detail}). Upload the CSV from your bank instead.`;
  }
  return error.message;
}

// The password message for a locked or wrong-password PDF, or null for any other error.
export function pdfPasswordMessage(error: unknown): string | null {
  if (!(error instanceof ApiError)) {
    return null;
  }
  return PDF_PASSWORD_MESSAGES[error.code] ?? null;
}

// Maps an upload error to user text. CSV_* and other server codes show the server's message.
export function uploadFailure(error: unknown): UploadFailure {
  if (!(error instanceof ApiError)) {
    return { message: messageFor(error), statementId: null };
  }
  if (error.code === "DUPLICATE_STATEMENT") {
    return { message: DUPLICATE_MESSAGE, statementId: statementIdFrom(error.meta) };
  }
  return { message: KNOWN_MESSAGES[error.code] ?? serverMessage(error), statementId: null };
}
