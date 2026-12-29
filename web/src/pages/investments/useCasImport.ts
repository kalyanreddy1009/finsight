import { useEffect, useState } from "react";
import { importCas, previewCas, type CasChoice, type CasPreview } from "../../api/cas";
import { ApiError } from "../../api/client";
import { useReportBusy } from "../../hooks/useReportBusy";
import { hasErrorCode } from "../transactions/transactionErrors";
import { pdfPasswordMessage } from "../accounts/uploadErrors";
import { messageFor } from "../accounts/format";
import { resultText } from "./casText";
import { isUncertain } from "./writeFailure";

export const PASSWORD_ID = "cas-password";
export const CHECK_ID = "cas-check";
const SAFE_RETRY = "It may have been saved. Importing again is safe.";

export interface CasValues {
  accountId: string;
  file: File | null;
  password: string;
}

export type CasErrors = Partial<Record<"account" | "file" | "password", string>>;

function fileErrors(values: CasValues): CasErrors {
  const errors: CasErrors = {};
  if (values.accountId === "") {
    errors.account = "Choose the account this statement belongs to.";
  }
  if (values.file === null) {
    errors.file = "Choose a PDF file to upload.";
  } else if (!/\.pdf$/i.test(values.file.name)) {
    errors.file = "Choose a file that ends in .pdf.";
  }
  return errors;
}

interface Options {
  initialAccountId: string;
  onImported: (message: string) => void;
  onRefresh: () => void;
  onBusyChange: (busy: boolean) => void;
}

// A preview with the choice it was made from and the key every import of it carries.
interface Review {
  preview: CasPreview;
  choice: CasChoice;
  key: string;
}

// Moves focus after a step change or a refusal, once the target is shown and enabled again.
function useFocusRequest() {
  const [target, setTarget] = useState<{ id: string } | null>(null);
  useEffect(() => {
    if (target !== null) {
      document.getElementById(target.id)?.focus();
    }
  }, [target]);
  return (id: string) => setTarget({ id });
}

// Importing what was previewed. A conflict sends the person back; a lost answer can safely be sent again.
function importRunner({ review, refuse, setBusy, setFailure, onImported, onRefresh }: RunnerOptions) {
  function importFailed(error: unknown) {
    const reused = hasErrorCode(error, "IDEMPOTENCY_KEY_REUSED");
    const conflict = error instanceof ApiError && error.status === 409 && !reused;
    if (conflict || pdfPasswordMessage(error) !== null) {
      refuse(error);
      return;
    }
    const uncertain = isUncertain(error);
    setFailure(uncertain ? `${messageFor(error)} ${SAFE_RETRY}` : messageFor(error));
    if (uncertain || reused) {
      onRefresh();
    }
  }

  return async function runImport() {
    if (review === null) {
      return;
    }
    setBusy(true);
    setFailure(null);
    try {
      const result = await importCas(review.choice, review.preview.file_hash, review.key);
      onImported(resultText(result));
      return;
    } catch (error) {
      importFailed(error);
    }
    setBusy(false);
  };
}

interface RunnerOptions extends Pick<Options, "onImported" | "onRefresh"> {
  review: Review | null;
  refuse: (error: unknown) => void;
  setBusy: (busy: boolean) => void;
  setFailure: (message: string | null) => void;
}

export function useCasImport({ initialAccountId, onImported, onRefresh, onBusyChange }: Options) {
  const [values, setValues] = useState<CasValues>({ accountId: initialAccountId, file: null, password: "" });
  const [errors, setErrors] = useState<CasErrors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const focus = useFocusRequest();
  useReportBusy(busy, onBusyChange);

  function change(patch: Partial<CasValues>) {
    setValues((previous) => ({ ...previous, ...patch }));
    setErrors({});
    setFailure(null);
  }

  // Back to the first step, with what went wrong.
  function refuse(error: unknown) {
    const passwordError = pdfPasswordMessage(error);
    setReview(null);
    setErrors(passwordError === null ? {} : { password: passwordError });
    setFailure(passwordError === null ? messageFor(error) : null);
    focus(passwordError === null ? CHECK_ID : PASSWORD_ID);
  }

  function back() {
    setReview(null);
    setFailure(null);
    focus(CHECK_ID);
  }

  async function check() {
    const found = fileErrors(values);
    setErrors(found);
    setFailure(null);
    const { accountId, file, password } = values;
    if (file === null || Object.keys(found).length > 0) {
      return;
    }
    setBusy(true);
    try {
      const preview = await previewCas(accountId, file, password);
      setReview({ preview, choice: { accountId, file, password }, key: crypto.randomUUID() });
    } catch (error) {
      refuse(error);
    }
    setBusy(false);
  }

  const runImport = importRunner({ review, refuse, setBusy, setFailure, onImported, onRefresh });

  return { values, errors, failure, preview: review?.preview ?? null, busy, change, check, back, runImport };
}

export type CasImport = ReturnType<typeof useCasImport>;
