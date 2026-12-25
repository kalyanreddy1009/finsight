import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { uploadStatement, type StatementKind, type UploadOptions, type UploadResult } from "../../api/statements";
import type { Account } from "../../api/types";
import { activeAccounts } from "./accountOptions";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { SelectField } from "../../components/SelectField";
import { useReportBusy } from "../../hooks/useReportBusy";
import { PdfPasswordFields, type PdfPasswordValues } from "./PdfPasswordFields";
import { SavedPdfPassword } from "./SavedPdfPassword";
import { pdfPasswordMessage, uploadFailure, type UploadFailure } from "./uploadErrors";

// After this long, a PDF upload is told that scanned statements can take a few minutes.
const SLOW_READ_MS = 8_000;
const SLOW_READ_TEXT = "Still reading. A scanned statement can take up to 5 minutes. Keep this page open.";

// Account select value for a bank PDF that creates its account. It is never sent to the server.
const NEW_ACCOUNT = "new";
const NEW_ACCOUNT_HINT = "FinSight uses the matching account, or adds it from the PDF with its opening balance.";

interface FileRule {
  kind: StatementKind;
  label: string;
  accept: string;
  name: RegExp;
  missing: string;
  wrongName: string;
}

const CSV_RULE: FileRule = {
  kind: "CSV",
  label: "Statement file (CSV)",
  accept: ".csv,text/csv",
  name: /\.csv$/i,
  missing: "Choose a CSV file to upload.",
  wrongName: "Choose a file that ends in .csv.",
};
const BANK_PDF_RULE: FileRule = {
  kind: "BANK_PDF",
  label: "Statement file (PDF)",
  accept: ".pdf,application/pdf",
  name: /\.pdf$/i,
  missing: "Choose a PDF file to upload.",
  wrongName: "Choose a file that ends in .pdf.",
};

interface UploadStatementDialogProps {
  open: boolean;
  accounts: readonly Account[];
  onClose: () => void;
  onUploaded: (statementId: string) => void;
}

export function UploadStatementDialog({ open, accounts, onClose, onUploaded }: UploadStatementDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} title="Upload Statement" onClose={onClose} busy={busy}>
      {open ? (
        <UploadForm accounts={activeAccounts(accounts)} onCancel={onClose} onUploaded={onUploaded} onBusyChange={setBusy} />
      ) : null}
    </Dialog>
  );
}

interface UploadFormProps {
  accounts: readonly Account[];
  onCancel: () => void;
  onUploaded: (statementId: string) => void;
  onBusyChange: (busy: boolean) => void;
}

interface UploadErrors {
  account?: string;
  file?: string;
}

// The password entry. It is hidden until an upload asks for it, and is cleared whenever the choice it depends on changes.
type PdfPasswordState = PdfPasswordValues & { visible: boolean };

const HIDDEN_PASSWORD: PdfPasswordState = {
  visible: false,
  password: "",
  remember: false,
  showPassword: false,
  focusToken: 0,
};

// Only the typed password and the remember choice are sent. Remember is sent only when ticked.
function passwordOptions(pdf: PdfPasswordState): UploadOptions {
  return pdf.remember ? { password: pdf.password, remember: true } : { password: pdf.password };
}

// Three arguments unless a password was typed, so the plain upload call is unchanged.
// The new-account choice sends a null account id, so the server creates the account.
function sendUpload(file: File, accountId: string, kind: StatementKind, pdf: PdfPasswordState): Promise<UploadResult> {
  const sentAccountId = accountId === NEW_ACCOUNT ? null : accountId;
  return pdf.visible
    ? uploadStatement(file, sentAccountId, kind, passwordOptions(pdf))
    : uploadStatement(file, sentAccountId, kind);
}

function UploadForm({ accounts, onCancel, onUploaded, onBusyChange }: UploadFormProps) {
  // Without accounts, the statement creates the first one: the new-account choice and bank PDF are preselected.
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? NEW_ACCOUNT);
  const [rule, setRule] = useState(accounts.length === 0 ? BANK_PDF_RULE : CSV_RULE);
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<UploadErrors>({});
  const [uploading, setUploading] = useState(false);
  const [slowRead, setSlowRead] = useState(false);
  const [failure, setFailure] = useState<UploadFailure | null>(null);
  const [pdf, setPdf] = useState<PdfPasswordState>(HIDDEN_PASSWORD);
  useReportBusy(uploading, onBusyChange);
  const accountName = accounts.find((account) => account.id === accountId)?.name ?? "this account";

  // The timer runs only for a PDF upload in flight; leaving that state (finish or unmount) clears it.
  const readingPdf = uploading && rule.kind === BANK_PDF_RULE.kind;
  useEffect(() => {
    if (!readingPdf) {
      return;
    }
    const timer = window.setTimeout(() => setSlowRead(true), SLOW_READ_MS);
    return () => window.clearTimeout(timer);
  }, [readingPdf]);

  function updatePassword(patch: Partial<PdfPasswordValues>) {
    setPdf((current) => ({ ...current, ...patch }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors: UploadErrors = {};
    if (accountId === "") {
      nextErrors.account = "Choose the account this statement belongs to.";
    }
    if (file === null) {
      nextErrors.file = rule.missing;
    } else if (!rule.name.test(file.name)) {
      nextErrors.file = rule.wrongName;
    }
    const passwordMissing = pdf.visible && pdf.password === "";
    setErrors(nextErrors);
    if (passwordMissing) {
      setPdf((current) => ({ ...current, error: "Enter the PDF password.", focusToken: current.focusToken + 1 }));
    }
    if (file === null || nextErrors.account !== undefined || nextErrors.file !== undefined || passwordMissing) {
      return;
    }
    setUploading(true);
    setSlowRead(false);
    setFailure(null);
    try {
      const result = await sendUpload(file, accountId, rule.kind, pdf);
      setPdf(HIDDEN_PASSWORD);
      onUploaded(result.statement_id);
    } catch (error) {
      const passwordError = pdfPasswordMessage(error);
      if (passwordError === null) {
        setFailure(uploadFailure(error));
      } else {
        setPdf((current) => ({ ...current, visible: true, error: passwordError, focusToken: current.focusToken + 1 }));
      }
      setUploading(false);
    }
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <SelectField
        id="upload-account"
        label="Account"
        hint={accountId === NEW_ACCOUNT ? NEW_ACCOUNT_HINT : undefined}
        value={accountId}
        disabled={uploading}
        error={errors.account}
        onChange={(event) => {
          const next = event.target.value;
          setAccountId(next);
          setPdf(HIDDEN_PASSWORD);
          setFailure(null);
          if (next === NEW_ACCOUNT) {
            setRule(BANK_PDF_RULE);
            setErrors((current) => ({ ...current, file: undefined }));
          }
        }}
      >
        <option value="" disabled>
          Choose an account
        </option>
        {accounts.map((account) => (
          <option key={account.id} value={account.id}>
            {account.name}
          </option>
        ))}
        <option value={NEW_ACCOUNT}>New account from this statement</option>
      </SelectField>
      <SelectField
        id="upload-kind"
        label="Statement type"
        value={rule.kind}
        hint="PDF works for SBI, HDFC, ICICI and Axis account statements, also scanned ones. If the PDF is locked, you can enter its password."
        disabled={uploading}
        onChange={(event) => {
          setRule(event.target.value === BANK_PDF_RULE.kind ? BANK_PDF_RULE : CSV_RULE);
          setErrors((current) => ({ ...current, file: undefined }));
          setFailure(null);
          setPdf(HIDDEN_PASSWORD);
        }}
      >
        <option value="CSV" disabled={accountId === NEW_ACCOUNT}>
          CSV file
        </option>
        <option value="BANK_PDF">Bank statement (PDF)</option>
        <option value="CARD_PDF" disabled>
          Card statement (PDF)
        </option>
        <option value="CAS_PDF" disabled>
          CAS statement (PDF)
        </option>
      </SelectField>
      <div className="field">
        <label htmlFor="upload-file">{rule.label}</label>
        <input
          id="upload-file"
          className="field-input file-input"
          type="file"
          accept={rule.accept}
          disabled={uploading}
          aria-invalid={errors.file ? true : undefined}
          aria-describedby={errors.file ? "upload-file-error" : undefined}
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setPdf(HIDDEN_PASSWORD);
          }}
        />
        {errors.file ? (
          <p id="upload-file-error" className="field-error" role="alert">
            {errors.file}
          </p>
        ) : null}
        {rule.kind === BANK_PDF_RULE.kind && accountId !== "" && accountId !== NEW_ACCOUNT ? (
          <SavedPdfPassword key={accountId} accountId={accountId} accountName={accountName} disabled={uploading} />
        ) : null}
      </div>
      {pdf.visible ? (
        <PdfPasswordFields accountName={accountName} values={pdf} disabled={uploading} onChange={updatePassword} />
      ) : null}
      {failure ? (
        <div className="card notice" role="alert">
          <p>{failure.message}</p>
          {failure.statementId ? (
            <Link className="btn btn-plain" to={`?statement=${encodeURIComponent(failure.statementId)}`}>
              View its review
            </Link>
          ) : null}
        </div>
      ) : null}
      {readingPdf ? (
        <p className="caption" role="status">
          {slowRead ? SLOW_READ_TEXT : null}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={uploading}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={uploading}>
          {uploading ? "Uploading…" : "Upload"}
        </Button>
      </div>
    </form>
  );
}
