import { ApiError } from "../../api/client";
import type { ApiMeta } from "../../api/types";
import { messageFor } from "./format";

export interface UploadFailure {
  message: string;
  statementId: string | null;
}

const DUPLICATE_MESSAGE = "This file was already uploaded.";

const KNOWN_MESSAGES: Readonly<Record<string, string>> = {
  FILE_TOO_LARGE: "Statement files are limited to 25 MB. Choose a smaller file.",
  LAYOUT_DRIFT: "This statement's layout differs from the last one for this account, so it was not imported.",
  PDF_PASSWORD_REQUIRED:
    "This PDF is password-protected, which is not supported yet. Upload a copy without a password, or the CSV from your bank.",
  PDF_SCANNED: "This PDF is a scanned image, so its text cannot be read. Download the statement or a CSV from your bank instead.",
  PDF_UNKNOWN_LAYOUT:
    "This PDF is not a statement layout FinSight knows. It reads SBI, HDFC, ICICI and Axis account statements. Upload the CSV from your bank instead.",
  STATEMENT_KIND_MISMATCH: "A bank statement cannot be imported into a credit card account. Choose the bank account it belongs to.",
  STORAGE_NOT_CONFIGURED: "The server's document storage is not configured (FINSIGHT_MASTER_KEY).",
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
