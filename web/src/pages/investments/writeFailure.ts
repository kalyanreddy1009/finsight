import { ApiError } from "../../api/client";
import { hasErrorCode } from "../transactions/transactionErrors";
import { messageFor } from "../accounts/format";

const MAY_BE_SAVED = "It may have been saved. Check the list before trying again.";

// A 4xx answer is a definite refusal. Anything else (no answer, a server error, a garbled reply) may have been saved.
export function isUncertain(error: unknown): boolean {
  return !(error instanceof ApiError && error.status >= 400 && error.status < 500);
}

// True when what is on screen may no longer be what the server holds.
export function mayHaveChanged(error: unknown): boolean {
  return isUncertain(error) || hasErrorCode(error, "NOT_FOUND") || hasErrorCode(error, "VERSION_CONFLICT");
}

export function writeFailureMessage(error: unknown): string {
  return isUncertain(error) ? `${messageFor(error)} ${MAY_BE_SAVED}` : messageFor(error);
}
