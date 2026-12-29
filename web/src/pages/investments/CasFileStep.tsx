import type { FormEvent } from "react";
import type { Account } from "../../api/types";
import { Button } from "../../components/Button";
import { Field } from "../../components/Field";
import { SelectField } from "../../components/SelectField";
import { CHECK_ID, PASSWORD_ID, type CasImport } from "./useCasImport";

interface CasFileStepProps {
  accounts: readonly Account[];
  flow: CasImport;
  onCancel: () => void;
}

function FileField({ flow }: { flow: CasImport }) {
  const error = flow.errors.file;
  return (
    <div className="field">
      <label htmlFor="cas-file">PDF file</label>
      <input
        id="cas-file"
        className="field-input file-input"
        type="file"
        accept=".pdf,application/pdf"
        disabled={flow.busy}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "cas-file-error" : undefined}
        onChange={(event) => flow.change({ file: event.target.files?.[0] ?? null })}
      />
      {error ? (
        <p id="cas-file-error" className="field-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function PasswordField({ flow }: { flow: CasImport }) {
  return (
    <Field
      id={PASSWORD_ID}
      label="Password (optional)"
      hint="Often your PAN in capital letters"
      type="password"
      autoComplete="off"
      autoCapitalize="none"
      spellCheck={false}
      maxLength={128}
      value={flow.values.password}
      error={flow.errors.password}
      disabled={flow.busy}
      onChange={(event) => flow.change({ password: event.target.value })}
    />
  );
}

export function CasFileStep({ accounts, flow, onCancel }: CasFileStepProps) {
  const { values, errors, busy, failure } = flow;
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void flow.check();
  }
  return (
    <form className="form-stack" onSubmit={handleSubmit} noValidate>
      <p className="caption">
        Use the detailed consolidated account statement from CAMS or KFintech. The file and its password are not kept.
      </p>
      <SelectField
        id="cas-account"
        label="Account"
        value={values.accountId}
        placeholder={accounts.length > 1 ? "Choose an account" : undefined}
        options={accounts.map((account) => ({ value: account.id, label: account.name }))}
        disabled={busy}
        error={errors.account}
        onChange={(event) => flow.change({ accountId: event.target.value })}
      />
      <FileField flow={flow} />
      <PasswordField flow={flow} />
      {failure ? (
        <p className="field-error" role="alert">
          {failure}
        </p>
      ) : null}
      {busy ? (
        <p className="caption" role="status">
          Reading the statement…
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
        <Button id={CHECK_ID} type="submit" variant="primary" disabled={busy}>
          {busy ? "Checking…" : "Check statement"}
        </Button>
      </div>
    </form>
  );
}
