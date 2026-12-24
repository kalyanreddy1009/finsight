import { useState, type FormEvent } from "react";
import { updateAccount } from "../../api/accounts";
import type { Account, UserAccountSubtype } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { hasErrorCode } from "../transactions/transactionErrors";
import { AccountFormFields } from "./AccountFormFields";
import {
  accountFormFor,
  accountPatchBody,
  validateAccountForm,
  type AccountFormErrors,
  type AccountFormValues,
  type AccountTextField,
} from "./accountForm";
import { messageFor } from "./format";
import { useReportBusy } from "../../hooks/useReportBusy";

export const CHANGED_ELSEWHERE_MESSAGE =
  "This account was changed somewhere else. Close this window and open it again to see the latest details.";

interface EditAccountDialogProps {
  account: Account | null;
  onClose: () => void;
  onSaved: (account: Account) => void;
  onRefresh: () => void;
}

export function EditAccountDialog({ account, onClose, onSaved, onRefresh }: EditAccountDialogProps) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={account !== null} title="Edit Account" onClose={onClose} busy={busy}>
      {account !== null ? (
        <EditAccountForm
          key={account.id}
          account={account}
          onCancel={onClose}
          onSaved={onSaved}
          onRefresh={onRefresh}
          onBusyChange={setBusy}
        />
      ) : null}
    </Dialog>
  );
}

interface EditAccountFormProps {
  account: Account;
  onCancel: () => void;
  onSaved: (account: Account) => void;
  onRefresh: () => void;
  onBusyChange: (busy: boolean) => void;
}

// Mounted only while the dialog is open. It keeps the account it opened with, so a background reload
// cannot swap a newer version in under the form.
function EditAccountForm({ account, onCancel, onSaved, onRefresh, onBusyChange }: EditAccountFormProps) {
  const [snapshot] = useState(account);
  const [values, setValues] = useState<AccountFormValues>(() => accountFormFor(snapshot));
  const [errors, setErrors] = useState<AccountFormErrors>({});
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  useReportBusy(saving, onBusyChange);

  function setText(key: AccountTextField, value: string) {
    setValues((previous) => ({ ...previous, [key]: value }));
  }

  function setSubtype(subtype: UserAccountSubtype) {
    setValues((previous) => ({ ...previous, subtype }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateAccountForm(values);
    setErrors(result.errors);
    const body = result.body;
    if (body === null) {
      return;
    }
    const patch = accountPatchBody(snapshot, body);
    if (Object.keys(patch).length === 0) {
      onSaved(snapshot);
      return;
    }
    setSaving(true);
    setServerError(null);
    let updated: Account;
    try {
      updated = await updateAccount(snapshot.id, snapshot.version, patch);
    } catch (error) {
      const changed = hasErrorCode(error, "VERSION_CONFLICT");
      setServerError(changed ? CHANGED_ELSEWHERE_MESSAGE : messageFor(error));
      if (changed) {
        onRefresh();
      }
      setSaving(false);
      return;
    }
    onSaved(updated);
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <AccountFormFields
        values={values}
        errors={errors}
        saving={saving}
        editing
        onText={setText}
        onSubtype={setSubtype}
      />
      {serverError ? (
        <p className="field-error" role="alert">
          {serverError}
        </p>
      ) : null}
      <div className="dialog-actions">
        <Button variant="plain" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? "Saving…" : "Save Changes"}
        </Button>
      </div>
    </form>
  );
}
