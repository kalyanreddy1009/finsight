import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { uploadStatement, type StatementKind } from "../../api/statements";
import type { Account } from "../../api/types";
import { activeAccounts } from "./accountOptions";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { SelectField } from "../../components/SelectField";
import { useReportBusy } from "../../hooks/useReportBusy";
import { uploadFailure, type UploadFailure } from "./uploadErrors";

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

function UploadForm({ accounts, onCancel, onUploaded, onBusyChange }: UploadFormProps) {
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? "");
  const [rule, setRule] = useState(CSV_RULE);
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<UploadErrors>({});
  const [uploading, setUploading] = useState(false);
  const [failure, setFailure] = useState<UploadFailure | null>(null);
  useReportBusy(uploading, onBusyChange);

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
    setErrors(nextErrors);
    if (file === null || nextErrors.account !== undefined || nextErrors.file !== undefined) {
      return;
    }
    setUploading(true);
    setFailure(null);
    try {
      const result = await uploadStatement(file, accountId, rule.kind);
      onUploaded(result.statement_id);
    } catch (error) {
      setFailure(uploadFailure(error));
      setUploading(false);
    }
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <SelectField
        id="upload-account"
        label="Account"
        hint={accounts.length === 0 ? "Add an account first." : undefined}
        value={accountId}
        disabled={uploading}
        error={errors.account}
        onChange={(event) => setAccountId(event.target.value)}
      >
        <option value="" disabled>
          Choose an account
        </option>
        {accounts.map((account) => (
          <option key={account.id} value={account.id}>
            {account.name}
          </option>
        ))}
      </SelectField>
      <SelectField
        id="upload-kind"
        label="Statement type"
        value={rule.kind}
        hint="PDF works for SBI, HDFC, ICICI and Axis account statements without a password."
        disabled={uploading}
        onChange={(event) => {
          setRule(event.target.value === BANK_PDF_RULE.kind ? BANK_PDF_RULE : CSV_RULE);
          setErrors((current) => ({ ...current, file: undefined }));
          setFailure(null);
        }}
      >
        <option value="CSV">CSV file</option>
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
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
        {errors.file ? (
          <p id="upload-file-error" className="field-error" role="alert">
            {errors.file}
          </p>
        ) : null}
      </div>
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
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={uploading}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={uploading || accounts.length === 0}>
          {uploading ? "Uploading…" : "Upload"}
        </Button>
      </div>
    </form>
  );
}
