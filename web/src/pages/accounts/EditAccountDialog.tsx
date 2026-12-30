import { useEffect, useRef, useState, type FormEvent } from "react";
import { getOpeningBalance, putOpeningBalance, updateAccount, type OpeningBalance, type OpeningBalanceBody } from "../../api/accounts";
import type { Account, UserAccountSubtype } from "../../api/types";
import { Button } from "../../components/Button";
import { Dialog } from "../../components/Dialog";
import { hasErrorCode } from "../transactions/transactionErrors";
import { AccountFormFields } from "./AccountFormFields";
import {
  accountFormFor,
  openingFormFor,
  validateEditAccountForm,
  type AccountFormErrors,
  type AccountFormValues,
  type AccountTextField,
} from "./accountForm";
import { messageFor, todayIso } from "./format";
import type { OpeningBalanceView } from "./OpeningBalanceFields";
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
    <Dialog open={account !== null} title="Edit account" onClose={onClose} busy={busy}>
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

type OpeningState = { status: "loading" } | { status: "failed"; message: string } | { status: "ready"; reply: OpeningBalance };

function openingViewOf(state: OpeningState): OpeningBalanceView {
  if (state.status === "loading" || state.status === "failed") {
    return state;
  }
  return state.reply.editable ? { status: "editable" } : { status: "locked", reason: state.reply.locked_reason };
}

// Mounted only while the dialog is open. It keeps the account it opened with, so a background reload
// cannot swap a newer version in under the form. After a saved change it moves on to the saved account,
// so a retry does not send that change again.
function EditAccountForm({ account, onCancel, onSaved, onRefresh, onBusyChange }: EditAccountFormProps) {
  const [snapshot, setSnapshot] = useState(account);
  const [values, setValues] = useState<AccountFormValues>(() => accountFormFor(snapshot));
  const [errors, setErrors] = useState<AccountFormErrors>({});
  const [saving, setSaving] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [opening, setOpening] = useState<OpeningState>({ status: "loading" });
  const [loadAttempt, setLoadAttempt] = useState(0);
  // The key of the last opening-balance body sent. A retry of the same body reuses it.
  const openingKey = useRef<{ body: string; key: string } | null>(null);
  // Set after a failed opening-balance save: the server may have kept it, so the next save sends it again.
  const [openingResend, setOpeningResend] = useState(false);
  useReportBusy(saving, onBusyChange);

  useEffect(() => {
    let current = true;
    getOpeningBalance(snapshot.id).then(
      (reply) => {
        if (!current) {
          return;
        }
        setOpening({ status: "ready", reply });
        if (reply.editable) {
          setValues((previous) => ({ ...previous, ...openingFormFor(reply) }));
        }
      },
      (error: unknown) => {
        if (current) {
          setOpening({ status: "failed", message: messageFor(error) });
        }
      },
    );
    return () => {
      current = false;
    };
  }, [snapshot.id, loadAttempt]);

  // The balance is only compared and sent when the form shows it.
  const loadedOpening = opening.status === "ready" && opening.reply.editable ? opening.reply : null;

  function retryOpening() {
    setOpening({ status: "loading" });
    setLoadAttempt((attempt) => attempt + 1);
  }

  function idempotencyKeyFor(body: OpeningBalanceBody): string {
    const text = JSON.stringify(body);
    if (openingKey.current?.body !== text) {
      openingKey.current = { body: text, key: crypto.randomUUID() };
    }
    return openingKey.current.key;
  }

  function setText(key: AccountTextField, value: string) {
    setValues((previous) => ({ ...previous, [key]: value }));
  }

  function setSubtype(subtype: UserAccountSubtype) {
    setValues((previous) => ({ ...previous, subtype }));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const result = validateEditAccountForm(values, snapshot, loadedOpening, todayIso(), openingResend);
    setErrors(result.errors);
    const body = result.body;
    if (body === null) {
      return;
    }
    const hasPatch = Object.keys(body.patch).length > 0;
    if (!hasPatch && body.opening === null) {
      onSaved(snapshot);
      return;
    }
    setSaving(true);
    setServerError(null);
    let current = snapshot;
    let detailsSaved = false;
    let balanceAttempted = false;
    try {
      if (hasPatch) {
        current = await updateAccount(snapshot.id, snapshot.version, body.patch);
        detailsSaved = true;
        setSnapshot(current);
      }
      if (body.opening !== null) {
        balanceAttempted = true;
        current = await putOpeningBalance(current.id, current.version, body.opening, idempotencyKeyFor(body.opening));
      }
    } catch (error) {
      const changed = hasErrorCode(error, "VERSION_CONFLICT");
      setServerError(changed ? CHANGED_ELSEWHERE_MESSAGE : messageFor(error));
      if (balanceAttempted) {
        setOpeningResend(true);
      }
      if (changed || detailsSaved) {
        onRefresh();
      }
      setSaving(false);
      return;
    }
    onSaved(current);
  }

  return (
    <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
      <AccountFormFields
        values={values}
        errors={errors}
        saving={saving}
        editing
        opening={{ view: openingViewOf(opening), onRetry: retryOpening }}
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
          {saving ? "Saving…" : "Save changes"}
        </Button>
      </div>
    </form>
  );
}
